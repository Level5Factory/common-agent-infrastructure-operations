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

With `only_merged`, the last three are stricter.  The branch of a pull request goes only if its last commit is the merged one, and the
default branch still has that merge.  It stays if there is a tag on a commit that came from it, because a release may be built from it.
Before anything is deleted, all of this is looked at again, and a branch that something still runs on stays for now.

`keep_list` names one more list of branches to keep, in a file of the project.  Until somebody has filled that in, nothing is deleted.

Every branch is listed with its last commit before the first one is deleted, so a deleted branch can be made again from
the list.  The branches that stay because they hold unmerged work are named at the end, for a person to decide.  A branch
is deleted only if it still points at the commit that was looked at, so a push made meanwhile is never lost.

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
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', '..', 'hosts'))
import hosting  # noqa: E402

EMPTY = '4b825dc642cb6eb9a060e54bf8d69288fbee4904'  # git's empty tree, which the first commit of a history starts from
DEFAULTS = {
    'stale_days': 30,
    'keep': [],
    'keep_list': '',
    'issue_branches': [],
    'expire_only': [],
    'only_merged': False,
    'delete_empty': False,
    'delete_unmerged': False,
}

Failed = hosting.Failed


def run(*cmd, check=True):
    r = subprocess.run(cmd, capture_output=True, encoding='utf-8', errors='replace')
    if check and r.returncode != 0:
        raise Failed('%s: %s' % (' '.join(cmd[:3]), r.stderr.strip()))
    return r


def quiet(text):
    """What somebody else wrote, on one line of the log that gives the runner no command, such as `::name::` or `##[name]`."""
    text = ''.join(c if c.isprintable() else '?' for c in ' '.join(text.split()))
    return re.sub(r'(?<=[:#])(?=[:#\[])', ' ', text)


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
    for k in ('delete_empty', 'delete_unmerged'):
        if out['only_merged'] and out[k]:
            raise Failed('%s: only_merged and %s exclude each other' % (path, k))
    if out['keep_list'] and not re.fullmatch(r'[^#]+\.(toml|json|ya?ml)#[\w-]+(\.[\w-]+)*', out['keep_list']):
        raise Failed('%s: keep_list must be like "folder/file.yaml#key.key", with a TOML, JSON or YAML file' % path)
    for p in out['issue_branches']:
        if p.count('{number}') != 1:
            raise Failed('%s: %r in issue_branches must hold {number} once' % (path, p))
    return out


def listed(text, place):
    """The texts in the list at this place of a file, or None if nobody has filled it in."""
    name, _, keys = place.partition('#')
    if name.endswith(('.toml', '.json')):
        try:
            value = tomllib.loads(text) if name.endswith('.toml') else json.loads(text)
        except ValueError as e:
            raise Failed('%s: %s' % (name, e))
        for key in keys.split('.'):
            value = value.get(key) if isinstance(value, dict) else None
    else:
        try:
            value = in_yaml(text, keys.split('.'))
        except Failed as e:
            raise Failed('%s: %s' % (name, e))
    if value is not None and not (isinstance(value, list) and all(isinstance(s, str) and s for s in value)):
        raise Failed('%s: the list cannot be read. Write one name or pattern on each line, like `- "release/*"`, or [] for none' % place)
    return value


QUOTED = r"""(?:(?<![^\s\[{,:-])(?:"(?:[^"\\]|\\.)*"|'(?:[^']|'')*'))"""  # from its beginning to its end on one line
WORD = r"""(?:"([^"\\]+)"|'([^']+)'|([\w./+][^\s,:#"'\[\]{}]*))"""  # what begins with a `*` needs quotes in YAML


def in_yaml(text, keys):
    """The same for YAML, which Python cannot read without a package.  This knows only its plainest form, and answers False to any other list, because
    a name that it overlooks costs a branch.  A line on which it cannot tell what belongs to the list stops it."""
    rows, free = [], None
    for number, row in enumerate(text.splitlines(), 1):
        row = re.sub(r'(%s)|(^|\s)#.*' % QUOTED, lambda m: m.group(1) or '', row).rstrip()
        depth = len(row) - len(row.lstrip(' '))
        if not row or not rows and row == '---' or free is not None and depth > free:
            continue  # the last one is a line of free text, which begins below a `|` or a `>`
        row = row.lstrip(' ')
        if row[0] == '\t' or row in ('---', '...') or re.match(r'\?(\s|$)', row) or goes_on(row):
            raise Failed('line %d is of a form that this cannot read. A text in quotes or a list in brackets has to end on its line, also outside the list' % number)
        rows.append((depth, row))
        free = depth if re.search(r'(^|[-:] )\s*[|>][-+\d]*$', row) else None
    depth, rest = -1, ''
    for key in keys:
        if rest:
            return False
        end = next((i for i, (d, _) in enumerate(rows) if d <= depth), len(rows))
        if not end:
            return None
        depth = rows[0][0]
        at = [i for i, (d, row) in enumerate(rows[:end]) if d == depth and re.match(r'''(["']?)%s\1\s*:(\s|$)''' % re.escape(key), row)]
        if len(at) != 1:
            return False if at else None
        rest = rows[at[0]][1].partition(':')[2].strip()
        rows = rows[at[0] + 1:end]
    if rest.startswith('['):
        items = [part.strip() for part in rest[1:-1].split(',')]
        if not items[-1]:
            items.pop()  # [] or a comma after the last one
    else:
        end = next((i for i, (d, row) in enumerate(rows) if d < depth or d == depth and not row.startswith('-')), len(rows))
        items = [re.sub('^- +', '', row) if d == rows[0][0] and row.startswith('-') else '' for d, row in rows[:end]]
        if not items and rest in ('', '~', 'null'):
            return None
    found = [re.fullmatch(WORD, item) for item in items]
    if not all(found) or rest and not re.fullmatch(r'\[.*\]', rest):
        return False
    return [m.group(1) or m.group(2) or m.group(3) for m in found if m]


def goes_on(row):
    """Whether a text in quotes or a list in brackets begins on this line of YAML and does not end on it."""
    begun = re.search(r"""(?:^|[-:] )\s*(?:[!&]\S*\s+)*(["'[{].*)""", re.sub(QUOTED, '', row))
    signs = begun.group(1) if begun else ''
    return '"' in signs or "'" in signs or len(re.findall(r'[\[{]', signs)) != len(re.findall(r'[\]}]', signs))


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
        self._trees = self._tags = self._line = None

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

    def has(self, commit, where=None):
        """Whether this commit is in the history of another one, or without that in the history of the default branch."""
        return bool(commit) and run('git', 'merge-base', '--is-ancestor', commit, where or 'refs/remotes/origin/' + self.default, check=False).returncode == 0

    def released(self, pulls):
        """Why a release may come from a branch, or None: a tag is on a commit that one of its pull requests held at its end, or that cannot be
        found out.  `pulls` are all pull requests from a branch with this name.  What they brought in is in the default branch by now, like what
        others did, and only the commit before the merge tells the two apart.  The guide names the commits that this does not see."""
        main = 'refs/remotes/origin/' + self.default
        if self._tags is None:
            self._tags = dict(line.split('\t') for line in run('git', 'ls-remote', '--tags', 'origin').stdout.split('\n') if line)
            self._line = set(self.commits('--first-parent', main))
        if not self._tags:
            return None
        gone = {p['head']['sha'] for p in pulls if run('git', 'cat-file', '-e', p['head']['sha'] + '^{commit}', check=False).returncode}
        if gone and run('git', 'fetch', '-q', '--no-tags', 'origin', *sorted(gone), check=False).returncode:  # squashed, and then the branch began anew
            return 'there are tags, and the commits of its earlier pull requests cannot be fetched to look for them there'
        own = set()
        for p in pulls:
            head, merge = p['head']['sha'], p['merge_commit_sha'] if p.get('merged_at') else None  # else GitHub names a trial there
            before = run('git', 'rev-parse', '-q', '--verify', merge + '^1' if merge else main, check=False).stdout.strip()
            if not before or self.has(merge, head) or self.has(head, before):  # such as a fast-forward, after which nothing tells them apart
                own |= set(self.commits(head))
            else:
                own |= {*self.commits(head, '^' + before), *self.commits('--first-parent', head)} - self._line  # the second for what came in without a pull request
        tag = next((name.removeprefix('refs/tags/').removesuffix('^{}') for c, name in self._tags.items() if c in own), None)
        return tag and 'the tag %s is on it' % tag

    def commits(self, *which):
        return run('git', 'rev-list', *which).stdout.split()

    def running(self, b, sha):
        """What has not ended yet on this branch, or None.  The run that this is a part of does not count."""
        me, commit = os.environ.get('GITHUB_RUN_ID') or '-', 'repos/{owner}/{repo}/commits/%s/' % sha
        for one in hosting.every('repos/{owner}/{repo}/actions/runs?branch=' + urllib.parse.quote(b, safe=''), 'workflow_runs'):
            if one['status'] != 'completed' and str(one['id']) != me:
                return one['html_url']
        for one in hosting.every(commit + 'check-runs', 'check_runs'):
            if one['conclusion'] is None and '/runs/%s/' % me not in (one['details_url'] or ''):
                return quiet(one['name'])
        return next((quiet(one['context']) for one in hosting.every(commit + 'status', 'statuses') if one['state'] == 'pending'), None)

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
    if conf['only_merged']:
        done = [p for p in merged if p['head']['sha'] == repo.tip(b) and repo.has(p['merge_commit_sha'])]
        if not done:
            return False, 'no pull request merged its last commit into %s, last commit %d days ago' % (repo.default, age), True
        p = min(done, key=lambda p: p['merged_at'])
        why = repo.released(own)
        return not why, 'pull request #%d is merged' % p['number'] + (', but a release may come from here, because %s' % why if why else ''), False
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


def filled(conf, repo):
    """The settings, with what `keep_list` names, or None if nobody has filled that in."""
    if not conf['keep_list']:
        return conf
    shown = run('git', 'show', 'refs/remotes/origin/%s:%s' % (repo.default, conf['keep_list'].partition('#')[0]), check=False)
    if '\ufffd' in shown.stdout:
        raise Failed('%s: the file is not in UTF-8' % conf['keep_list'])
    more = listed(shown.stdout.removeprefix('\ufeff'), conf['keep_list']) if shown.returncode == 0 else None
    return None if more is None else {**conf, 'keep': conf['keep'] + more}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--config', default='.github/branch-cleanup.toml')
    ap.add_argument('--settings', default='', metavar='TEXT', help='settings in TOML, which the file may change')
    a = ap.parse_args(argv)
    try:
        given, repo = settings(a.config, a.settings), Repo()
        conf = filled(given, repo)
        if conf is None:
            conf, a.dry_run = given, True
            print('Nothing is deleted, because nobody has filled in %s yet. Name there the branches to keep, or write [] if there are none.\n' % given['keep_list'])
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
                    work.append('%-50s %d commit%s, the last one: %s' % (b, n, '' if n == 1 else 's', quiet(run('git', 'log', '-1', '--format=%s', sha).stdout)))
        if doomed and conf['only_merged'] and not a.dry_run:
            run('git', 'fetch', '-q', 'origin')
            repo = Repo()
            conf = filled(given, repo) or {**given, 'keep': ['*']}
        for b, sha in doomed:
            error = None
            if conf['only_merged']:
                try:
                    delete, why, _ = decide(b, repo, conf)
                    still = delete and repo.running(b, sha)
                except Failed as e:
                    error = 'it is not known whether something still uses it. %s' % e
                else:
                    if still or not delete:
                        print('%s stays for now: %s' % (b, '%s has not ended yet' % still if still else why))
                        continue
            if a.dry_run and not error:
                continue
            error = error or repo.delete(b, sha)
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
