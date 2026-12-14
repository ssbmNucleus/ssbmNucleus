"""Check live npm and pip-audit results against version-specific security exceptions."""

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date
from functools import cache
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST = Path(__file__).with_name('dependency-audit-allowlist.json')
NPM = shutil.which('npm.cmd' if os.name == 'nt' else 'npm')
BLOCKING = {'critical', 'high', 'unrated'}
ADVISORY_IDS = re.compile(r'(?:GHSA(?:-[a-z0-9]{4}){3}|CVE-\d{4}-\d+|PYSEC-\d{4}-\d+)')


def audit_json(command, cwd):
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding='utf-8')
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr.strip() or f'audit exited {result.returncode}')
    try:
        report = json.loads(result.stdout)
    except ValueError as error:
        raise RuntimeError(result.stderr.strip() or 'audit did not return JSON') from error
    if 'error' in report:
        raise RuntimeError(str(report['error']))
    return report


def npm_findings(scope, directory):
    lock = json.loads((directory / 'package-lock.json').read_text(encoding='utf-8'))['packages']
    report = audit_json([NPM, 'audit', '--package-lock-only', '--json'], directory)
    for package in report['vulnerabilities'].values():
        for advisory in package['via']:
            # String entries point to a vulnerable dependency. Its own record has the advisory.
            if isinstance(advisory, str) or advisory['severity'] not in BLOCKING:
                continue
            advisory_id = advisory['url'].rstrip('/').split('/')[-1]
            if not ADVISORY_IDS.fullmatch(advisory_id):
                advisory_id = f"npm:{advisory['source']}"
            for version in {lock[node]['version'] for node in package['nodes']}:
                yield (scope, package['name'], version, advisory_id), advisory['severity']


@cache
def github_severity(advisory_id):
    headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'Nucleus-dependency-audit'}
    if token := os.environ.get('GH_TOKEN'):
        headers['Authorization'] = f'Bearer {token}'
    request = Request(f'https://api.github.com/advisories/{advisory_id}', headers=headers)
    try:
        with urlopen(request, timeout=15) as response:
            return json.load(response)['severity']
    except (URLError, TimeoutError) as error:
        print(f'Could not retrieve severity for {advisory_id} ({error})', file=sys.stderr)
        return 'unrated'


def python_findings(accepted):
    report = audit_json(
        [sys.executable, '-m', 'pip_audit', '-r', 'app/requirements.txt', '--aliases', 'on', '-f', 'json'],
        ROOT,
    )
    for package in report['dependencies']:
        if 'skip_reason' in package:
            raise RuntimeError(f"pip-audit skipped {package['name']} ({package['skip_reason']})")
        for advisory in package['vulns']:
            key = 'backend', package['name'], package['version'], advisory['id']
            if key in accepted:
                yield key, None
                continue
            aliases = [advisory['id'], *advisory['aliases']]
            github_ids = [alias for alias in aliases if ADVISORY_IDS.fullmatch(alias) and alias.startswith('GHSA-')]
            ratings = {github_severity(alias) for alias in github_ids} or {'unrated'}
            for severity in ratings & BLOCKING:
                yield key, severity


def read_exceptions():
    accepted = {}
    for entry in json.loads(ALLOWLIST.read_text(encoding='utf-8')):
        date.fromisoformat(entry['date'])
        reason = entry['reason'].strip()
        if not reason or not entry['advisories']:
            raise ValueError('Every exception needs a reason and at least one advisory ID')
        for advisory_id in entry['advisories']:
            key = entry['scope'], entry['package'], entry['version'], advisory_id
            if key in accepted:
                raise ValueError(f'Duplicate exception {key}')
            accepted[key] = reason
    return accepted


def main():
    if NPM is None:
        raise RuntimeError('npm is required')
    accepted = read_exceptions()
    findings = set(python_findings(accepted))
    for scope, directory in [('electron', ROOT / 'app'), ('frontend', ROOT / 'app' / 'frontend')]:
        findings.update(npm_findings(scope, directory))
    blocked = 0
    for key, severity in sorted(findings):
        label = ' '.join(key)
        if key in accepted:
            print(f'Accepted {label} ({accepted[key]})')
        else:
            print(f'Blocked {severity} {label}')
            blocked += 1
    print(f'{blocked} unaccepted high, critical or unrated advisories')
    return int(blocked > 0)


if __name__ == '__main__':
    sys.exit(main())
