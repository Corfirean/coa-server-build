import copy
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('compatibility', Path(__file__).with_name('release-compatibility.py'))
compatibility = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compatibility)


class CompatibilityTests(unittest.TestCase):
    def test_custom_races_v2_requires_a_manager_that_installs_its_client(self):
        self.assertEqual(compatibility.minimum_manager('0.9.12', '2.0', isolated_validation=True), '0.9.13')
        self.assertEqual(compatibility.minimum_manager('0.10.0', '2.0'), '0.10.0')
        self.assertEqual(compatibility.minimum_manager('0.9.13', '2.0.2'), '0.9.15')
        self.assertEqual(compatibility.minimum_manager('0.10.0', '2.0.2'), '0.10.0')

    def test_plugin_host_requires_modular_manager_without_lowering_newer_floor(self):
        self.assertEqual(compatibility.minimum_manager('0.9.15', '2.0.2', isolated_validation=True, plugin_host=True), '0.9.21')
        self.assertEqual(compatibility.minimum_manager('0.10.0', '2.0.2', isolated_validation=True, plugin_host=True), '0.10.0')
        self.assertEqual(compatibility.minimum_manager('0.9.13', '2.0.2', isolated_validation=True, plugin_host=False), '0.9.15')

    def test_population_safe_validation_requires_the_new_manager_without_lowering_a_newer_floor(self):
        self.assertEqual(compatibility.minimum_manager('0.9.7', '1.9.2', isolated_validation=True), '0.9.8')
        self.assertEqual(compatibility.minimum_manager('0.10.0', '1.9.2', isolated_validation=True), '0.10.0')

    def test_esteria_release_requires_matching_client_installer(self):
        self.assertEqual(compatibility.minimum_manager('0.8.1', '1.9.2'), '0.8.2')
        self.assertEqual(compatibility.minimum_manager('0.9.0', '1.9.2'), '0.9.0')
        self.assertEqual(compatibility.minimum_manager('0.8.0', '1.9.1'), '0.8.1')
        self.assertEqual(compatibility.minimum_manager('0.9.0', '1.9.1'), '0.9.0')
        self.assertEqual(compatibility.minimum_manager('0.6.21', '1.8'), '0.6.22')
        self.assertEqual(compatibility.minimum_manager('0.7.0', '1.8'), '0.7.0')
        self.assertEqual(compatibility.minimum_manager('0.6.20', '1.7'), '0.6.21')

    def test_compatibility_never_lowers_the_required_manager(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            candidate = root / 'candidate'
            candidate.mkdir()
            lock = copy.deepcopy(self.lock)
            lock['upgradeSources'] = []
            for role, source in zip(('base', 'stable-1', 'stable-2'), self.sources):
                folder = root / 'sources' / role
                folder.mkdir(parents=True)
                raw = json.dumps(source).encode()
                (folder / 'manifest.json').write_bytes(raw)
                lock['upgradeSources'].append({'role': role, 'manifestSha256': hashlib.sha256(raw).hexdigest()})
            lock_path = root / 'lock.json'
            lock_path.write_text(json.dumps(lock))
            for requested, expected in [('0.6.13', '0.6.21'), ('0.6.15', '0.6.21'), ('0.7.0', '0.7.0')]:
                manifest = dict(self.manifest, minManagerVersion=requested)
                (candidate / 'manifest.json').write_text(json.dumps(manifest))
                with patch.object(compatibility.subprocess, 'run'):
                    compatibility.apply(candidate, lock_path, root / 'sources', 'windows-x86_64', 'tool')
                self.assertEqual(json.loads((candidate / 'manifest.json').read_text())['minManagerVersion'], expected)

    def test_grummle_release_requires_a_manager_with_matching_client_assets(self):
        self.assertEqual(compatibility.minimum_manager("0.6.15", "1.7"), "0.6.21")
        self.assertEqual(compatibility.minimum_manager("0.7.0", "1.7"), "0.7.0")
        self.assertEqual(compatibility.minimum_manager("0.6.15", "1.6"), "0.6.21")

    def setUp(self):
        self.lock = {'components': {name: {'sha': str(index) * 40} for index, name in enumerate(('core', 'bots', 'scaling', 'squid', 'races'), 1)}}
        self.lock['components']['races']['ref'] = 'coa-custom-1.5.1'
        self.manifest = {'core': {'commit': '1' * 40}, 'bots': {'commit': '2' * 40}}
        self.sources = [{'kind': kind, 'version': version, '_signedManifestSha256': 'a' * 64} for kind, version in
                        [('base', '0.2.0'), ('update', '0.261010.32'), ('update', '0.261006.1')]]
        for source in self.sources[1:]:
            source['files'] = [{'path': 'Scripts/database-schema.json', 'sha256': 'b' * 64}]

    def test_recent_stable_policy_excludes_base_from_declared_upgrade_coverage(self):
        self.lock['upgradePolicy'] = 'recent-stable'
        result = compatibility.matrix(self.manifest, self.lock, self.sources, 'windows-x86_64')
        self.assertNotIn('upgradePolicy', result)
        self.assertEqual(result['sourceVersions'], ['0.261010.32', '0.261006.1'])
        self.assertNotIn('0.2.0', result['sourceDatabases'])

    def test_latest_stable_policy_allows_base_plus_one_stable(self):
        self.lock['upgradePolicy'] = 'latest-stable'
        result = compatibility.matrix(self.manifest, self.lock, self.sources[:2], 'windows-x86_64')
        self.assertEqual(result['sourceVersions'], ['0.261010.32'])
        self.assertEqual(list(result['sourceDatabases'].keys()), ['0.261010.32'])

    def test_matrix_binds_all_revisions_and_upgrade_sources(self):
        result = compatibility.matrix(self.manifest, self.lock, self.sources, 'windows-x86_64')
        self.assertEqual(result['moduleCommits']['squid'], '4' * 40)
        self.assertEqual(result['clientPatchVersion'], '1.5.1')
        self.assertEqual(result['sourceVersions'], ['0.2.0', '0.261010.32', '0.261006.1'])
        self.assertIsNone(result['sourceDatabases']['0.2.0']['schemaSha256'])
        self.assertEqual(result['sourceDatabases']['0.261010.32']['schemaSha256'], 'b' * 64)

    def test_old_versions_are_not_dropped_after_two_updates(self):
        self.sources.extend([dict(self.sources[1], version='0.261005.0'),
                             dict(self.sources[1], version='0.261003.17')])
        result = compatibility.matrix(self.manifest, self.lock, self.sources, 'windows-x86_64')
        self.assertEqual(len(result['sourceVersions']), 5)
        self.assertIn('0.261003.17', result['sourceDatabases'])

    def test_missing_update_schema_contract_is_rejected(self):
        self.sources[1]['files'] = []
        with self.assertRaises(RuntimeError):
            compatibility.matrix(self.manifest, self.lock, self.sources, 'windows-x86_64')

    def test_different_packaged_revision_is_rejected(self):
        self.manifest['bots']['commit'] = 'a' * 40
        with self.assertRaises(RuntimeError):
            compatibility.matrix(self.manifest, self.lock, self.sources, 'windows-x86_64')

    def test_duplicate_or_missing_source_is_rejected(self):
        for sources in (self.sources[:2], [self.sources[0], self.sources[1], self.sources[1]]):
            with self.assertRaises(RuntimeError):
                compatibility.matrix(self.manifest, self.lock, sources, 'linux-x86_64')

    def test_changed_signed_source_never_changes_candidate_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            candidate = root / 'candidate'
            candidate.mkdir()
            original = json.dumps(self.manifest)
            (candidate / 'manifest.json').write_text(original)
            source = root / 'sources/base'
            source.mkdir(parents=True)
            (source / 'manifest.json').write_text('changed')
            lock = copy.deepcopy(self.lock)
            lock['upgradeSources'] = [{'role': role, 'manifestSha256': '0' * 64} for role in ('base', 'stable-1', 'stable-2')]
            lock_path = root / 'lock.json'
            lock_path.write_text(json.dumps(lock))
            with patch.object(compatibility.subprocess, 'run') as verify:
                with self.assertRaises(RuntimeError):
                    compatibility.apply(candidate, lock_path, root / 'sources', 'windows-x86_64', 'tool')
                verify.assert_not_called()
            self.assertEqual((candidate / 'manifest.json').read_text(), original)


if __name__ == '__main__':
    unittest.main()
