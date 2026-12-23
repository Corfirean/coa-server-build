import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('reuse', Path(__file__).with_name('plugin-reuse.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

IDS = 'companions,playerbots,ah-bot'
CORE, BOTS, SQUID, OLD_SQUID, DC, ABI = ('c' * 40, 'b' * 40, 's' * 40, 'o' * 40, 'd' * 40, 'f' * 64)


class Matrix(unittest.TestCase):
    ids = IDS.split(',')

    def test_full_build_adds_the_parallel_squid_fallback(self):
        self.assertEqual(module.matrix(self.ids, [], '', ''), self.ids + [module.FALLBACK])

    def test_repackaging_compiles_nothing(self):
        self.assertEqual(module.matrix(self.ids, [], '1', '1'), [])

    def test_rebuild_compiles_only_the_named_plugins(self):
        self.assertEqual(module.matrix(self.ids, ['ah-bot'], '1', '1'), ['ah-bot'])
        self.assertEqual(module.matrix(self.ids, ['playerbots'], '1', '1'), ['playerbots', module.FALLBACK])

    def test_rebuild_needs_both_runs_and_known_ids(self):
        for rebuild, plugins, binaries in ((['ah-bot'], '1', ''), (['ah-bot'], '', '1'), (['nope'], '1', '1')):
            with self.assertRaises(SystemExit):
                module.matrix(self.ids, rebuild, plugins, binaries)


class Compose(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.lock = {'components': {'core': {'sha': CORE}, 'bots': {'sha': BOTS}, 'squid': {'sha': SQUID},
                                    'dungeon-clear': {'sha': DC}}}
        self.write('lock.json', self.lock)
        self.write('pair.json', {'coreCommit': CORE, 'abiFingerprint': ABI})

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding='utf-8')

    def package(self, folder, plugin, commit, abi=ABI):
        library = self.root / folder / plugin / f'{plugin}.dll'
        library.parent.mkdir(parents=True, exist_ok=True)
        library.write_bytes(plugin.encode())
        self.write(f'{folder}/{plugin}/plugin.json', {'id': plugin, 'abi_fingerprint': abi, 'source_commit': commit,
                                                      'dll_sha256': hashlib.sha256(plugin.encode()).hexdigest()})
        self.write(f'{folder}/qualification-{plugin}.json', {'result': 'passed', 'hostFingerprint': abi})

    def full(self, folder):
        self.package(folder, 'companions', BOTS)
        self.package(folder, 'playerbots', SQUID)
        self.package(folder, 'ah-bot', 'a' * 40)

    def fallback(self, folder, failed=SQUID):
        self.package(folder, 'playerbots', OLD_SQUID)
        self.write(f'{folder}/squid-fallback.json', {'failedSha': failed, 'fallbackSha': OLD_SQUID})

    def compose(self, *extra, core=CORE):
        out = self.root / 'out'
        module.main(['compose', '--ids', IDS, '--built', str(self.root / 'built'), '--fallback',
                     str(self.root / 'fallback'), '--lock', str(self.root / 'lock.json'), '--pair',
                     str(self.root / 'pair.json'), '--core-sha', core, '--extension', 'dll', '--out', str(out), *extra])
        return out

    def rebuild(self):
        self.write('reused-lock.json', self.lock)
        return self.compose('--reused', str(self.root / 'reused'), '--reused-lock', str(self.root / 'reused-lock.json'),
                            '--rebuild', 'playerbots')

    def test_new_squid_wins_over_the_fallback(self):
        self.full('built')
        self.fallback('fallback')
        out = self.compose()
        self.assertFalse((out / 'squid-fallback.json').exists())

    def test_fallback_is_used_when_the_new_squid_did_not_build(self):
        self.package('built', 'companions', BOTS)
        self.package('built', 'ah-bot', 'a' * 40)
        self.fallback('fallback')
        out = self.compose()
        self.assertTrue((out / 'squid-fallback.json').is_file())
        self.assertTrue((out / 'playerbots/playerbots.dll').is_file())

    def test_no_playerbots_at_all_is_an_error(self):
        self.package('built', 'companions', BOTS)
        with self.assertRaises(SystemExit):
            self.compose()

    def test_rebuild_takes_the_rest_from_the_earlier_run(self):
        self.full('reused')
        self.package('built', 'playerbots', SQUID)
        self.assertTrue((self.rebuild() / 'ah-bot/plugin.json').is_file())

    def test_reused_plugin_of_another_abi_is_refused(self):
        self.full('reused')
        self.package('reused', 'ah-bot', 'a' * 40, abi='0' * 64)
        self.package('built', 'playerbots', SQUID)
        with self.assertRaisesRegex(SystemExit, 'ABI'):
            self.rebuild()

    def test_reused_plugin_of_older_sources_is_refused(self):
        self.full('reused')
        self.package('reused', 'companions', 'e' * 40)
        self.package('built', 'playerbots', SQUID)
        with self.assertRaisesRegex(SystemExit, 'release lock wants'):
            self.rebuild()

    def test_rebuild_refuses_another_core(self):
        self.full('reused')
        self.package('built', 'playerbots', SQUID)
        self.lock['components']['core']['sha'] = 'e' * 40
        with self.assertRaisesRegex(SystemExit, 'another core'):
            self.rebuild()

    def test_host_of_another_core_is_refused(self):
        self.full('built')
        with self.assertRaisesRegex(SystemExit, 'host pair'):
            self.compose(core='e' * 40)

    def test_fallback_for_another_revision_is_refused(self):
        self.package('built', 'companions', BOTS)
        self.package('built', 'ah-bot', 'a' * 40)
        self.fallback('fallback', failed='e' * 40)
        with self.assertRaisesRegex(SystemExit, 'another revision'):
            self.compose()


if __name__ == '__main__':
    unittest.main()
