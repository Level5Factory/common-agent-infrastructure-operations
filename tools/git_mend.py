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


def plain(*texts):
    """A title or file names, without what would break the line or steer the terminal"""
    return re.sub(r'[\x00-\x1f\x7f-\x9f]', lambda found: repr(found[0])[1:-1], ', '.join(sorted(texts)))


def count(number, thing):
    return '%d %s%s' % (number, thing, '' if number == 1 else 's')


class Clone:
    def __init__(self, path='.', remote='origin'):
        self.path, self.remote = path, remote

    def git(self, *args, ok=(0,), stdin=''):
        """Run git here.  Any other status than those in `ok` is a failure; ok=None allows all."""
        done = subprocess.run(['git', '-C', self.path, '-c', 'log.showSignature=false', *args], capture_output=True, encoding='utf-8', errors='surrogateescape', input=stdin)
        if ok is not None and done.returncode not in ok:
            raise Failed('git %s: %s' % (args[0], (done.stderr or done.stdout).strip()))
        return done

    def online(self, *args, stdin=''):
        """A git command that asks the remote.  A passing fault of the network gets three more tries."""
        for pause in (2, 4, 8, 0):
            done = self.git(*args, ok=None, stdin=stdin)
            if not done.returncode:
                return done
            if not pause or not PASSING.search(done.stderr):
                break
            time.sleep(pause)
        raise Failed(' '.join(done.stderr.split()) or 'git gave no reason')

    def text(self, *args, ok=(0,), stdin=''):
        return self.git(*args, ok=ok, stdin=stdin).stdout.strip()

    def names(self, command, *args):
        """File names, whatever characters they have."""
        return set(filter(None, self.git(command, '-z', *args).stdout.split('\0')))

    def files(self, old, new):
        """The files that differ, both names if one was renamed"""
        return self.names('diff-tree', '-r', '--name-only', old, new)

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
        return int(self.text('rev-list', '--count', new, '--not', *old))

    def title(self, commit):
        return plain(self.text('log', '-1', '--format=%h %s', commit))

    def changes(self):
        """The files that are not committed.  A submodule counts if its commit is another one."""
        return {line[3:] for line in self.names('status', '--porcelain', '--no-renames', '--untracked-files=all', '--ignore-submodules=dirty')}

    def fetch(self, onto=None):
        """Fetch every branch: (the main branch's name, its reference here, the names of the branches that the remote has).  What
        the remote no longer has stays here, because it may be the last copy."""
        told = self.online('ls-remote', '--symref', self.remote, 'HEAD', 'refs/heads/*').stdout
        base = onto or ''.join(re.findall(r'^ref: refs/heads/(\S+)\tHEAD', told, re.M)[:1])
        main, whole = 'refs/remotes/%s/%s' % (self.remote, base), self.text('rev-parse', '--is-shallow-repository') == 'true'
        self.online('fetch', '-q', '--no-tags', '--no-recurse-submodules', *['--unshallow'] * whole, self.remote, '+refs/heads/*:refs/remotes/%s/*' % self.remote)
        there = set(re.findall(r'\trefs/heads/(\S+)$', told, re.M))
        if base not in there:
            raise Failed('%s has no branch %s' % (self.remote, onto) if onto else '%s is empty, or names no main branch' % self.remote)
        return base, main, there

    def merged(self, ours, theirs, since=None):
        """What a merge would give, without doing it: (the tree, the files in conflict).  `since` stands for the common commit."""
        done = self.git('merge-tree', '--write-tree', '--name-only', '--no-messages', '-z', *['--merge-base=%s' % since] * bool(since), ours, theirs, ok=(0, 1))
        tree, *files = filter(None, done.stdout.split('\0'))
        for side in (ours, theirs):  # git calls a file that is in the way of a folder NAME~SIDE
            files = [name.partition('~' + side.replace('/', '_'))[0] for name in files]
        return tree, sorted(set(files)) if done.returncode else []

    def conflicts(self, ours, theirs, since=None):
        """The files in which a merge would conflict, by the names from before `theirs` renamed them"""
        fields = self.git('diff-tree', '-r', '-z', '-M', '--diff-filter=R', '--name-status', since or self.text('merge-base', ours, theirs), theirs).stdout.split('\0')
        before = dict(zip(fields[2::3], fields[1::3]))
        return {before.get(name, name) for name in self.merged(ours, theirs, since)[1]}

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
            whole = fork and (not apart or self.merges(start, [(commit, done)]) == [self.tree(commit)])
            if whole and not self.files(fork, commit):  # nothing of its own, so it is in if what came before is
                if done == previous and all(self.has(other, base) for other in others):
                    done, by = commit, commit if by == done else by
            else:
                way = whole and self.holder(fork, commit, fork, base) or apart and self.holder(done, commit, by, base)
                if way:
                    done, by, start = commit, way, fork
            previous = commit
        return done, by


def trace(clone, onto=None, names=()):
    """A line for each name, or for each branch that touches the same files; and whether all is well."""
    base, main, there = clone.fetch(onto)
    known = clone.branches('refs/remotes/%s/' % clone.remote)
    left = known.keys() - there  # copies of what the remote deleted.  A local branch may hold newer work, so it is only marked
    ours = clone.text('for-each-ref', '--format=%(refname:lstrip=2) %(upstream)%(upstream:track)', 'refs/heads')
    gone = left | set(re.findall(r'^(\S+) refs/remotes/%s/\1\[gone\]$' % re.escape(clone.remote), ours, re.M)) - there
    for name, commit in clone.branches('refs/heads/').items():
        if name not in known:
            known[name] = commit
        elif not clone.has(commit, known[name]):
            known[name + ' here'] = commit  # it has work that was not pushed
    head, lines, well = clone.commit('HEAD'), [], True
    edits = clone.changes() if clone.text('rev-parse', '--is-inside-work-tree') == 'true' else set()
    fork = head and clone.text('merge-base', main, head, ok=(0, 1))
    mine = edits | (clone.files(fork, head) & clone.files(clone.landed(head, main)[0] or fork, head) if fork else set())
    for name, commit in (find(clone, names, known) if names else {name: known[name] for name in known if mine and name not in left}).items():
        fork, share = clone.text('merge-base', main, commit, ok=(0, 1)), head and clone.text('merge-base', head, commit, ok=(0, 1))
        both = mine & clone.files(fork, commit) if fork else set()
        both &= clone.files(share, commit) if share else both  # what we both have is no news
        if not names and not both:
            continue
        done, by = clone.landed(commit, main)
        way, away = '' if by == done else ', as ' + clone.title(by), ['no longer on ' + clone.remote] * (name.removesuffix(' here') in gone)
        if done == commit:
            lines += ['%s: %s' % (name, '; '.join(['in %s%s' % (base, way), *away]))] * bool(names)
            continue
        both &= clone.files(done, commit) if done else both
        if not names and not both:
            continue
        said = ['%s not in %s' % (count(clone.ahead(commit, done or main, main), 'commit'), base), *away]
        if done:
            said.append('the work up to %s is%s' % (done[:7], way))
        whole = brought(clone, commit, main) if names else None
        if whole:
            said.append('a branch that holds it was merged as ' + clone.title(whole))
        conflicts = clone.conflicts(head, commit, done if done and clone.has(by, head) else None) if mine and share else set()
        if conflicts - mine and fork:  # main may conflict with it too
            conflicts -= clone.conflicts(main, commit, done) - mine
        if conflicts:
            said.append('conflicts with you in ' + plain(*conflicts))
        if both - conflicts:
            said.append('also changes ' + plain(*both - conflicts))
        lines.append('%s: %s (%s)' % (name, '; '.join(said), clone.text('log', '-1', '--format=%cr', commit)))
        well = False
    return lines or ['no other branch changes the same files'], well


def find(clone, names, known):
    """The commit for each name.  What is not here is fetched in one go."""
    found, missing = {}, []
    for name in names:
        here = {match: commit for match, commit in known.items() if fnmatch.fnmatchcase(match.removesuffix(' here'), name)}
        if not here and clone.commit(name):
            here = {name: clone.commit(name)}
        found.update(here)
        missing += [name] * (not here)
    if missing:
        there = clone.online('ls-remote', '--refs', clone.remote, *['refs/' + name for name in missing]).stdout.splitlines()
        more = {ref.removeprefix('refs/'): commit for commit, ref in (line.split('\t') for line in there)}
        more.update({name: name for name in missing if re.fullmatch('[0-9a-f]{40,}', name)})

        def check():
            unknown = [name for name in missing if not fnmatch.filter(more, name)]
            if unknown:
                raise Failed('neither this clone nor %s knows %s. A commit that is not here needs its full name' % (clone.remote, ', '.join(unknown)))

        check()
        clone.online('fetch', '-q', '--no-tags', '--no-recurse-submodules', '--stdin', clone.remote, stdin='\n'.join(more.values()))
        more = {name: clone.commit(commit) for name, commit in more.items() if clone.commit(commit)}  # a tag may name something else
        check()
        found.update(more)
    return found


def brought(clone, commit, main):
    """The commit of the main branch that brought a branch with this commit.  Later commits there may have changed or taken back
    what this one did, so that alone does not say that its work is in."""
    for tip in dict.fromkeys(clone.text('for-each-ref', '--contains', commit, '--format=%(objectname)').split()):
        done, by = clone.landed(clone.commit(tip), main) if tip != commit else (None, None)
        if done != by and clone.has(commit, done):
            return by
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(prog='git_mend.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['trace'])
    ap.add_argument('what', nargs='*', help='see above')
    ap.add_argument('-C', dest='folder', default='.')
    ap.add_argument('--onto')
    ap.add_argument('--remote', default='origin')
    a = ap.parse_intermixed_args(argv)  # names and options in any order, also with Python 3.11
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
