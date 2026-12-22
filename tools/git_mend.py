#!/usr/bin/env python3
"""One call, and a line or two of answer, for git work that otherwise takes many calls or a script of its own.

    git_mend.py trace NAME ...                  is this work in the main branch, and which commit brought it there?  A name
                                                is a commit, a branch, or a pattern for branches such as 'fix/*'.

Everywhere: -C FOLDER works in that folder, --onto BRANCH takes the place of the remote's main branch, and --remote NAME
that of origin.

Exit status: 0 all of it is in, 1 some is not or it did not work, 2 wrong usage.
Python 3.11 or later and git 2.40 or later.
"""
import argparse
import fnmatch
import os
import re
import subprocess
import sys


class Failed(Exception):
    """Why it did not work, for the person to read."""


class Clone:
    def __init__(self, path='.', remote='origin'):
        self.path, self.remote = path, remote

    def git(self, *args, ok=(0,), stdin=''):
        """Run git here.  Any other status than those in `ok` is a failure; ok=None allows all."""
        done = subprocess.run(['git', '-C', self.path, '-c', 'log.showSignature=false', *args], capture_output=True, encoding='utf-8', errors='surrogateescape', input=stdin)
        if ok is not None and done.returncode not in ok:
            raise Failed('git %s: %s' % (args[0], (done.stderr or done.stdout).strip()))
        return done

    def text(self, *args, ok=(0,), stdin=''):
        return self.git(*args, ok=ok, stdin=stdin).stdout.strip()

    def files(self, old, new):
        """The files that differ, both names if one was renamed"""
        return set(filter(None, self.git('diff-tree', '-r', '-z', '--name-only', old, new).stdout.split('\0')))

    def branches(self, prefix):
        """The commit of each branch under a prefix, the newest first"""
        lines = self.text('for-each-ref', '--sort=-committerdate', '--format=%(refname) %(objectname)', prefix).splitlines()
        return {ref.removeprefix(prefix): commit for ref, commit in map(str.split, lines) if ref != prefix + 'HEAD'}

    def commit(self, name):
        return self.text('rev-parse', '-q', '--verify', name + '^{commit}', ok=(0, 1, 128))

    def has(self, old, new):
        """Is `old` in the history of `new`?"""
        return self.git('merge-base', '--is-ancestor', old, new, ok=(0, 1)).returncode == 0

    def ahead(self, new, *old):
        return int(self.text('rev-list', '--count', new, '--not', *old))

    def fetch(self, onto=None):
        """Fetch every branch: (the main branch's name, its reference here, the names of the branches that the remote has).  What
        the remote no longer has stays here, because it may be the last copy."""
        told = self.git('ls-remote', '--symref', self.remote, 'HEAD', 'refs/heads/*').stdout
        base = onto or ''.join(re.findall(r'^ref: refs/heads/(\S+)\tHEAD', told, re.M)[:1])
        main, whole = 'refs/remotes/%s/%s' % (self.remote, base), self.text('rev-parse', '--is-shallow-repository') == 'true'
        self.git('fetch', '-q', '--no-tags', '--no-recurse-submodules', *['--unshallow'] * whole, self.remote, '+refs/heads/*:refs/remotes/%s/*' % self.remote)
        there = set(re.findall(r'\trefs/heads/(\S+)$', told, re.M))
        if base not in there:
            raise Failed('%s has no branch %s' % (self.remote, onto) if onto else '%s is empty, or names no main branch' % self.remote)
        return base, main, there

    def merges(self, since, pairs):
        """The tree that each merge of two commits would give, or None where files conflict.  `since` stands for the common commit
        of all, and one process does them all."""
        done = self.git('merge-tree', '--stdin', '--name-only', '--no-messages', stdin=''.join('%s -- %s %s\n' % (since, *pair) for pair in pairs)) if pairs else None
        return [tree if clean == '1' else None for clean, tree, *_ in (one.split('\0') for one in done.stdout.split('\0\0') if one)] if done else []

    def holder(self, old, new, after, base):
        """The first commit of `base` after a certain one that has all that changed from `old` to `new`"""
        files = self.files(old, new)
        paths = ['--', *[':(top,literal)' + name for name in files]] if not any('\n' in name for name in files) else []  # or look at every commit
        there = self.text('rev-list', '--reverse', '--first-parent', '--no-commit-header', '--format=%H %T', '--stdin', stdin='\n'.join(['%s..%s' % (after, base), *paths]))
        pairs = [line.split() for line in there.splitlines()] if files else []
        return next((by for (by, tree), merged in zip(pairs, self.merges(old, [(by, new) for by, _ in pairs])) if merged == tree), None)

    def entered(self, commit, base):
        """The commit on the line of `base` itself that brought a commit of its history: often a merge, else the commit itself"""
        later = set(self.text('rev-list', '--ancestry-path', commit + '..' + base).split())
        line = [one for one in self.text('rev-list', '--first-parent', commit + '..' + base).split() if one in later]
        return line[-1] if line and self.commit(line[-1] + '^') != commit else commit

    def landed(self, tip, base):
        """(the last commit of `tip` whose work is in `base`, the commit of `base` that brought it), or (None, None).  Both are
        the same if no other commit brought it.

        A squash or a rebase makes new commits, so the history does not show it.  But merging work into a commit that has it
        changes nothing there, whatever happened to the same lines later."""
        if self.has(tip, base):
            return tip, self.entered(tip, base)
        done = by = start = previous = None
        for line in self.text('rev-list', '--reverse', '--first-parent', '--parents', '%s..%s' % (base, tip)).splitlines():
            commit, _, *others = line.split() + [''] * (' ' not in line)
            fork = self.text('merge-base', base, commit, ok=(0, 1))
            # the base has a part of the branch, and the branch does not know it: is this part still as it was then?
            apart = done != by and not self.has(by, commit)
            whole = fork and (not apart or self.merges(start, [(commit, done)]) == [self.text('rev-parse', commit + '^{tree}')])
            if whole and not self.files(fork, commit):  # nothing of its own, so it is in if what came before is
                if done == previous and all(self.has(other, base) for other in others):
                    done, by = commit, commit if by == done else by
            else:
                way = whole and self.holder(fork, commit, fork, base) or apart and self.holder(done, commit, by, base)
                if way:
                    done, by, start = commit, way, fork
            previous = commit
        return done, by


def trace(clone, onto, names):
    """A line for each name, and whether all of their work is in the main branch"""
    base, main, there = clone.fetch(onto)
    known = clone.branches('refs/remotes/%s/' % clone.remote)
    known.pop(base)
    gone = set(known) - there
    for name, commit in clone.branches('refs/heads/').items():
        if name not in known and name != base:
            known[name] = commit
        elif not clone.has(commit, known.get(name, main)):
            known[name + ' here'] = commit  # it has work that was not pushed
    lines, well = [], True
    for name, commit in find(clone, names, known).items():
        done, by = clone.landed(commit, main)
        way = '' if by == done else ', as ' + clone.text('log', '-1', '--format=%h %s', by)
        said, when = ['in ' + base + way], ''
        if done != commit:
            well, more, when = False, clone.ahead(commit, done or main, main), clone.text('log', '-1', '--format=(%cr)', commit)
            said = ['%d commit%s not in %s' % (more, 's'[more == 1:], base)] + ['the work up to %s is%s' % ((done or '')[:7], way)] * bool(done)
        said += ['no longer on ' + clone.remote] * (name in gone)
        lines.append(' '.join([name + ':', '; '.join(said), *[when] * bool(when)]))
    return lines, well


def find(clone, names, known):
    """The commit for each name."""
    found = {}
    for name in names:
        here = {match: commit for match, commit in known.items() if fnmatch.fnmatchcase(match.removesuffix(' here'), name)}
        if not here and clone.commit(name):
            here = {name: clone.commit(name)}
        if not here:
            raise Failed('neither this clone nor %s knows %s' % (clone.remote, name))
        found.update(here)
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(prog='git_mend.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['trace'])
    ap.add_argument('what', nargs='+', help='see above')
    ap.add_argument('-C', dest='folder', default='.')
    ap.add_argument('--onto')
    ap.add_argument('--remote', default='origin')
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors='replace')  # a title may hold what this terminal cannot show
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
