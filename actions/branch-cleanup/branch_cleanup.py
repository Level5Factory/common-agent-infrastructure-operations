#!/usr/bin/env python3
"""Delete the branches that are done with, and say why for each one.

    branch_cleanup.py [--dry-run] [--config FILE] [--settings TEXT]

What happens to a branch, the first rule that fits:

    kept      the default branch, a branch that matches `keep`, and a branch that an open pull request uses
    deleted   a branch tied to an issue (`issue_branches`), once that issue is closed; until then it is kept
    deleted   a branch in `expire_only`, once it has had no commit for `stale_days`; until then it is kept
    deleted   the branch of a merged pull request, unless the branch was used again afterwards
    deleted   the branch of a pull request closed without merging, after `stale_days`
    kept      everything else, unless `delete_empty` or `delete_unmerged` is set

A branch is deleted only if it still points at the commit that was looked at, so a push made meanwhile is never lost.

The settings are read from `.github/branch-cleanup.toml` (see docs/branch-cleanup.md).  --settings gives the same as text,
for an organization that sets them in one place: the file then changes only what it names.  Python 3.11 or later, git and gh.
"""
import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
import time
import tomllib

DEFAULTS = {
    'stale_days': 30,
    'keep': [],
    'issue_branches': [],
    'expire_only': [],
    'delete_empty': False,
    'delete_unmerged': False,
}


class Failed(Exception):
    pass


def run(*cmd, check=True):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise Failed('%s: %s' % (' '.join(cmd[:3]), r.stderr.strip()))
    return r


# ---- settings ---------------------------------------------------------------------------------------------------------
def settings(path, text=''):
    """The file over the text over the defaults.  An unknown key or a value of the wrong kind is refused, never ignored."""
    out = overlay(dict(DEFAULTS), text, 'the settings given to the action')
    if os.path.isfile(path):
        with open(path, encoding='utf-8') as f:
            out = overlay(out, f.read(), path)
    return out


def overlay(out, text, path):
    try:
        given = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise Failed('%s: %s' % (path, e))
    for k, v in given.items():
        if k not in DEFAULTS:
            raise Failed('%s: unknown setting %r' % (path, k))
        if type(v) is not type(DEFAULTS[k]) or (isinstance(v, list) and not all(isinstance(s, str) for s in v)):
            raise Failed('%s: %s must be like %r' % (path, k, DEFAULTS[k]))
        out[k] = v
    if out['stale_days'] < 1:
        raise Failed('%s: stale_days must be at least 1' % path)
    for p in out['issue_branches']:
        if p.count('{number}') != 1:
            raise Failed('%s: %r in issue_branches must hold {number} once' % (path, p))
    return out


def issue_of(branch, patterns):
    """The issue number that a branch is tied to by one of the patterns, or None."""
    for p in patterns:
        before, after = p.split('{number}')
        m = re.fullmatch(re.escape(before) + r'(\d+)' + re.escape(after), branch)
        if m:
            return int(m.group(1))
    return None


def matches(branch, patterns):
    return any(fnmatch.fnmatchcase(branch, p) for p in patterns)


# ---- what git and GitHub say ------------------------------------------------------------------------------------------
def api(path):
    r = run('gh', 'api', path, check=False)
    return json.loads(r.stdout) if r.returncode == 0 else None


def api_list(path):
    """Every page of a list, one JSON object a line."""
    r = run('gh', 'api', '--paginate', path, '--jq', '.[] | @json')
    return [json.loads(s) for s in r.stdout.splitlines() if s.strip()]


class Repo:
    """What the rules ask about the repository."""

    def __init__(self):
        if run('git', 'rev-parse', '--is-shallow-repository').stdout.strip() == 'true':
            raise Failed('this clone holds a shallow history: check out with fetch-depth: 0')
        about = api('repos/{owner}/{repo}')
        if about is None:
            raise Failed('GitHub could not be asked about this repository')
        self.default = about['default_branch']
        self.full_name = about['full_name']
        self.pulls = api_list('repos/{owner}/{repo}/pulls?state=all&per_page=100')
        self._issues = {}

    def branches(self):
        out = run('git', 'for-each-ref', '--format=%(refname:strip=3)', 'refs/remotes/origin').stdout.split()
        return [b for b in out if b != 'HEAD']

    def tip(self, b):
        return run('git', 'rev-parse', 'refs/remotes/origin/' + b).stdout.strip()

    def age_days(self, b):
        return (time.time() - int(run('git', 'log', '-1', '--format=%ct', 'refs/remotes/origin/' + b).stdout)) / 86400.0

    def adds_nothing(self, b):
        """No change between the branch and the commit where it left the default branch."""
        return run('git', 'diff', '--quiet', 'refs/remotes/origin/%s...refs/remotes/origin/%s' % (self.default, b),
                   check=False).returncode == 0

    def issue_state(self, n):
        """'open', 'closed', or None when GitHub did not say."""
        if n not in self._issues:
            self._issues[n] = (api('repos/{owner}/{repo}/issues/%d' % n) or {}).get('state')
        return self._issues[n]

    def delete(self, b, sha):
        """Delete the branch if it still points at `sha`; the error, or None."""
        r = run('git', 'push', '--force-with-lease=refs/heads/%s:%s' % (b, sha), 'origin', ':refs/heads/' + b, check=False)
        return None if r.returncode == 0 else (r.stderr.strip().splitlines() or ['no reason given'])[-1]


# ---- the rules --------------------------------------------------------------------------------------------------------
def decide(b, repo, conf):
    """(delete?, why)"""
    if b == repo.default:
        return False, 'the default branch'
    if matches(b, conf['keep']):
        return False, 'kept by the settings'
    own = [p for p in repo.pulls
           if p['head']['ref'] == b and (p['head'].get('repo') or {}).get('full_name') == repo.full_name]
    if any(p['state'] == 'open' for p in own) or any(p['state'] == 'open' and p['base']['ref'] == b for p in repo.pulls):
        return False, 'an open pull request uses it'
    n = issue_of(b, conf['issue_branches'])
    if n is not None:
        state = repo.issue_state(n)
        return state == 'closed', 'issue #%d is %s' % (n, state or 'unknown')
    age, stale = repo.age_days(b), conf['stale_days']
    if matches(b, conf['expire_only']):
        return age > stale, 'its last commit is %d days old' % age
    merged = [p for p in own if p.get('merged_at')]
    if merged:
        p = max(merged, key=lambda p: p['merged_at'])
        if p['head']['sha'] == repo.tip(b):
            return True, 'pull request #%d is merged' % p['number']
        return conf['delete_unmerged'] and age > stale, \
            'used again after pull request #%d merged, last commit %d days ago' % (p['number'], age)
    if own:
        p = max(own, key=lambda p: p.get('closed_at') or '')
        return age > stale, 'pull request #%d closed without merging, last commit %d days ago' % (p['number'], age)
    if conf['delete_empty'] and repo.adds_nothing(b):
        return True, 'nothing in it that %s lacks' % repo.default
    if conf['delete_unmerged'] and age > stale:
        return True, 'no pull request, last commit %d days ago' % age
    return False, 'no pull request, last commit %d days ago' % age


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--config', default='.github/branch-cleanup.toml')
    ap.add_argument('--settings', default='', metavar='TEXT', help='settings in TOML, which the file may change')
    a = ap.parse_args(argv)
    try:
        conf, repo = settings(a.config, a.settings), Repo()
        gone = failed = 0
        for b in sorted(repo.branches()):
            sha = repo.tip(b)
            delete, why = decide(b, repo, conf)
            print('%-50s %-8s %s' % (b, 'delete' if delete else 'keep', why))
            if delete and not a.dry_run:
                error = repo.delete(b, sha)
                if error:
                    failed += 1
                    print('%-50s          not deleted: %s' % ('', error))
                else:
                    gone += 1
        print('%d deleted%s%s' % (gone, ', %d could not be deleted' % failed if failed else '',
                                  ' (dry run)' if a.dry_run else ''))
        return 1 if failed else 0
    except Failed as e:
        print('branch-cleanup: %s' % e, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
