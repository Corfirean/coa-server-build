"""Which official plugins a build compiles, and the checked set it packages.

matrix:  the jobs of the plugin matrix. A full build compiles every plugin, plus the previous stable SQUID beside
         the new one so that a SQUID release that does not build costs no extra hours. With --rebuild only the named
         plugins are compiled and the rest come from an earlier run.
compose: collects one package per plugin from the fresh, reused and fallback folders, and refuses any that was not
         built against this host (core commit, ABI fingerprint) or from the sources in the release lock.
"""
import argparse
import hashlib
import json
import shutil
from pathlib import Path

FALLBACK = 'playerbots-fallback'
# Plugin id -> release lock component that plugin.json's source_commit must equal. The other plugins live in the
# core repository, so the core commit decides their sources.
SOURCES = {'companions': 'bots', 'content-scaling': 'scaling', 'mod-pbc': 'mod-pbc', 'playerbots': 'squid'}


def split(value):
    return [item.strip() for item in value.split(',') if item.strip()]


def matrix(ids, rebuild, plugins_run, binaries_run):
    unknown = sorted(set(rebuild) - set(ids))
    if unknown:
        raise SystemExit('Unknown plugin in rebuild_plugins: ' + ', '.join(unknown))
    if rebuild and not (plugins_run and binaries_run):
        raise SystemExit('rebuild_plugins needs binaries_run_id (host and SDK) and plugins_run_id (the other plugins)')
    jobs = list(rebuild) if plugins_run else list(ids)
    if 'playerbots' in jobs:
        jobs.append(FALLBACK)
    return jobs


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def check_package(folder, plugin, extension, fingerprint):
    library = folder / plugin / f'{plugin}.{extension}'
    manifest_path = folder / plugin / 'plugin.json'
    report_path = folder / f'qualification-{plugin}.json'
    for path in (library, manifest_path, report_path):
        require(path.is_file(), f'{plugin}: {path.name} is missing from {folder}')
    manifest, report = read(manifest_path), read(report_path)
    require(report.get('result') == 'passed', f'{plugin}: qualification did not pass')
    require(report.get('hostFingerprint') == fingerprint and manifest.get('abi_fingerprint') == fingerprint,
            f'{plugin}: built against another plugin ABI (host {fingerprint}, plugin {manifest.get("abi_fingerprint")})')
    require(manifest.get('id') == plugin, f'{plugin}: plugin.json names {manifest.get("id")}')
    require(hashlib.sha256(library.read_bytes()).hexdigest() == manifest.get('dll_sha256'),
            f'{plugin}: library differs from the qualified one')
    return manifest


def compose(args):
    ids, rebuild = split(args.ids), split(args.rebuild)
    lock, pair = read(args.lock), read(args.pair)
    reused_lock = read(args.reused_lock) if args.reused_lock else None
    fingerprint = pair.get('abiFingerprint')
    require(fingerprint, 'pair.json has no ABI fingerprint')
    require(pair.get('coreCommit') == args.core_sha,
            f'The host pair was built from core {pair.get("coreCommit")}, not {args.core_sha}')
    require(not rebuild or reused_lock, 'Rebuilding single plugins needs the release lock of the reused run')
    if rebuild:
        require(reused_lock['components']['core']['sha'] == args.core_sha,
                'The reused plugins were built in a run of another core commit')

    out = args.out
    require(not out.exists(), f'{out} already exists')
    out.mkdir(parents=True)
    fallback_used = None
    for plugin in ids:
        reused = bool(args.reused) and plugin not in rebuild
        folder = args.reused if reused else args.built
        note = None
        if plugin == 'playerbots':
            if reused:
                note = folder / 'squid-fallback.json'
                note = read(note) if note.is_file() else None
            elif not (folder / plugin / 'plugin.json').is_file():
                folder = args.fallback
                require(folder and (folder / 'squid-fallback.json').is_file(),
                        'playerbots: the new SQUID did not build and there is no fallback package')
                note = read(folder / 'squid-fallback.json')
        manifest = check_package(folder, plugin, args.extension, fingerprint)
        component = SOURCES.get(plugin)
        if component:
            expected = lock['components'][component]['sha']
            if note:
                require(note.get('failedSha') == expected, 'playerbots: the SQUID fallback belongs to another revision')
                expected = note['fallbackSha']
            require(manifest.get('source_commit') == expected,
                    f'{plugin}: built from {manifest.get("source_commit")}, the release lock wants {expected}')
        if reused and plugin == 'playerbots':
            require(reused_lock, 'Reusing playerbots needs the release lock of that run')
            require(reused_lock['components'].get('dungeon-clear') == lock['components'].get('dungeon-clear'),
                    'playerbots: the reused package has another Dungeon Clear revision')
        shutil.copytree(folder / plugin, out / plugin)
        shutil.copy2(folder / f'qualification-{plugin}.json', out)
        if note:
            fallback_used = note
    if fallback_used:
        (out / 'squid-fallback.json').write_text(json.dumps(fallback_used, indent=2) + '\n', encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='command', required=True)
    jobs = commands.add_parser('matrix')
    jobs.add_argument('--ids', required=True)
    jobs.add_argument('--rebuild', default='')
    jobs.add_argument('--plugins-run', default='')
    jobs.add_argument('--binaries-run', default='')
    package = commands.add_parser('compose')
    package.add_argument('--ids', required=True)
    package.add_argument('--rebuild', default='')
    package.add_argument('--built', required=True, type=Path)
    package.add_argument('--reused', type=Path)
    package.add_argument('--fallback', type=Path)
    package.add_argument('--lock', required=True, type=Path)
    package.add_argument('--reused-lock', type=Path)
    package.add_argument('--pair', required=True, type=Path)
    package.add_argument('--core-sha', required=True)
    package.add_argument('--extension', required=True, choices=('dll', 'so'))
    package.add_argument('--out', required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command == 'matrix':
        print('jobs=' + json.dumps(matrix(split(args.ids), split(args.rebuild), args.plugins_run, args.binaries_run),
                                   separators=(',', ':')))
    else:
        compose(args)


if __name__ == '__main__':
    main()
