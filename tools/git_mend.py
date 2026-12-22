#!/usr/bin/env python3
"""One call, and a line or two of answer, for git work that otherwise takes many calls or a script of its own.

    git_mend.py trace NAME ...                  is this work in the main branch, and which commit brought it there?  A name
                                                is a commit, a branch, a pattern such as 'fix/*', or anything that the
                                                remote knows, such as pull/12/head.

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
import time

PASSING = re.compile(r'timed out|reset by peer|unexpected disconnect|RPC failed|early EOF|error: 5\d\d', re.I)


class Failed(Exception):
    """Why it did not work, for the person to read."""


def count(number, thing):
    return '%d %s%s' % (number, thing, '' if number == 1 else 's')


class Clone:
    def __init__(self, path='.', remote='origin'):
        self.path, self.remote = path, remote

    def git(self, *args, ok=(0,), stdin=''):
        """Run git here.  Any other status than those in `ok` is a failure; ok=None allows all."""
        done = subprocess.run(['git', '-C', self.path, '-c', 'log.showSignature=false', *args], capture_output=True, encoding='utf-8', errors='replace', input=stdin)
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

    def names(self, command, *args):
        """File names, whatever characters they have."""
        return set(filter(None, self.git(command, '-z', *args).stdout.split('\0')))

    def files(self, old, new):
        return self.names('diff', '--name-only', '--no-renames', old, new)

    def branches(self, prefix):
        """The commit of each branch under a prefix, the newest first"""
        lines = self.text('for-each-ref', '--sort=-committerdate', '--format=%(refname) %(objectname)', prefix).splitlines()
        return {ref.removeprefix(prefix): commit for ref, commit in map(str.split, lines) if ref != prefix + 'HEAD'}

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

    def fetch(self, onto=None):
        """Fetch every branch: (the main branch's name, its reference here)"""
        told = self.online('ls-remote', '--symref', self.remote, 'HEAD').stdout
        base = onto or ''.join(re.findall(r'^ref: refs/heads/(\S+)\tHEAD', told, re.M)[:1])
        main, whole = 'refs/remotes/%s/%s' % (self.remote, base), self.text('rev-parse', '--is-shallow-repository') == 'true'
        self.online('fetch', '-q', *['--unshallow'] * whole, '--prune', self.remote, '+refs/heads/*:refs/remotes/%s/*' % self.remote)
        if not self.commit(main):
            raise Failed('%s has no branch %s' % (self.remote, onto) if onto else '%s is empty, or names no main branch' % self.remote)
        return base, main

    def merges(self, pairs):
        """The tree that the merge of each two commits would give, or None where files conflict.  One process does them all."""
        done = self.git('merge-tree', '--stdin', '--name-only', '--no-messages', stdin=''.join('%s %s\n' % pair for pair in pairs)) if pairs else None
        return [tree if clean == '1' else None for clean, tree, *_ in (one.split('\0') for one in done.stdout.split('\0\0') if one)] if done else []

    def landed(self, tip, base):
        """(the last commit of `tip` whose work is in `base`, the commit of `base` that brought it), or (None, None).  Both are
        the same if no single commit brought it.

        A squash or a rebase makes new commits, so the history does not show it.  But merging work into a commit that has it
        changes nothing there, whatever happened to the same lines later."""
        tip, fork = self.commit(tip), self.text('merge-base', base, tip, ok=(0, 1))
        if not fork or self.has(tip, base):
            return (tip, tip) if fork else (None, None)
        files = self.files(fork, tip)
        paths = ['--', *[':(top,literal)' + name for name in files]] if len(files) < 500 else []
        there = [line.split() for line in self.text('log', '--reverse', '--first-parent', '--format=%H %T', '%s..%s' % (fork, base), *paths).splitlines()] if files else []
        for line in self.text('log', '--first-parent', '--format=%H %T %P', '%s..%s' % (base, tip)).splitlines():
            commit, tree, parent, *others = line.split() + [''] * (line.count(' ') < 2)
            if tree == self.tree(self.text('merge-base', base, commit)):  # it has no work of its own
                if others:  # because the base was merged into it when the work was in already
                    done, by = self.landed(parent, base)
                    return commit, by if done == parent != by else commit
                if commit == tip:
                    return tip, tip
                continue
            for (by, result), merged in zip(there, self.merges([(by, commit) for by, _ in there])):
                if merged == result:
                    return commit, by
        return None, None


def trace(clone, onto, names):
    """A line for each name, and whether all of their work is in the main branch"""
    base, main = clone.fetch(onto)
    known = clone.branches('refs/remotes/%s/' % clone.remote)
    known.pop(base)
    for name, commit in clone.branches('refs/heads/').items():
        if name not in known and name != base:
            known[name] = commit
        elif not clone.has(commit, known.get(name, main)):
            known[name + ' here'] = commit  # it has work that was not pushed
    lines: list[str] = []
    well = True
    for name, commit in find(clone, names, known).items():
        done, by = clone.landed(commit, main)
        if done != commit:
            done, by = brought(clone, commit, main) or (done, by)
        if done == commit:
            lines.append('%s: in %s%s' % (name, base, '' if by == commit else ' as ' + clone.title(by)))
            continue
        said = ['%s not in %s' % (count(clone.ahead(commit, done or main, main), 'commit'), base)]
        if done:
            said.append('the work up to %s is%s' % (done[:7], '' if by == done else ', as ' + clone.title(by)))
        lines.append('%s: %s (%s)' % (name, '; '.join(said), clone.text('log', '-1', '--format=%cr', commit)))
        well = False
    return lines, well


def find(clone, names, known):
    """The commit for each name.  What is not here is fetched in one go."""
    found, missing = {}, []
    for name in names:
        here = {match: known[match] for match in fnmatch.filter(known, name) + ([name + ' here'] if name + ' here' in known else [])}
        if not here and clone.commit(name):
            here = {name: clone.commit(name)}
        found.update(here)
        missing += [name] * (not here)
    if missing:
        there = clone.online('ls-remote', clone.remote, *['refs/' + name for name in missing]).stdout.splitlines()
        more = {ref.removeprefix('refs/'): commit for commit, ref in (line.split('\t') for line in there)}
        more.update({name: name for name in missing if re.fullmatch('[0-9a-f]{40,}', name)})
        unknown = [name for name in missing if not fnmatch.filter(more, name)]
        if unknown:
            raise Failed('neither this clone nor %s knows %s. A commit that is not here needs its full name' % (clone.remote, ', '.join(unknown)))
        clone.online('fetch', '-q', clone.remote, *more.values())
        found.update(more)
    return found


def brought(clone, commit, main):
    """The same for a commit from the middle of a branch, which later ones changed again: it came in with a later one."""
    for tip in set(clone.text('for-each-ref', '--contains', commit, '--format=%(objectname)').split()):
        done, by = clone.landed(tip, main)
        if done and clone.has(commit, done):
            return commit, by if by != done else commit
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(prog='git_mend.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['trace'])
    ap.add_argument('what', nargs='+', help='see above')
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
