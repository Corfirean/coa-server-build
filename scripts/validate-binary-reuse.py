import json
import os
import re
import subprocess
import importlib.util
from pathlib import Path


def api(path):
    return json.loads(subprocess.check_output(['gh', 'api', path], encoding='utf-8'))


def job_log(repo, job_id):
    # The log of a finished job, also while the rest of its run is still going (`gh run view --log` is not).
    command = ['gh', 'api', f'repos/{repo}/actions/jobs/{job_id}/logs']
    for flags in (['--allow-escape-sequences'], []):  # newer gh refuses coloured logs without the flag
        result = subprocess.run(command + flags, capture_output=True, encoding='utf-8', errors='replace')
        if result.returncode == 0:
            return result.stdout
    raise RuntimeError('Cannot read the log of the verified build job: ' + result.stderr.strip())


def validate_delta(comparison):
    files = comparison.get('files', [])
    if comparison.get('status') not in ('ahead', 'identical') or len(files) >= 300:
        raise RuntimeError('Source comparison is divergent or incomplete')
    for file in files:
        if not file['filename'].startswith('data/sql/updates/pending_db_') or not file['filename'].endswith('.sql'):
            raise RuntimeError('Reusing binaries requires exclusively incremental SQL changes')
        if file.get('previous_filename') and not file['previous_filename'].startswith('data/sql/updates/pending_db_'):
            raise RuntimeError('A non-SQL input was renamed')



def verified_build_job(jobs):
    for name in ('binaries / source', 'binaries / build'):
        if not any(j['name'] == name and j['conclusion'] == 'success' for j in jobs):
            raise RuntimeError('The selected run lacks successful source and binary verification')
    return next(j for j in jobs if j['name'] == 'binaries / build' and j['conclusion'] == 'success')


def pinned_lines(old_core, pins, rebuild):
    # A plugin that is compiled again may come from a newer source than the one the reused host run saw.
    lines = [('core commit:', old_core)]
    for plugin, label, key in (('companions', 'bots commit:', 'bots_sha'),
                               ('content-scaling', 'scaling commit:', 'scaling_sha'),
                               ('playerbots', 'squid_sha=', 'squid_sha')):
        if plugin not in rebuild:
            lines.append((label, pins[key]))
    return lines


def main():
    repo = os.environ['GITHUB_REPOSITORY']
    run = os.environ['RUN_ID']
    jobs = api(f'repos/{repo}/actions/runs/{run}/jobs?per_page=100')['jobs']
    build = verified_build_job(jobs)
    pins = {'core_sha': os.environ['NEW_CORE'], 'bots_sha': os.environ['BOTS'],
            'scaling_sha': os.environ['SCALING'],
            'squid_sha': api('repos/Zyth45/mod-playerbots/commits/' + os.environ['SQUID'])['sha']}
    for sha in [os.environ['OLD_CORE'], *pins.values()]:
        if not re.fullmatch('[0-9a-f]{40}', sha):
            raise RuntimeError('Exact source SHAs are required')
    log = job_log(repo, build['id'])
    plugin_host = os.environ.get('PLUGIN_HOST') == 'true'
    rebuild = {item.strip() for item in os.environ.get('REBUILD', '').split(',') if item.strip()}
    if rebuild and os.environ['OLD_CORE'] != pins['core_sha']:
        raise RuntimeError('Rebuilding single plugins needs binaries of exactly this core')
    # A plugin host links no external module: they are inside the plugins, which are checked against the lock.
    if not plugin_host:
        spec = importlib.util.spec_from_file_location('external_modules', Path(__file__).with_name('prepare-external-modules.py'))
        external = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(external)
        if 'external modules identity: ' + external.identity() not in log:
            raise RuntimeError('Verified binaries do not include the pinned external modules and patches')
    for label, sha in pinned_lines(os.environ['OLD_CORE'], pins, rebuild):
        if not re.search(re.escape(label) + r'\s*' + sha + r'\b', log):
            raise RuntimeError('Verified run does not match the requested component pins: ' + label)
    validate_delta(api('repos/Corfirean/azerothcore-wotlk-coa/compare/' + os.environ['OLD_CORE'] + '...' + pins['core_sha']))
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
        for key, value in pins.items():
            output.write(key + '=' + value + '\n')


if __name__ == '__main__':
    main()
