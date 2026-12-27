#!/usr/bin/env python3
"""Compare the repositories of an organization with a short baseline, and print one line for each difference.

    audit.py <settings.toml> [--all FILE]

Reads each repository through gh and changes nothing.  `--all` names a file with every repository of the `owners`, one on
each line, such as `acme/widgets private`, for an account that may not ask GitHub for them; `-` reads it from the input.
Exits with 1 when there are findings, and with 2 when a repository or the settings could not be read.  Python 3.11 or
later and gh.  See docs/audit.md.
"""
import datetime as dt
import fnmatch
import json
import os
import re
import subprocess
import sys
import tomllib
import urllib.parse

DEFAULTS = {
    'default_branch': 'main',
    'stale_days': 14,
    'public_files': ['README.md', 'LICENSE* or LICENCE* or COPYING* or UNLICENSE*'],
    'private_files': ['README.md'],
    'owners': [],
    'leave_out': [],
    'named_in': [],
    'guarded_by': [],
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


def every(path, get):
    """All items of a list that comes in pages, or None where there is no such list."""
    found, page = [], 1
    while got := get('%s%sper_page=100&page=%d' % (path, '&' if '?' in path else '?', page)):
        found += got
        page += 1
    return None if got is None and page == 1 else found


def existing(owner, get, given=None):
    """The repositories of an owner that this account can see, as {name: whether it is private}."""
    if given is not None:
        found = given
    else:
        found = every('orgs/%s/repos' % owner, get)
        if found is None:  # not an organization.  GitHub shows a person's private repositories to that person alone.
            found = (every('users/%s/repos' % owner, get) or []) + (every('user/repos?affiliation=owner', get) or [])
        found = [(r['full_name'], r['private']) for r in found]
    own = {name: private for name, private in found if name.lower().startswith(owner.lower() + '/')}
    if not own:
        raise Unreadable('%s: no repository of this owner is known here' % owner)
    return own


def given(path):
    """The repositories in the file for `--all`."""
    out = []
    with sys.stdin if path == '-' else open(path, encoding='utf-8') as f:
        for number, line in enumerate(f, 1):
            words = line.lower().split()
            if words and not (len(words) == 2 and re.fullmatch(r'[^/]+/[^/]+', words[0]) and words[1] in ('public', 'private', 'internal')):
                raise Unreadable('%s, line %d: is not like `acme/widgets private`' % (path, number))
            if words:
                out.append((line.split()[0], words[1] != 'public'))
    return out


def named(repository, text):
    """Whether a file names a repository in full.  It may stand in a pattern, as `acme/widgets\\.js`."""
    return re.search(r'(?<![\w.-])%s(?![\w-]|\.\w)' % re.escape(repository), re.sub(r'\\b|\\', '', text), re.I)


def guarded(repository, path):
    """Whether the leak guard, with this list, stops a text that names the repository."""
    guard = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'leaks.py')
    done = subprocess.run([sys.executable, guard, '--list', path, '-'], input=repository + '\n', capture_output=True, text=True)
    if done.returncode not in (0, 1):
        raise Unreadable('%s: the leak guard cannot use it: %s' % (path, (done.stderr.strip().splitlines() or ['no reason'])[-1]))
    return done.returncode == 1


def compare(known, listed, settings, folder):
    """What the lists lack, as (repository, kind, text).  `known` is {name: whether it is private}."""
    texts = {}
    for name in settings['named_in']:
        with open(os.path.join(folder, name), encoding='utf-8') as f:
            texts[name] = f.read()
    for repository, private in sorted(known.items()):
        if listed and repository.lower() not in {one.lower() for one in listed}:
            yield repository, 'unlisted', 'is not in `repositories`'
        for name, text in texts.items():
            if not named(repository, text):
                yield repository, 'unnamed', 'is not in %s' % name
        for name in settings['guarded_by'] if private else []:
            if not guarded(repository, os.path.join(folder, name)):
                yield repository, 'unguarded', 'is private, and %s does not stop its name' % name


def unseen(get):
    """The log of a public repository's workflow is public, and the names of private repositories would be in it."""
    if os.environ.get('GITHUB_ACTIONS') == 'true' and (get('repos/' + os.environ['GITHUB_REPOSITORY']) or {}).get('private') is not True:
        raise Unreadable('This repository is public, or does not say, and so is all that its workflows print. '
                         'With `owners`, run this in a private one.')


def audit(full_name, settings, get=gh, now=None):
    """The findings for one repository, as (kind, text) pairs."""
    now = now or dt.datetime.now(dt.timezone.utc)
    base = 'repos/' + full_name
    repo = get(base)
    if repo is None:
        raise Unreadable('%s: not found, or not open to this account' % full_name)
    out = []
    if repo.get('full_name', full_name).lower() != full_name.lower():
        out.append(('moved', 'is now %s' % repo['full_name']))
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
    if not config.get('repositories') and not config.get('owners'):
        raise Unreadable('%s: names no repositories and no owners' % path)
    for key, value in config.items():
        kind = type(DEFAULTS.get(key, []))
        if type(value) is not kind or kind is list and not all(isinstance(v, str) for v in value):
            raise Unreadable('%s: %s must be %s' % (path, key, {str: 'a text', int: 'a whole number', list: 'a list of texts'}[kind]))
    return config.get('repositories', []), {**DEFAULTS, **{k: v for k, v in config.items() if k != 'repositories'}}


def main(argv, get=gh):
    try:
        if len(argv) not in (1, 3) or argv[1:2] not in ([], ['--all']):
            raise Unreadable(__doc__.strip())
        repositories, settings = load(argv[0])
        known = given(argv[2]) if argv[1:] else None
        if not settings['owners'] and (argv[1:] or any(settings[key] for key in ('leave_out', 'named_in', 'guarded_by'))):
            raise Unreadable('`leave_out`, `named_in`, `guarded_by` and --all say something about the `owners`, and none is named')
        if settings['owners']:
            unseen(get)
    except (Unreadable, OSError, ValueError) as e:  # ValueError: no TOML, or no UTF-8
        print(e, file=sys.stderr)
        return 2
    found = unread = 0
    seen = {}
    for owner in settings['owners']:
        try:
            own = existing(owner, get, known)
            print('SEEN %s: %d repositories, %d of them private' % (owner, len(own), sum(own.values())))
            seen.update((name, private) for name, private in own.items() if not any(has([name], one) for one in settings['leave_out']))
        except Unreadable as e:
            unread += 1
            print('NOT READ %s' % e)
    try:
        for name, kind, text in compare(seen, repositories, settings, os.path.dirname(argv[0])):
            found += 1
            print('%s %s: %s' % (name, kind, text))
    except (Unreadable, OSError, ValueError) as e:
        unread += 1
        print('NOT READ %s' % e)
    repositories = repositories or sorted(seen)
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
