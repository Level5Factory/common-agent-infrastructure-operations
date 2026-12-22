#!/usr/bin/env python3
"""One call, and a line or two of answer, for git work that otherwise takes many calls or a script of its own.

    git_mend.py trace [NAME ...]                is this work in the main branch, and which commit brought it there?  A name
                                                is a commit, a branch, a pattern such as 'fix/*', or anything that the
                                                remote knows, such as pull/12/head.  With no name: the branches that
                                                change the same files as you, and where they conflict

Everywhere: -C FOLDER works in that folder, --onto BRANCH takes the place of the remote's main branch, and --remote NAME
that of origin.

Exit status: 0 all is well, 1 there is something to read or it did not work, 2 wrong usage.
Python 3.11 or later and git 2.40 or later.
"""
import argparse
import fnmatch
import os
import re
import subprocess
import sys
import time

PASSING = re.compile(r'timed out|reset by peer|unexpected disconnect|RPC failed|early EOF|error: 5\d\d', re.I)


class Failed(Exception):
    """Why it did not work, for the person to read."""


def count(number, thing):
    return '%d %s%s' % (number, thing, '' if number == 1 else 's')


class Clone:
    def __init__(self, path='.', remote='origin'):
        self.path, self.remote = path, remote

    def git(self, *args, ok=(0,)):
        """Run git here.  Any other status than those in `ok` is a failure; ok=None allows all."""
        done = subprocess.run(['git', '-C', self.path, '-c', 'log.showSignature=false', *args], capture_output=True, encoding='utf-8', errors='replace', stdin=subprocess.DEVNULL)
        if ok is not None and done.returncode not in ok:
            raise Failed('git %s: %s' % (args[0], (done.stderr or done.stdout).strip()))
        return done

    def online(self, *args):
        """A git command that asks the remote.  A passing fault of the network gets three more tries."""
        for pause in (2, 4, 8, 0):
            done = self.git(*args, ok=None)
            if not done.returncode:
                return done
            if not pause or not PASSING.search(done.stderr):
                break
            time.sleep(pause)
        raise Failed((done.stderr.strip().splitlines() or ['git gave no reason'])[-1])

    def text(self, *args, ok=(0,)):
        return self.git(*args, ok=ok).stdout.strip()

    def names(self, *args):
        """File names, whatever characters they have."""
        return set(filter(None, self.git(*args, '-z').stdout.split('\0')))

    def commit(self, name):
        return self.text('rev-parse', '-q', '--verify', name + '^{commit}', ok=(0, 1, 128))

    def tree(self, commit):
        return self.text('rev-parse', commit + '^{tree}')

    def has(self, old, new):
        """Is `old` in the history of `new`?"""
        return self.git('merge-base', '--is-ancestor', old, new, ok=(0, 1)).returncode == 0

    def ahead(self, new, *old):
        return int(self.text('rev-list', '--count', '--no-merges', new, '--not', *old))

    def title(self, commit):
        return self.text('log', '-1', '--format=%h %s', commit)

    def branch(self):
        return self.text('symbolic-ref', '-q', '--short', 'HEAD', ok=(0, 1))

    def changes(self):
        """The files that are not committed, and those of them that are new.  A submodule counts if its commit is another one."""
        lines = self.names('status', '--porcelain', '--no-renames', '--untracked-files=all', '--ignore-submodules=dirty')
        return {line[3:] for line in lines}, {line[3:] for line in lines if line.startswith('??')}

    def fetch(self, onto=None, branch=None, everything=False):
        """Fetch what is asked for: (the main branch's name, its reference here, the commit of `branch` on the remote or '')"""
        asked = ['refs/heads/' + name for name in (onto, branch) if name]
        told = self.online('ls-remote', '--symref', self.remote, 'HEAD', *asked).stdout.splitlines()
        found = dict(line.split('\t')[::-1] for line in reversed(told))  # HEAD has two lines, and the first says the branch
        base = onto or found.get('HEAD', '').removeprefix('ref: refs/heads/')
        if onto and asked[0] not in found or not base:
            raise Failed('%s has no branch %s' % (self.remote, onto) if onto else '%s is empty, or names no main branch' % self.remote)
        wanted = ['*'] if everything else [base] + [branch] * ('refs/heads/%s' % branch in found and branch != base)
        whole = ['--unshallow'] if self.text('rev-parse', '--is-shallow-repository') == 'true' else []
        self.online('fetch', '-q', *whole, *['--prune'] * everything, self.remote, *['+refs/heads/%s:refs/remotes/%s/%s' % (name, self.remote, name) for name in wanted])
        return base, 'refs/remotes/%s/%s' % (self.remote, base), found.get('refs/heads/%s' % branch, '')

    def merged(self, ours, theirs, since=None):
        """What a merge would give, without doing it: (the tree, the files in conflict).  `since` stands for the common commit."""
        done = self.git('merge-tree', '--write-tree', '--name-only', '--no-messages', '-z', *['--merge-base=%s' % since] * bool(since), ours, theirs, ok=(0, 1))
        tree, *files = filter(None, done.stdout.split('\0'))
        return tree, sorted(set(files)) if done.returncode else []

    def landed(self, tip, base):
        """(the last commit of `tip` whose work is in `base`, the commit of `base` that brought it), or (None, None).

        A squash or a rebase makes new commits, so the history does not show it.  But merging work into a commit that has it
        changes nothing there, whatever happened to the same lines later."""
        fork = self.text('merge-base', base, tip, ok=(0, 1))
        if not fork or self.has(tip, base):
            return (tip, tip) if fork else (None, None)
        files = self.names('diff', '--name-only', '--no-renames', fork, tip)
        paths = ['--', *[':(top,literal)' + name for name in files]] if len(files) < 500 else []
        there = [line.split() for line in self.text('log', '--reverse', '--first-parent', '--format=%H %T', '%s..%s' % (fork, base), *paths).splitlines()] if files else []
        for line in self.text('log', '--first-parent', '--format=%H %T', '%s..%s' % (base, tip)).splitlines() if there else []:
            commit, tree = line.split()
            if tree != self.tree(self.text('merge-base', base, commit)):  # else it has no work of its own
                for by, result in there:
                    if self.merged(by, commit) == (result, []):
                        return commit, by
        return None, None

def trace(clone, onto=None, names=()):
    """A line for each name, or for each branch that touches the same files; and whether all is well."""
    base, main, _ = clone.fetch(onto, everything=not names or any('*' in name for name in names))
    prefix = 'refs/remotes/%s/' % clone.remote
    branches = [line.split() for line in clone.text('for-each-ref', '--sort=-committerdate', '--format=%(refname) %(objectname)', prefix).splitlines()]
    known = {ref.removeprefix(prefix): commit for ref, commit in branches if ref not in (prefix + 'HEAD', main)}
    if not names:
        known.pop(clone.branch(), '')
    fork = clone.text('merge-base', main, 'HEAD', ok=(0, 1))
    mine = clone.changes()[0] | (clone.names('diff', '--name-only', fork, 'HEAD') if fork else set())
    lines: list[str] = []
    well = True
    for name, commit in (find(clone, names, known) if names else known).items():
        fork = clone.text('merge-base', main, commit, ok=(0, 1))
        both = mine & clone.names('diff', '--name-only', fork, commit) if fork else set()
        if not names and not both:
            continue
        done, by = clone.landed(commit, main)
        if done == commit:
            if names:
                lines.append('%s: in %s%s' % (name, base, '' if by == commit else ' as ' + clone.title(by)))
            continue
        said = ['%s not in %s' % (count(clone.ahead(commit, done or main, main), 'commit'), base)]
        if done:
            said.append('the work up to %s is, as %s' % (done[:7], clone.title(by)))
        conflicts = clone.merged('HEAD', commit)[1] if both else []
        if conflicts:
            said.append('conflicts with you in ' + ', '.join(conflicts))
        if both - set(conflicts):
            said.append('also changes ' + ', '.join(sorted(both - set(conflicts))))
        lines.append('%s: %s (%s)' % (name, '; '.join(said), clone.text('log', '-1', '--format=%cr', commit)))
        well = False
    return lines or ['no other branch changes the same files'], well


def find(clone, names, known):
    """The commit for each name.  What is not here is fetched in one go."""
    found, missing = {}, []
    for name in names:
        here = {name: known.get(name) or clone.commit(name)} if '*' not in name else {b: known[b] for b in fnmatch.filter(known, name)}
        found.update(here)
        missing += [name] * (not any(here.values()))
    if missing:
        there = clone.online('ls-remote', clone.remote, *['refs/' + name for name in missing]).stdout.splitlines()
        more = {ref.removeprefix('refs/'): commit for commit, ref in (line.split('\t') for line in there)}
        more.update({name: name for name in missing if re.fullmatch('[0-9a-f]{40,}', name)})
        unknown = [name for name in missing if not fnmatch.filter(more, name)]
        if unknown:
            raise Failed('neither this clone nor %s knows %s. A commit that is not here needs its full name' % (clone.remote, ', '.join(unknown)))
        clone.online('fetch', '-q', clone.remote, *more.values())
        found.update(more)
    return {name: commit for name, commit in found.items() if commit}


def main(argv=None):
    ap = argparse.ArgumentParser(prog='git_mend.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['trace'])
    ap.add_argument('what', nargs='*', help='see above')
    ap.add_argument('-C', dest='folder', default='.')
    ap.add_argument('--onto')
    ap.add_argument('--remote', default='origin')
    a = ap.parse_args(argv)
    for name in [name for name in os.environ if name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_PREFIX')]:
        del os.environ[name]  # git sets these for a command of its own, and they would hide the other clones
    os.environ.update(LC_ALL='C', GIT_TERMINAL_PROMPT='0')
    try:
        lines, well = trace(Clone(a.folder, a.remote), a.onto, a.what)
    except Failed as e:
        print(e, file=sys.stderr)
        return 1
    print('\n'.join(lines))
    return 0 if well else 1


if __name__ == '__main__':
    sys.exit(main())
