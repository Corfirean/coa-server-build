import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path


def matrix(manifest, lock, sources, platform):
    if platform not in ('windows-x86_64', 'linux-x86_64'):
        raise RuntimeError('Unsupported release platform')
    revisions = lock['components']
    for name in ('core', 'bots', 'scaling', 'squid', 'races'):
        if not re.fullmatch('[0-9a-f]{40}', revisions[name]['sha']):
            raise RuntimeError(f'Invalid locked revision: {name}')
    if manifest['core']['commit'] != revisions['core']['sha'] or manifest['bots']['commit'] != revisions['bots']['sha']:
        raise RuntimeError('Packaged revisions differ from the daily lock')
    version = revisions['races']['ref'].removeprefix('coa-custom-')
    if not re.fullmatch(r'\d+\.\d+(?:\.\d+)?', version):
        raise RuntimeError('Unknown custom race release version')
    versions = [source['version'] for source in sources]
    min_versions = 2 if lock.get('upgradePolicy') == 'latest-stable' else 3
    if len(versions) < min_versions or len(set(versions)) != len(versions) or any(not re.fullmatch(r'\d+\.\d+\.\d+', v) for v in versions):
        raise RuntimeError('Distinct upgrade sources are required: base and all published versions')
    if sources[0]['kind'] != 'base' or any(s['kind'] != 'update' for s in sources[1:]):
        raise RuntimeError('Upgrade sources must contain a signed base followed by updates')
    databases = {}
    for source in sources:
        digest = source.get('_signedManifestSha256', '')
        if not re.fullmatch('[0-9a-f]{64}', digest):
            raise RuntimeError('Signed source manifest digest is required')
        schema = next((file['sha256'] for file in source.get('files', []) if file['path'] == 'Scripts/database-schema.json'), None)
        if source['kind'] == 'update' and (not isinstance(schema, str) or not re.fullmatch('[0-9a-f]{64}', schema)):
            raise RuntimeError('Published update fixture needs a signed database schema contract')
        databases[source['version']] = {'manifestSha256': digest, 'schemaSha256': schema}
    if lock.get('upgradePolicy') in ('recent-stable', 'latest-stable'):
        versions = versions[1:]
        databases = {version: databases[version] for version in versions}
    return {'schema': 1, 'platform': platform, 'coreCommit': revisions['core']['sha'],
            'moduleCommits': {name: revisions[name]['sha'] for name in ('bots', 'scaling', 'squid', 'races', 'dungeon-clear', 'mod-pbc') if name in revisions},
            'clientPatchVersion': version, 'sourceVersions': versions, 'sourceDatabases': databases}


def apply(folder, lock_path, sources_folder, platform, tool, schema_base=None, plugin_host=False):
    lock = json.loads(lock_path.read_text(encoding='utf-8-sig'))
    roles = [s['role'] for s in lock['upgradeSources']]
    if len(roles) < 2 or roles != ['base'] + [f'stable-{i}' for i in range(1, len(roles))]:
        raise RuntimeError('Invalid upgrade fixture roles')
    if schema_base is not None:
        if hashlib.sha256((schema_base / 'manifest.json').read_bytes()).hexdigest() != lock['upgradeSources'][0]['manifestSha256']:
            raise RuntimeError('Database acceptance used a different base package from the source lock')
    sources = []
    for source in lock['upgradeSources']:
        package = sources_folder / source['role']
        raw = (package / 'manifest.json').read_bytes()
        if hashlib.sha256(raw).hexdigest() != source['manifestSha256']:
            raise RuntimeError('Upgrade source changed after daily reconciliation')
        if 'channelPointer' in source:
            pointer_file = package / 'stable-pointer.json'
            pointer_file.write_text(json.dumps(source['channelPointer']), encoding='utf-8')
            pointer = json.loads(subprocess.check_output([tool, 'verify-channel', '--file', str(pointer_file), '--channel', 'stable'], text=True))
            if pointer['releaseTag'] != source['tag'] or pointer['version'] != json.loads(raw)['version']:
                raise RuntimeError('Upgrade fixture differs from its signed stable pointer')
        subprocess.run([tool, 'verify-manifest', '--dir', str(package)], check=True)
        parsed = json.loads(raw)
        parsed['_signedManifestSha256'] = hashlib.sha256(raw).hexdigest()
        sources.append(parsed)
    path = folder / 'manifest.json'
    manifest = json.loads(path.read_text(encoding='utf-8-sig'))
    compatibility = matrix(manifest, lock, sources, platform)
    manifest['compatibility'] = compatibility
    manifest['minManagerVersion'] = minimum_manager(manifest.get('minManagerVersion', '0.0.0'), compatibility['clientPatchVersion'],
                                                   isolated_validation='dungeon-clear' in lock['components'],
                                                   plugin_host=plugin_host)
    path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')


def minimum_manager(requested, client_patch_version, isolated_validation=False, plugin_host=False):
    newest = lambda *versions: max(versions, key=lambda version: tuple(int(part) for part in version.split('.')))
    if plugin_host:
        # 1.0.4 installs a module when it is switched on. Earlier Managers only changed its settings file, which for the
        # modules that are no longer part of the world server would leave them switched on without doing anything.
        requested = newest(requested, '1.0.4')
    # Custom Races 2.0.2 adds the retail body cache, the subclass client patches and the newer subclass addon; only
    # Manager 0.9.15 installs that client, earlier Managers would leave 2.0 beside a 2.0.2 server.
    if tuple(int(part) for part in client_patch_version.split('.')) >= (2, 0, 2):
        return newest(requested, '0.9.15')
    # Custom Races V2 has its own client (CoACustomRace.exe, 76 archives); earlier Managers install the 1.9.2 one.
    if tuple(int(part) for part in client_patch_version.split('.')) >= (2, 0):
        return newest(requested, '0.9.13')
    if isolated_validation:
        return max((requested, '0.9.8'), key=lambda version: tuple(int(part) for part in version.split('.')))
    # Earlier public Managers treated test coverage as an exclusive allowlist.
    if tuple(int(part) for part in client_patch_version.split('.')) >= (1, 9, 2):
        return max((requested, '0.8.2'), key=lambda version: tuple(int(part) for part in version.split('.')))
    if tuple(int(part) for part in client_patch_version.split('.')) >= (1, 9):
        return max((requested, '0.8.1'), key=lambda version: tuple(int(part) for part in version.split('.')))
    floor = '0.6.22' if tuple(int(part) for part in client_patch_version.split('.')) >= (1, 8) else '0.6.21'
    return max((requested, floor), key=lambda version: tuple(int(part) for part in version.split('.')))



def executable_path(value):
    # Python on this Windows build cannot start a bare relative path with forward slashes
    # (WinError 2), so make any path-like tool argument absolute; bare names still use PATH.
    return str(Path(value).resolve()) if ('/' in value or '\\' in value) else value


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dir', required=True, type=Path)
    parser.add_argument('--lock', required=True, type=Path)
    parser.add_argument('--sources', required=True, type=Path)
    parser.add_argument('--platform', required=True)
    parser.add_argument('--tool', required=True, type=executable_path)
    parser.add_argument('--schema-base', required=True, type=Path)
    parser.add_argument('--plugin-host', action='store_true')
    args = parser.parse_args()
    apply(args.dir, args.lock, args.sources, args.platform, args.tool, args.schema_base, plugin_host=args.plugin_host)
