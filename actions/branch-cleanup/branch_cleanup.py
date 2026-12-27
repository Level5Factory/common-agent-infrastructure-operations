#!/usr/bin/env python3
"""Delete the branches that are done with, and say why for each one.

    branch_cleanup.py [--dry-run] [--config FILE] [--settings TEXT]

What happens to a branch, the first rule that fits:

    kept      the default branch, a protected branch, a branch that matches `keep`, and a branch that an open pull
              request uses
    deleted   a branch tied to an issue (`issue_branches`), once that issue is closed; until then it is kept
    deleted   a branch in `expire_only`, once it has had no commit for `stale_days`; until then it is kept, and so is
              one that holds unmerged work
    deleted   the branch of a merged pull request, unless the branch was used again afterwards
    deleted   the branch of a pull request closed without merging, after `stale_days`, if it has no later commit (GitHub
              keeps the commits of a pull request)
    kept      everything else, unless `delete_empty` or `delete_unmerged` is set

Every branch is listed with its last commit before the first one is deleted, so a deleted branch can be made again from
the list.  The branches that stay because they hold unmerged work are named at the end, for a person to decide.  A branch
is deleted only if it still points at the commit that was looked at, so a push made meanwhile is never lost.

The settings are read from `.github/branch-cleanup.toml` (see docs/branch-cleanup.md).  --settings gives the same as text,
for an organization that sets them in one place: the file then changes only what it names.  Python 3.11 or later, git and gh.
"""
import argparse
import fnmatch
import os
import re
import subprocess
import sys
import time
import tomllib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', '..', 'hosts'))
import hosting  # noqa: E402

EMPTY = '4b825dc642cb6eb9a060e54bf8d69288fbee4904'  # git's empty tree, which the first commit of a history starts from
DEFAULTS = {
    'stale_days': 30,
    'keep': [],
    'issue_branches': [],
    'expire_only': [],
    'delete_empty': False,
    'delete_unmerged': False,
}

Failed = hosting.Failed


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


# ---- what git and the host say -----------------------------------------------------------------------------------------
class Repo:
    """What the rules ask about the repository."""

    def __init__(self):
        if run('git', 'rev-parse', '--is-shallow-repository').stdout.strip() == 'true':
            raise Failed('this clone holds a shallow history: check out with fetch-depth: 0')
        about = hosting.ask('repos/{owner}/{repo}')
        self.default = about['default_branch']
        self.full_name = about['full_name']
        self.pulls = hosting.every('repos/{owner}/{repo}/pulls?state=all')
        self.protected = {b['name'] for b in hosting.every('repos/{owner}/{repo}/branches?protected=true')}
        self._issues = {}
        self._trees = None

    def branches(self):
        out = run('git', 'for-each-ref', '--format=%(refname:strip=3)', 'refs/remotes/origin').stdout.split()
        return [b for b in out if b != 'HEAD']

    def tip(self, b):
        return run('git', 'rev-parse', 'refs/remotes/origin/' + b).stdout.strip()

    def age_days(self, b):
        return (time.time() - int(run('git', 'log', '-1', '--format=%ct', 'refs/remotes/origin/' + b).stdout)) / 86400.0

    def adds_nothing(self, b):
        """No change between the branch and the commit where it left the default branch."""
        return run('git', 'diff', '--quiet', '--ignore-submodules=none', 'refs/remotes/origin/%s...refs/remotes/origin/%s' % (self.default, b),
                   check=False).returncode == 0

    def unmerged(self, b):
        """The commits of a branch that hold work which the default branch lacks.  A commit holds none if it changes no
        file, if the default branch has a commit with the same change, or if its files are all those of a commit of the
        default branch.  A merge always counts, because its change cannot be compared."""
        main, tip = 'refs/remotes/origin/' + self.default, 'refs/remotes/origin/' + b
        if self._trees is None:
            self._trees = set(run('git', 'log', '--format=%T', main).stdout.split())
        out = run('git', 'rev-list', '--min-parents=2', '%s..%s' % (main, tip)).stdout.split()
        # as if there were no work tree: its .gitmodules may let git leave out a submodule that moved, and `cherry` has no option about that
        own = '--git-dir=' + run('git', 'rev-parse', '--absolute-git-dir').stdout.strip()
        for line in run('git', own, '--bare', 'cherry', main, tip).stdout.splitlines():
            sign, c = line.split()
            if sign == '+':
                tree = run('git', 'rev-parse', c + '^{tree}').stdout.strip()
                before = run('git', 'rev-parse', '-q', '--verify', c + '^^{tree}', check=False).stdout.strip() or EMPTY
                if tree != before and tree not in self._trees:
                    out.append(c)
        return out

    def issue_state(self, n):
        """'open', 'closed', or why the host did not say."""
        if n not in self._issues:
            try:
                self._issues[n] = hosting.ask('repos/{owner}/{repo}/issues/%d' % n)['state']
            except Failed as e:
                self._issues[n] = 'unknown: %s' % e
        return self._issues[n]

    def delete(self, b, sha):
        """Delete the branch if it still points at `sha`; the error, or None."""
        r = run('git', 'push', '--force-with-lease=refs/heads/%s:%s' % (b, sha), 'origin', ':refs/heads/' + b, check=False)
        return None if r.returncode == 0 else (r.stderr.strip().splitlines() or ['no reason given'])[-1]


# ---- the rules --------------------------------------------------------------------------------------------------------
def decide(b, repo, conf):
    """(delete?, why, whether only a person can decide what becomes of the work it may hold)"""
    if b == repo.default:
        return False, 'the default branch', False
    if b in repo.protected:
        return False, 'protected', False
    if matches(b, conf['keep']):
        return False, 'kept by the settings', False
    own = [p for p in repo.pulls
           if p['head']['ref'] == b and (p['head'].get('repo') or {}).get('full_name') == repo.full_name]
    if any(p['state'] == 'open' for p in own) or any(p['state'] == 'open' and p['base']['ref'] == b for p in repo.pulls):
        return False, 'an open pull request uses it', False
    n = issue_of(b, conf['issue_branches'])
    if n is not None:
        state = repo.issue_state(n)
        return state == 'closed', 'issue #%d is %s' % (n, state), False
    age = repo.age_days(b)
    old, by_hand = age > conf['stale_days'], not conf['delete_unmerged']
    if matches(b, conf['expire_only']):
        if old and by_hand and repo.unmerged(b):
            return False, 'its last commit is %d days old, but it holds unmerged work' % age, True
        return old, 'its last commit is %d days old' % age, False
    merged = [p for p in own if p.get('merged_at')]
    if merged:
        p = max(merged, key=lambda p: p['merged_at'])
        if p['head']['sha'] == repo.tip(b):
            return True, 'pull request #%d is merged' % p['number'], False
        return old and not by_hand, \
            'used again after pull request #%d merged, last commit %d days ago' % (p['number'], age), by_hand
    if own:
        p = max(own, key=lambda p: p.get('closed_at') or '')
        if repo.tip(b) not in {p['head']['sha'] for p in own}:
            return old and not by_hand, \
                'used again after pull request #%d closed, last commit %d days ago' % (p['number'], age), by_hand
        return old, 'pull request #%d closed without merging, last commit %d days ago' % (p['number'], age), False
    if conf['delete_empty'] and repo.adds_nothing(b):
        return True, 'nothing in it that %s lacks' % repo.default, False
    return old and not by_hand, 'no pull request, last commit %d days ago' % age, by_hand


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--config', default='.github/branch-cleanup.toml')
    ap.add_argument('--settings', default='', metavar='TEXT', help='settings in TOML, which the file may change')
    a = ap.parse_args(argv)
    try:
        conf, repo = settings(a.config, a.settings), Repo()
        gone = failed = 0
        doomed, work = [], []
        for b in sorted(repo.branches()):
            sha = repo.tip(b)
            delete, why, by_hand = decide(b, repo, conf)
            print('%-50s %s %-8s %s' % (b, sha, 'delete' if delete else 'keep', why))
            if delete:
                doomed.append((b, sha))
            elif by_hand:
                n = len(repo.unmerged(b))
                if n:
                    work.append('%-50s %d commit%s' % (b, n, '' if n == 1 else 's'))
        for b, sha in [] if a.dry_run else doomed:
            error = repo.delete(b, sha)
            if error:
                failed += 1
                print('%s was not deleted: %s' % (b, error))
            else:
                gone += 1
        if work:
            print('\n%d kept with work that %s lacks, for a person to decide:' % (len(work), repo.default))
            print('\n'.join(work) + '\n')
        print('%d deleted%s%s' % (gone, ', %d could not be deleted' % failed if failed else '',
                                  ' (dry run)' if a.dry_run else ''))
        return 1 if failed else 0
    except Failed as e:
        print('branch-cleanup: %s' % e, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
