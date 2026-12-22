#!/usr/bin/env python3
"""Compare the repositories of an organization with a short baseline, and print one line for each difference.

    audit.py <settings.toml>

Reads each repository through gh and changes nothing.  Exits with 1 when there are findings, and with 2 when a
repository or the settings could not be read.  Python 3.11 or later and gh.  See docs/audit.md.
"""
import datetime as dt
import fnmatch
import json
import subprocess
import sys
import tomllib
import urllib.parse

DEFAULTS = {
    'default_branch': 'main',
    'stale_days': 14,
    'public_files': ['README.md', 'LICENSE* or LICENCE* or COPYING* or UNLICENSE*'],
    'private_files': ['README.md'],
}


class Unreadable(Exception):
    """A repository or the settings could not be read, so nothing may be called healthy."""


def gh(path):
    """The JSON at a GitHub API path, or None when there is nothing there to read."""
    try:
        r = subprocess.run(['gh', 'api', path], capture_output=True, text=True)
    except OSError as e:
        raise Unreadable('gh does not start: %s' % e) from e
    if r.returncode == 0:
        return json.loads(r.stdout)
    # 409: the repository is empty.  "Upgrade to": the owner's plan lacks the feature, as with rules on private ones.
    if '(HTTP 404)' in r.stderr or '(HTTP 409)' in r.stderr or 'Upgrade to' in r.stderr:
        return None
    raise Unreadable('%s: %s' % (path, r.stderr.strip().splitlines()[-1] if r.stderr.strip() else 'no answer'))


def quoted(branch):
    """A branch as it stands in an address, where `#` and `&` would end its name."""
    return urllib.parse.quote(branch)


def age(stamp, now):
    return (now - dt.datetime.fromisoformat(stamp.replace('Z', '+00:00'))).days


def has(names, wanted):
    """Whether one of the files is what a setting such as `LICENSE* or COPYING*` asks for."""
    return any(fnmatch.fnmatchcase(name.lower(), one.strip().lower()) for one in wanted.split(' or ') for name in names)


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
    branch = get('%s/branches/%s' % (base, quoted(wanted))) or get('%s/branches/%s' % (base, quoted(default)))
    if not branch:
        return out + [('empty', 'has no commits')]
    if default != wanted:
        out.append(('default-branch', 'has %s as its default branch, not %s' % (default, wanted)))

    ref, at = branch['name'], quoted(branch['name'])
    names = {f['path'] for f in (get('%s/git/trees/%s' % (base, at)) or {}).get('tree', []) if f['type'] == 'blob'}
    private = repo.get('private', True)
    for name in settings['private_files' if private else 'public_files']:
        if not has(names, name):
            out.append(('file', 'has no %s on %s' % (name, ref)))

    rules = get('%s/rules/branches/%s' % (base, at))
    if rules is not None:
        # "protected" alone says little: such a branch may still allow either
        older = (get('%s/branches/%s/protection' % (base, at)) if branch.get('protected') else None) or {}
        for rule, key, done in (('deletion', 'allow_deletions', 'deleted'), ('non_fast_forward', 'allow_force_pushes', 'force-pushed')):
            if rule not in {r['type'] for r in rules} and older.get(key, {}).get('enabled', True):
                out.append(('protection', 'lets %s be %s' % (ref, done)))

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

    runs = (get('%s/actions/runs?branch=%s&status=completed&per_page=100' % (base, at)) or {}).get('workflow_runs', [])
    seen = set()
    for run in runs:  # newest first: only the latest run of each workflow counts
        # a pull request from a fork's own "main" is listed here too, and says nothing about this one
        if run['workflow_id'] not in seen and not run['event'].startswith('pull_request'):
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
        raise Unreadable('%s: unknown keys: %s' % (path, ', '.join(sorted(unknown))))
    if not config.get('repositories'):
        raise Unreadable('%s: names no repositories' % path)
    for key, value in config.items():
        kind = type(DEFAULTS.get(key, []))
        if type(value) is not kind or kind is list and not all(isinstance(v, str) for v in value):
            raise Unreadable('%s: %s must be %s' % (path, key, {str: 'a text', int: 'a whole number', list: 'a list of texts'}[kind]))
    return config['repositories'], {**DEFAULTS, **{k: v for k, v in config.items() if k != 'repositories'}}


def main(argv, get=gh):
    try:
        if len(argv) != 1:
            raise Unreadable(__doc__.strip())
        repositories, settings = load(argv[0])
    except (Unreadable, OSError, ValueError) as e:  # ValueError: no TOML, or no UTF-8
        print(e, file=sys.stderr)
        return 2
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
