"""Fetch the sources of one optional module that ships as a plugin of its own.

They land in <out>/<folder>/<commit>, the layout the plugin builder reads the module id and commit from. Modules kept
in the core repository are identified by the last commit that changed their folder, so an unchanged module keeps its
version from one core to the next.

usage: python -I plugin-module-source.py --id ID --lock release-lock.json --core-sha SHA --out DIR   (prints the path)
"""
import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path

CORE_REPOSITORY = 'Corfirean/azerothcore-wotlk-coa'
# Plugin id -> folder. The id is the module's card in the Manager, the folder its name in modules/.
CORE_MODULES = {
    'ah-bot': 'mod-ah-bot-plus',
    'npc-enchanter': 'mod-npc-enchanter',
    'time-is-time': 'mod-TimeIsTime',
}
EXTERNAL_MODULES = {'mod-pbc': 'mod-pbc'}
MODULES = sorted([*CORE_MODULES, *EXTERNAL_MODULES])
SHA = re.compile(r'[0-9a-f]{40}')


def git(path, *args):
    subprocess.run(['git', '-C', str(path), *args], check=True, stdout=subprocess.DEVNULL)


def fetch(path, repository, sha, folder=None):
    path.mkdir(parents=True)
    git(path, 'init', '-q')
    git(path, 'remote', 'add', 'origin', f'https://github.com/{repository}.git')
    if folder:
        git(path, 'sparse-checkout', 'set', '--no-cone', f'/{folder}/')
    git(path, 'fetch', '-q', '--depth=1', *(['--filter=blob:none'] if folder else []), 'origin', sha)
    git(path, 'checkout', '-q', '--detach', 'FETCH_HEAD')


def last_change(folder, core_sha):
    result = subprocess.run(
        ['gh', 'api', f'repos/{CORE_REPOSITORY}/commits?sha={core_sha}&path={folder}&per_page=1', '--jq', '.[0].sha'],
        check=True, capture_output=True, text=True).stdout.strip()
    if not SHA.fullmatch(result):
        raise SystemExit(f'No commit found for {folder} at {core_sha}')
    return result


def prepare(module_id, lock, core_sha, out):
    if module_id in EXTERNAL_MODULES:
        component = lock['components'][module_id]
        sha = component['sha']
        if not SHA.fullmatch(sha):
            raise SystemExit(f'{module_id}: no exact commit in the release lock')
        target = out / EXTERNAL_MODULES[module_id] / sha
        fetch(target, component['repository'], sha)
        return target
    folder = 'modules/' + CORE_MODULES[module_id]
    checkout = out / '_core'
    if checkout.exists():
        raise SystemExit(f'{checkout} already exists')
    target = out / CORE_MODULES[module_id] / last_change(folder, core_sha)
    fetch(checkout, CORE_REPOSITORY, core_sha, folder)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(checkout / folder), str(target))
    shutil.rmtree(checkout, onerror=lambda call, path, _: (Path(path).chmod(0o700), call(path)))
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--id', required=True, choices=MODULES)
    parser.add_argument('--lock', required=True, type=Path)
    parser.add_argument('--core-sha', required=True)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    if not SHA.fullmatch(args.core_sha):
        raise SystemExit('--core-sha needs a full commit')
    print(prepare(args.id, json.loads(args.lock.read_text(encoding='utf-8')), args.core_sha, args.out.resolve()))
