#!/usr/bin/env python3
"""Compare the repositories of an organization with a short baseline, and print one line for each difference.

    audit.py <settings.toml>

Reads each repository through gh and changes nothing.  Exits with 1 when there are findings, and with 2 when a
repository could not be read.  Python 3.11 or later and gh.  See docs/audit.md.
"""
import datetime as dt
import json
import subprocess
import sys
import tomllib

DEFAULTS = {
    'default_branch': 'main',
    'stale_days': 14,
    'public_files': ['README.md', 'LICENSE-MIT', 'LICENSE-APACHE'],
    'private_files': ['README.md', 'LICENSE'],
}


class Unreadable(Exception):
    pass


def gh(path):
    """The JSON at a GitHub API path, or None when there is nothing there to read."""
    r = subprocess.run(['gh', 'api', path], capture_output=True, text=True)
    if r.returncode == 0:
        return json.loads(r.stdout)
    # 409: the repository is empty.  "Upgrade to": the owner's plan lacks the feature, as with rules on private ones.
    if '(HTTP 404)' in r.stderr or '(HTTP 409)' in r.stderr or 'Upgrade to' in r.stderr:
        return None
    raise Unreadable('%s: %s' % (path, r.stderr.strip().splitlines()[-1] if r.stderr.strip() else 'no answer'))


def age(stamp, now):
    return (now - dt.datetime.fromisoformat(stamp.replace('Z', '+00:00'))).days


def audit(full_name, settings, get=gh, now=None):
    """The findings for one repository, as (kind, text) pairs."""
    now = now or dt.datetime.now(dt.timezone.utc)
    base = 'repos/' + full_name
    repo = get(base)
    if repo is None:
        raise Unreadable('%s: not found, or not open to this account' % full_name)
    out = []
    if not repo.get('description'):
        out.append(('description', 'has no description'))

    default, wanted = repo['default_branch'], settings['default_branch']
    branch = get('%s/branches/%s' % (base, wanted)) or get('%s/branches/%s' % (base, default))
    if not branch:
        return out + [('empty', 'has no commits')]
    if default != wanted:
        out.append(('default-branch', 'has %s as its default branch, not %s' % (default, wanted)))

    ref = branch['name']
    names = {f['path'] for f in (get('%s/git/trees/%s' % (base, ref)) or {}).get('tree', [])}
    private = repo.get('private', True)
    for name in settings['private_files' if private else 'public_files']:
        if name not in names:
            out.append(('file', 'has no %s on %s' % (name, ref)))

    rules = get('%s/rules/branches/%s' % (base, ref))
    if rules is not None and not branch.get('protected') and not {'deletion', 'non_fast_forward'} <= {r['type'] for r in rules}:
        out.append(('protection', 'lets %s be deleted or force-pushed' % ref))

    security = repo.get('security_and_analysis')
    if not private and security is None:
        out.append(('security', 'does not show its security settings to this account'))
    elif not private:
        for key, label in (('secret_scanning', 'secret scanning'),
                           ('secret_scanning_push_protection', 'push protection for secrets')):
            if (security.get(key) or {}).get('status') != 'enabled':
                out.append(('security', 'has %s off' % label))
        if not (get(base + '/private-vulnerability-reporting') or {}).get('enabled'):
            out.append(('security', 'has private vulnerability reporting off'))

    runs = (get('%s/actions/runs?branch=%s&status=completed&per_page=100' % (base, ref)) or {}).get('workflow_runs', [])
    seen = set()
    for run in runs:  # newest first: only the latest run of each workflow counts
        if run['workflow_id'] not in seen:
            seen.add(run['workflow_id'])
            if run['conclusion'] in ('failure', 'timed_out', 'startup_failure'):
                out.append(('ci', 'fails "%s" on %s: %s' % (run['name'], ref, run['html_url'])))

    for pull in get(base + '/pulls?state=open&sort=updated&direction=asc&per_page=100') or []:
        days = age(pull['updated_at'], now)
        if days >= settings['stale_days']:
            out.append(('stale', 'has pull request #%d untouched for %d days' % (pull['number'], days)))
    return out


def load(path):
    with open(path, 'rb') as f:
        config = tomllib.load(f)
    unknown = set(config) - set(DEFAULTS) - {'repositories'}
    if unknown:
        raise SystemExit('%s: unknown keys: %s' % (path, ', '.join(sorted(unknown))))
    if not config.get('repositories'):
        raise SystemExit('%s: names no repositories' % path)
    return config['repositories'], {**DEFAULTS, **{k: v for k, v in config.items() if k != 'repositories'}}


def main(argv, get=gh):
    if len(argv) != 1:
        raise SystemExit(__doc__.strip())
    repositories, settings = load(argv[0])
    found = unread = 0
    for name in repositories:
        try:
            for kind, text in audit(name, settings, get):
                found += 1
                print('%s %s: %s' % (name, kind, text))
        except Unreadable as e:
            unread += 1
            print('NOT READ %s: %s' % (name, e))
    print('repositories: %d, findings: %d, not read: %d' % (len(repositories), found, unread))
    return 2 if unread else 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
