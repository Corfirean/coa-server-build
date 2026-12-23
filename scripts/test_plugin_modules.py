import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), HERE / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PluginModules(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.tmp = Path(self.dir.name)

    def write(self, path, text):
        path = self.tmp / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def test_every_workflow_builds_the_same_official_plugins(self):
        modules = load('plugin-module-source').MODULES
        expected = ['companions', 'content-scaling', 'playerbots', *modules]
        for name in ('build.yml', 'build-linux.yml'):
            text = (ROOT / '.github/workflows' / name).read_text(encoding='utf-8')
            self.assertIn('OFFICIAL_PLUGINS: ' + ','.join(expected), text, name)
            # Both matrices are generated from that list, so a plugin cannot be missing from one of them.
            self.assertIn('plugin: ${{ fromJSON(needs.resolve.outputs.plugin_matrix) }}', text, name)
            self.assertIn('plugin-reuse.py matrix --ids "$OFFICIAL_PLUGINS"', text, name)
        reuse = load('plugin-reuse')
        self.assertEqual(reuse.matrix(expected, [], '', ''), [*expected, reuse.FALLBACK])

    def test_the_plugin_carries_the_packaged_settings(self):
        self.write('pre/mod-pbc/mod-pbc.dll', 'dll')
        self.write('pre/mod-pbc/playerbots_characters.conf.dist', 'PBC.Enable = 1')
        self.write('pre/companions/mod_coa_playerbots.conf.dist', 'own')
        self.write('tree/Core/configs/modules/playerbots_characters.conf.dist', 'PBC.Enable = 0')
        load('embed-plugins').embed(self.tmp / 'pre', self.tmp / 'tree', ['companions', 'mod-pbc'])
        out = self.tmp / 'tree/Core/prebuilt-plugins'
        self.assertEqual((out / 'mod-pbc/playerbots_characters.conf.dist').read_text(), 'PBC.Enable = 0')
        self.assertEqual((out / 'mod-pbc/mod-pbc.dll').read_text(), 'dll')
        self.assertEqual((out / 'companions/mod_coa_playerbots.conf.dist').read_text(), 'own')

    def test_a_template_missing_from_the_package_stops_the_build(self):
        self.write('pre/ah-bot/mod_ahbot.conf.dist', 'x')
        with self.assertRaises(SystemExit):
            load('embed-plugins').embed(self.tmp / 'pre', self.tmp / 'tree', ['ah-bot'])

    def test_recommended_modules_name_the_commits_the_plugins_were_built_from(self):
        component = lambda n: {'repository': 'Owner/' + n, 'sha': n[0] * 40 if n[0] in 'abcdef' else '1' * 40}
        lock = self.write('lock.json', json.dumps({'components': {
            n: component(n) for n in ('scaling', 'squid', 'dungeon-clear', 'bots', 'mod-pbc')}}))
        for plugin in load('plugin-module-source').MODULES:
            self.write(f'pre/{plugin}/plugin.json', json.dumps({'id': plugin, 'source_commit': 'c' * 40}))
        out = self.tmp / 'recommended.json'
        subprocess.run([sys.executable, '-I', str(HERE / 'preview-recommended.py'), str(lock), str(out),
                        str(self.tmp / 'pre')], check=True)
        modules = {m['id']: m for m in json.loads(out.read_text())['modules']}
        self.assertEqual(modules['npc-enchanter'], {
            'id': 'npc-enchanter', 'repo': 'Corfirean/azerothcore-wotlk-coa', 'commit': 'c' * 40})
        self.assertEqual(modules['mod-pbc']['repo'], 'Owner/mod-pbc')
        self.assertEqual(len(modules), 7)


if __name__ == '__main__':
    unittest.main()
