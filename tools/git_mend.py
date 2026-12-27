#!/usr/bin/env python3
"""One call, and a line or two of answer, for git work that otherwise takes many calls or a script of its own.

    git_mend.py look  [FOLDER ...]              what is wrong here, each with the command that mends it: work that is only
                                                on this computer, a submodule out of step, a branch behind.  It changes nothing.
                                                --offline asks no server
    git_mend.py sync  [FOLDER ...]              bring the branch up to date and push it.  Works too where a squash or a
                                                rebase merged earlier commits of the branch.  -m TEXT commits everything
                                                first, --branch NAME starts a branch for it, --no-push leaves out the push
    git_mend.py trace [NAME ...]                is this work in the main branch, and which commit brought it there?  A name
                                                is a commit, a branch, a pattern such as 'fix/*', or anything that the
                                                remote knows, such as pull/12/head.  With no name: the branches that
                                                change the same files as you, and where they conflict

Everywhere: -C FOLDER works in that folder, and --remote NAME takes the place of origin.  With sync and trace, --onto BRANCH
takes the place of the remote's main branch.

`sync` never leaves you in the middle of a merge: it tries the merge first, and where files conflict it names them and leaves
them as they are.  It never replaces a commit on the remote.

Exit status: 0 all is well, 1 there is something to read or it did not work, 2 wrong usage.
Python 3.11 or later and git 2.40 or later.
"""
import argparse
import fnmatch
import functools
import glob
import os
import re
import shlex
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ME = 'git mend' if os.path.basename(sys.argv[0]) == 'git-mend' else 'python3 ' + shlex.quote(sys.argv[0])
# a new file with such a name is not committed for you
SECRET = re.compile(r'(^|/)([^/]*\.env(\.(?!example$|sample$|template$)[^/]*)?|\.netrc|\.npmrc|\.pypirc|id_(rsa|dsa|ecdsa|ed25519)|credentials\.json|[^/]*\.(pem|key|p12|pfx))$', re.I)
DISKS = '/sys/fs/ext4/*/errors_count'  # where Linux counts the errors that it found on a disk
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
        self.path, self.remote, self.default = path, remote, ''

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

    def address(self):
        return self.text('config', 'remote.%s.url' % self.remote, ok=(0, 1))

    def names(self, command, *args, skip=0):
        """File names, whatever characters they have.  `skip` leaves out what comes before each."""
        found = [name[skip:] for name in self.git(command, '-z', *args).stdout.split('\0')[:-1]]
        if '' in found:
            raise Failed('git %s names a file without a name, as when a damaged disk gives back zeros. Check the disk' % command)
        return set(found)

    def files(self, old, new):
        """The files that differ, both names if one was renamed"""
        return self.names('diff-tree', '-r', '--name-only', '--ignore-submodules=none', old, new)

    def branches(self, prefix):
        """The commit of each branch under a prefix, the newest first"""
        lines = self.text('for-each-ref', '--sort=-committerdate', '--format=%(refname) %(objectname)', prefix).splitlines()
        return {ref.removeprefix(prefix): commit for ref, commit in map(str.split, lines) if ref != prefix + 'HEAD'}

    def commit(self, name):
        return self.text('rev-parse', '-q', '--verify', name + '^{commit}', ok=(0, 1) if name == 'HEAD' else (0, 1, 128))  # a branch need not have an upstream

    def tree(self, commit):
        return self.text('rev-parse', commit + '^{tree}')

    def has(self, old, new):
        """Is `old` in the history of `new`?"""
        return self.git('merge-base', '--is-ancestor', old, new, ok=(0, 1)).returncode == 0

    def ahead(self, new, *old):
        return int(self.text('rev-list', '--count', new, '--not', *old))

    def title(self, commit):
        return plain(self.text('log', '-1', '--format=%h %s', commit))

    def branch(self):
        return self.text('symbolic-ref', '-q', 'HEAD', ok=(0, 1)).removeprefix('refs/heads/')  # --short adds heads/ if a tag has this name

    def changes(self, submodules='dirty'):
        """The files that are not committed.  A submodule counts if its commit is another one, unless `submodules` is "all"."""
        return self.names('status', '--porcelain', '--no-renames', '--untracked-files=all', '--ignore-submodules=' + submodules, skip=3)

    def moved(self):
        """{submodule: the commit recorded for it} where another commit is checked out"""
        fields = self.git('diff-files', '-z', '--ignore-submodules=dirty').stdout.split('\0')
        return {path: about.split()[2] for about, path in zip(fields[::2], fields[1::2]) if about.startswith(':160000 160000 ')}

    def stale(self):
        """The submodules that lack the commit recorded for them, or are at one that was recorded earlier.  To commit them would take
        back what somebody else recorded."""
        return [path for path, commit in self.moved().items()
                if self.git('-C', path, 'merge-base', '--is-ancestor', commit, 'HEAD', ok=None).returncode
                or self.text('log', '-1', '--format=%H', '--find-object=' + self.text('-C', path, 'rev-parse', 'HEAD'), 'HEAD', '--', ':(top,literal)' + path)]

    def follow(self):
        """Take the submodules to the commits recorded now, because git leaves them where they were.  Returns why it did not work."""
        moved = self.moved()
        try:
            if moved:
                self.online('submodule', '--quiet', 'update', '--recursive', '--', *moved)
            why = 'its settings keep it where it is'
        except Failed as e:
            why = str(e)
        return 'submodule %s is not at the commit recorded for it: %s' % (plain(*self.stale()), why) if moved and self.stale() else ''

    def cut(self):
        """The commits where the history of a shallow clone ends.  They came from the remote."""
        path = os.path.join(self.path, self.text('rev-parse', '--git-path', 'shallow'))
        if not os.path.exists(path):
            return []
        with open(path, encoding='utf-8') as f:
            return f.read().split()

    def busy(self):
        """The merge or the like that somebody began here and did not finish."""
        for name, what in (('MERGE_HEAD', 'merge'), ('rebase-merge', 'rebase'), ('rebase-apply', 'rebase'), ('CHERRY_PICK_HEAD', 'cherry-pick'), ('REVERT_HEAD', 'revert')):
            if os.path.exists(os.path.join(self.path, self.text('rev-parse', '--git-path', name))):
                return what
        return None

    def fetch(self, onto=None):
        """Fetch every branch: (the main branch's name, its reference here, the names of the branches that the remote has).  What
        the remote no longer has stays here, because it may be the last copy."""
        told = self.online('ls-remote', '--symref', self.remote, 'HEAD', 'refs/heads/*').stdout
        self.default = ''.join(re.findall(r'^ref: refs/heads/(\S+)\tHEAD', told, re.M)[:1])
        base = onto or self.default
        main, whole = 'refs/remotes/%s/%s' % (self.remote, base), self.text('rev-parse', '--is-shallow-repository') == 'true'
        self.online('fetch', '-q', '--no-tags', '--no-recurse-submodules', *['--unshallow'] * whole, self.remote, '+refs/heads/*:refs/remotes/%s/*' % self.remote)
        there = set(re.findall(r'\trefs/heads/(\S+)$', told, re.M))
        if base not in there:
            raise Failed('%s has no branch %s' % (self.remote, onto) if onto else '%s is empty, or names no main branch' % self.remote)
        return base, main, there

    def merged(self, ours, theirs, since=None):
        """What a merge would give, without doing it: (the tree, the files in conflict).  `since` stands for the common commit."""
        done = self.git('-c', 'merge.conflictStyle=merge', 'merge-tree', '--write-tree', '--name-only', '--no-messages', '-z', *['--merge-base=%s' % since] * bool(since), ours, theirs, ok=(0, 1))
        tree, *files = filter(None, done.stdout.split('\0'))
        for side in (ours, theirs):  # git calls a file that is in the way of a folder NAME~SIDE
            files = [name.partition('~' + side.replace('/', '_'))[0] for name in files]
        return tree, sorted(set(files)) if done.returncode else []

    def since(self, ours, theirs, *landed):
        """The commit to merge from where git knows less than we do: it has what both sides had already, and the work that one side
        has through main.  For each such work `landed` has its last commit and the one that brought it to the other side.  None
        where git's own choice is right."""
        base, found = self.text('merge-base', ours, theirs, ok=(0, 1)), None
        for done, by in landed:
            if not base or not done or self.has(by, ours) and self.has(by, theirs):  # then git knows of it, and `done` may hold more of main
                continue
            if self.has(base, done):
                base = found = done
            elif not self.has(done, base) and not self.has(by, base):
                tree, conflicts = self.merged(base, done, self.since(base, done, self.landed(done, base)))  # which may have had a part of it before
                if not conflicts:  # nobody sees this commit, so it needs no name of yours
                    base = found = self.text('-c', 'user.name=git mend', '-c', 'user.email=none', 'commit-tree', tree, '-p', base, '-p', done, '-m', 'what both have')
        return found

    def conflicts(self, ours, theirs, *landed):
        """The files in which a merge would conflict.  Work of one side that the other has through main is no conflict: `landed`
        are the last commits of such work and what brought them, and with each as the common commit it falls away."""
        return set.intersection(*(set(self.merged(ours, theirs, since)[1]) for since in {None, *(self.since(ours, theirs, pair) for pair in landed)}))

    def renamed(self, old, new):
        """{new name: old name}"""
        fields = self.git('diff-tree', '-r', '-z', '-M', '--diff-filter=R', '--name-status', old, new).stdout.split('\0')
        return dict(zip(fields[2::3], fields[1::3]))

    def merges(self, since, pairs):
        """The tree that each merge of two commits would give, or None where files conflict.  `since` stands for the common commit
        of all, and one process does them all."""
        done = self.git('merge-tree', '--stdin', '--name-only', '--no-messages', stdin=''.join('%s -- %s %s\n' % (since, *pair) for pair in pairs)) if pairs else None
        return [tree if clean == '1' else None for clean, tree, *_ in (one.split('\0') for one in done.stdout.split('\0\0') if one)] if done else []

    def holder(self, new, after, base, *old):
        """The first commit of `base` after a certain one that has all that changed from each of `old` to `new`"""
        files = set().union(*(self.files(one, new) for one in old))
        paths = ['--', *[':(top,literal)' + name for name in files]] if not any('\n' in name for name in files) else []  # or look at every commit
        there = self.text('rev-list', '--reverse', '--first-parent', '--no-commit-header', '--format=%H %T', '--stdin', stdin='\n'.join(['%s..%s' % (after, base), *paths]))
        pairs = [line.split() for line in there.splitlines()] if files else []
        trees = zip(*(self.merges(one, [(by, new) for by, _ in pairs]) for one in old))
        return next((by for (by, tree), merged in zip(pairs, trees) if {*merged} == {tree}), None)

    def entered(self, commit, base):
        """The commit on the line of `base` itself that brought a commit of its history: often a merge, else the commit itself"""
        later = set(self.text('rev-list', '--ancestry-path', commit + '..' + base).split())
        line = [one for one in self.text('rev-list', '--first-parent', commit + '..' + base).split() if one in later]
        return line[-1] if line and self.commit(line[-1] + '^') != commit else commit

    @functools.cache  # several names often lead to one commit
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
                way = whole and self.holder(commit, fork, base, fork) or apart and self.holder(commit, by, base, done)
                if fork and apart and not whole and not way:  # it may have been in as a whole before the base went back to a part of it
                    way = self.holder(commit, fork, by, fork, done)
                if way:
                    done, by, start = commit, way, fork
            previous = commit
        return done, by

    def taken_back(self, done, base):
        """The files in which `base` took back something of the work up to `done`: it would go in again without a conflict"""
        tree, conflicts = self.merged(base, done)

        def same(name):
            ours, both = (self.git('cat-file', 'blob', '%s:%s' % (one, name), ok=(0, 128)).stdout for one in (base, tree))
            both = re.sub(r'^<{7} [^\n]*\n(.*?)^={7}\n.*?^>{7} [^\n]*\n?', r'\1', both, flags=re.M | re.S)  # a conflict is no taking back
            return ours.rstrip('\n') == both.rstrip('\n')  # git ends a side of a conflict with a new line
        return {name for name in self.files(base, tree) if name not in conflicts or not same(name)}

    def take(self, other, since=None, replace=False):
        """Bring `other` into the branch, or name the files in conflict and change nothing.

        `since` is a commit of the branch whose work `other` has already: only what came later is new.  With `replace`
        those later commits move on top of `other`; otherwise a merge joins the two, and no commit is replaced."""
        old, (tree, conflicts) = self.commit('HEAD'), self.merged('HEAD', other, since)
        if conflicts:
            return conflicts
        if replace and since == old:
            self.git('reset', '-q', '--keep', other)
        elif replace:
            failed = self.git('rebase', '-q', '--no-update-refs', '--no-rebase-merges', '--onto', other, since, ok=None).returncode
            if failed and self.busy():
                self.git('rebase', '--abort')
            if failed or self.tree('HEAD') != tree:  # a merge among the commits held a change of its own, which a rebase leaves out
                self.git('reset', '-q', '--keep', old)
                return self.take(other, since)
        else:
            try:
                if since:  # the files first: so a stop half-way leaves changes to commit, and never a merge that left them out
                    self.git('read-tree', '-m', '-u', 'HEAD', tree)
                    title = 'Merge %s into %s\n' % (other.removeprefix('refs/remotes/') if '/' in other else self.title(other), self.branch())
                    for name, text in ('MERGE_MSG', title), ('MERGE_MODE', 'no-ff'), ('MERGE_HEAD', self.commit(other) + '\n'):
                        with open(os.path.join(self.path, self.text('rev-parse', '--git-path', name)), 'w', encoding='utf-8') as file:
                            file.write(text)
                    self.git('commit', '-q', '--no-edit')
                else:
                    self.git('merge', '-q', '--no-edit', '--ff', other)
            except Failed:  # a hook said no, for example
                self.git('merge', '--abort', ok=None)
                raise
        return []


# ---- look -------------------------------------------------------------------------------------------------------------
def look(clone, where, submodule_of=None, offline=False):
    """[(what is wrong here, the command that mends it)]"""
    git, mend, found = 'git -C ' + where, '%s sync -C %s' % (ME, where), []
    base, main, here, address, gone = '', 'refs/remotes/%s/HEAD' % clone.remote, clone.branch(), clone.address(), set()
    if address and not offline and not submodule_of:
        try:
            base, main, there = clone.fetch()
            gone = set(clone.branches('refs/remotes/%s/' % clone.remote)) - there
        except Failed as e:
            found.append((str(e), ''))
    main, remote = clone.commit(main), [*['--exclude=%s/%s' % (clone.remote, name) for name in gone], '--remotes']
    if clone.busy():
        found.append(('a %s is half done' % clone.busy(), '%s %s --continue, or --abort' % (git, clone.busy())))
    changed, new = clone.changes('all'), clone.names('ls-files', '--others', '--exclude-standard', ':/')
    if changed:
        found.append(('%s not committed%s' % (count(len(changed), 'file'), ', %d of them new' % len(new) if new else ''),
                      mend + ' -m TEXT' + ('' if here and here != base else ' --branch NAME')))
    stashed = len(clone.text('stash', 'list').splitlines())
    if stashed:
        found.append(('%s only in the stash' % count(stashed, 'change'), git + ' stash pop, or stash drop'))
    if not address and clone.commit('HEAD'):
        found.append(('no remote called %s, so everything is only here' % clone.remote, '%s remote add %s ADDRESS' % (git, clone.remote)))
    for branch, commit in clone.branches('refs/heads/').items() if address else ():
        only = clone.ahead(commit, *remote)
        # the project around a submodule names its commit, so there the work alone is not enough
        if only and (submodule_of or not main or clone.landed(commit, main)[0] != commit):
            found.append(('%s of %s only here' % (count(only, 'commit'), branch), '%s push -u %s %s' % (git, clone.remote, shlex.quote(branch))))
    if address and not here:
        only = clone.ahead('HEAD', *remote, '--branches', '--tags', *clone.cut())
        if only:
            found.append(('%s on no branch, and only here' % count(only, 'commit'), git + ' switch -c NAME'))
    modules = clone.git('submodule', 'status', ok=None)
    if modules.returncode:
        found.append((modules.stderr.strip(), ''))
    for line in modules.stdout.splitlines():
        path = shlex.quote(line[1:].split(' ', 1)[1].rsplit(' (', 1)[0])  # a name in a repository must not become a command
        if line[0] == '-':
            found.append(('submodule %s is not downloaded' % path, '%s submodule update --init %s' % (git, path)))
        elif line[0] in '+U':
            found.append(('submodule %s is not at the commit recorded for it' % path, '%s submodule update %s to take it there, or add %s to record where it is' % (git, path, path)))
    if base and here and clone.text('merge-base', main, 'HEAD', ok=(0, 1, 128)):  # else it has no commit, or a history of its own
        behind = clone.ahead(main, 'HEAD')
        done, by = clone.landed(clone.commit('HEAD'), main)
        if done and done != by and done == clone.commit('HEAD'):
            found.append(('%s has the work of %s, as %s' % (base, here, clone.title(by)), mend))
        elif behind:
            found.append(('%s lacks %s of %s' % (here, count(behind, 'commit'), '%s/%s' % (clone.remote, base)), mend))
    return found


def clones(folder):
    """The clones in a folder, or the one that it is part of: (path, None or (the clone it is a submodule of, its path there))"""
    top = subprocess.run(['git', '-C', folder, 'rev-parse', '--show-cdup'], capture_output=True, text=True)
    tops = [os.path.normpath(os.path.join(folder, top.stdout.strip()))] if not top.returncode else []
    for path, folders, files in os.walk(folder) if not tops else []:
        found = '.git' in folders + files
        tops += [os.path.normpath(path)] * found
        folders[:] = [] if found or path[len(folder):].count(os.sep) > 2 else sorted(folders)
    for top in tops:
        yield top, None
        inside = subprocess.run(['git', '-C', top, 'submodule', '--quiet', 'foreach', '--recursive', 'echo "$toplevel" && echo "$sm_path"'], capture_output=True, text=True)
        lines = inside.stdout.splitlines()
        for parent, path in zip(lines[::2], lines[1::2]):
            yield os.path.relpath(os.path.join(parent, path)), (os.path.relpath(parent), path)


def look_all(what, remote, offline):
    """The lines to print, and whether all is well"""
    lines: list[str] = []
    places: list[tuple] = []
    for name in what or ['.']:
        if os.path.isdir(name):
            places += clones(name)
            continue
        raise Failed('%s is no folder' % name)

    def one(place):
        try:
            return look(Clone(place[0], remote), shlex.quote(place[0]), place[1], offline)
        except Failed as e:
            return [('not looked at: %s' % e, '')]

    with ThreadPoolExecutor(8) as pool:
        for (path, _), found in zip(places, pool.map(one, places)):
            lines += ['%s: %s%s' % (path, text, ' -> ' + command if command else '') for text, command in found]
    for path in glob.glob(DISKS) if places else []:
        with open(path) as f:
            if int(f.read()):
                lines.append('the disk %s has errors, so files and what git says about them may be wrong. Push nothing from here before it is checked' % path.split('/')[-2])
    return lines or ['%s, nothing to mend' % count(len(places), 'clone') if places else 'there is no clone here'], not lines


# ---- sync and trace --------------------------------------------------------------------------------------------------
def sync(clone, onto=None, text=None, start=None, push=True):
    """Commit, bring up to date and push.  Returns what it did."""
    if clone.busy():
        raise Failed('a %s is half done here. Finish it, or undo it with git %s --abort' % ((clone.busy(),) * 2))
    torn = clone.names('diff', '--name-only', '--diff-filter=U')  # as after git stash pop, which leaves no other trace
    if torn:
        raise Failed('conflicts are not resolved in %s. Resolve them, and git add the files' % plain(*torn))
    clone.path = os.path.join(clone.path, clone.text('rev-parse', '--show-cdup'))
    old = clone.stale()
    if old:
        raise Failed('submodule %s lacks the commit that is recorded for it, or is at one that was recorded earlier, as after a plain pull. '
                     'Run git submodule update on it, or git add it yourself' % plain(*old))
    here, changed, said = start or clone.branch(), clone.changes(), []
    if not here:
        raise Failed('no branch is checked out. --branch NAME makes one here')
    if changed and not text:
        raise Failed('%s not committed. -m TEXT commits them' % count(len(changed), 'file'))
    base, main, there = clone.fetch(onto)
    if here != clone.branch():
        if here in there:
            raise Failed('%s has a branch %s already. Take another name, or go on with that one: git switch %s' % (clone.remote, here, here))
        clone.git('switch', '-q', '-c', here)
    there = clone.commit('refs/remotes/%s/%s' % (clone.remote, here)) if here in there else ''
    if here in (base, clone.default):  # nothing is pushed to the remote's own main branch, whatever --onto says
        if changed or not clone.has('HEAD', there):
            raise Failed('there is work on %s itself. --branch NAME puts it on a branch' % here)
        clone.git('merge', '-q', '--ff-only', there)
        line, left = '%s is at %s' % (here, clone.title('HEAD')), clone.follow()
        if left:
            raise Failed('%s; %s' % (line, left))
        return line
    if changed:
        new = clone.names('ls-files', '--others', '--exclude-standard', ':/')
        secret, inner = list(filter(SECRET.search, new)), [name for name in new if name.endswith('/')]
        if inner:
            raise Failed('nothing is committed, because this is a clone of its own: %s. Move or ignore it, or make it a submodule' % plain(*inner))
        if secret:
            raise Failed('nothing is committed, because these new files may hold secrets: %s. Ignore them, or git add them yourself' % plain(*secret))
        clone.git('add', '-A')
        clone.git('commit', '-q', '-m', text)
        said.append('committed %s' % count(len(changed), 'file'))

    def bring(what, since, replace=True):
        # commits that a branch on the remote has too, this one or one that it is built on, are never replaced by others
        alone = replace and bool(since) and clone.ahead('HEAD', since) == clone.ahead('HEAD', since, '--remotes=' + clone.remote)
        try:
            return clone.take(what, since, replace=alone)
        except Failed as e:  # a hook said no, or a file is in the way
            raise Failed('; '.join([*said, *filter(None, [clone.follow()]), 'not pushed: %s' % e])) from None

    def approach(what, replace, *landed):
        """Files conflict.  Take in at least the commits there that hold work of both sides, because git merge starts from them: so it
        finds the real conflicts only, and takes back nothing."""
        for one in dict.fromkeys(commit for pair in landed for commit in pair if commit and clone.has(commit, what)):
            both = [pair for pair in landed if pair[0] and (clone.has(pair[0], one) or clone.has(pair[1], one))]
            if not clone.has(one, 'HEAD') and not bring(one, clone.since('HEAD', one, *both), replace):
                said.append('took in ' + clone.title(one))
    ours = '%s/%s' % (clone.remote, here)
    known = there and clone.text('merge-base', '--fork-point', 'refs/remotes/' + ours, 'HEAD', ok=(0, 1))  # the last commit that came from there or went there
    if known and not clone.has(known, there) and clone.landed(known, main)[0] != known:
        raise Failed('; '.join([*said, 'not pushed: somebody replaced commits of %s, and this branch still has them. git rebase --onto %s %s keeps what came after them' % (ours, ours, known[:7])]))
    conflicts, back, lacks = [], set(), there and not clone.has(there, 'HEAD')
    taken = clone.landed(there, main) if lacks else (there, None)
    if lacks and (taken[0] != there or not clone.has('HEAD', main)):  # with nothing to push, there is no need for what has landed
        # each side may have work of the other through main, as after somebody else brought the branch up to date
        sides = (clone.landed(clone.commit('HEAD'), main), there), (taken, 'HEAD')
        both = [pair for pair, side in sides if pair[0] and clone.has(pair[1], side)]
        conflicts = bring(there, clone.since('HEAD', there, *both))
        if conflicts:
            approach(there, True, *both)
            raise Failed('; '.join([*said, *filter(None, [clone.follow()]), 'not pushed: %s has other commits, which conflict in %s. Run git merge %s' % (ours, plain(*conflicts), ours)]))
        said.append('took in what %s had' % ours)
    if not clone.has(main, 'HEAD') and clone.text('merge-base', main, 'HEAD', ok=(0, 1)):  # else it has a history of its own
        (done, by), behind = clone.landed(clone.commit('HEAD'), main), clone.ahead(main, 'HEAD')
        both = [(done, by), taken if taken[1] and clone.has(there, 'HEAD') else (None, None)]
        landed, before = clone.since('HEAD', main, *both), clone.commit('HEAD')
        back = set().union(*(clone.taken_back(one, main) for one, way in both if one != way)) if landed else set()
        # what the remote has stays in the branch, so that no push replaces it.  If all has landed, there is nothing to push
        replace = not back and (landed == before or not there or clone.has(there, main))
        conflicts = bring(main, landed or (None if there else clone.text('merge-base', main, 'HEAD')), replace)
        if not conflicts:
            back &= clone.files(before, 'HEAD')  # you may have taken it back too
        if conflicts:
            approach(main, replace, *both)
        elif landed and done != by:
            said.append('%s %s the work up to %s already, as %s' % (base, 'had' if back else 'has', done[:7], clone.title(by)))
        said.append('conflicts with %s in %s, so it is not brought up to date. Run git merge %s/%s' % (base, plain(*conflicts), clone.remote, base)
                    if conflicts else 'took in %s of %s' % (count(behind, 'commit'), base))
        if back:
            said.append('%s took back what it had of your work in %s. git log %s/%s -- FILE shows where, and git revert of that commit brings it again'
                        % (base, plain(*back), clone.remote, base))
    left, own = clone.follow(), clone.ahead('HEAD', main)
    said += [left] * bool(left)
    if clone.has('HEAD', main):
        said.append('it has no work that %s lacks' % base)
    elif push and there != clone.commit('HEAD'):
        try:
            clone.online('push', '-q', '-u', '--recurse-submodules=check', clone.remote, 'HEAD:refs/heads/' + here)
        except Failed as e:
            raise Failed('; '.join([*said, 'not pushed: %s' % e])) from None
        said.append('pushed')
    line = '%s: %s' % (here, '; '.join(said + ['%s ahead of %s' % (count(own, 'commit'), base)] * bool(own)))
    if conflicts or left or back:
        raise Failed(line)
    return line


def trace(clone, onto=None, names=()):
    """A line for each name, or for each branch that touches the same files; and whether all is well."""
    base, main, there = clone.fetch(onto)
    known = clone.branches('refs/remotes/%s/' % clone.remote)
    ours, here = clone.text('for-each-ref', '--format=%(refname:lstrip=2) %(upstream)%(upstream:track)', 'refs/heads'), clone.branches('refs/heads/')
    gone = {*known, *re.findall(r'^(\S+) refs/remotes/%s/\1\[gone\]$' % re.escape(clone.remote), ours, re.M)} - there
    branch, left = clone.branch(), gone - here.keys()  # only a copy of what the remote deleted.  A local branch may hold newer work, so it is just marked
    earlier = clone.text('rev-list', '-g', 'refs/heads/' + branch, ok=(0, 128)).split() if branch else []
    if known.get(branch) in earlier and not clone.has('HEAD', known[branch]):
        left.add(branch)  # my own branch before I amended or rebased it, and nobody pushed to it since
    for name, commit in here.items():
        if name not in known:
            known[name] = commit
        elif not clone.has(commit, known[name]):
            known[name + ' here'] = commit  # it has work that was not pushed
    head, lines, well = clone.commit('HEAD'), [], True
    edits = clone.changes() if clone.text('rev-parse', '--is-inside-work-tree') == 'true' else set()
    fork = head and clone.text('merge-base', main, head, ok=(0, 1))
    start, start_by = clone.landed(head, main) if fork else (None, None)
    own = clone.files(fork, head) & clone.files(start or fork, head) if fork else set()
    mine = edits | own
    for name, commit in (find(clone, names, known) if names else {name: known[name] for name in known if mine and name not in left}).items():
        fork, share = clone.text('merge-base', main, commit, ok=(0, 1)), head and clone.text('merge-base', head, commit, ok=(0, 1))
        both = mine & clone.files(fork, commit) if fork else set()
        both &= clone.files(share, commit) if share else both  # what we both have is no news
        if not names and not both:
            continue
        done, by = clone.landed(commit, main)
        way, away = '' if by == done else ', as ' + clone.title(by), ['no longer on ' + clone.remote] * (name.removesuffix(' here') in gone)
        undone = clone.taken_back(done, main) if names and done != by else ()
        if undone:
            away.append('%s took back a part of it since, in %s' % (base, plain(*undone)))
            well = False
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
        clash = clone.conflicts(head, commit, *((tip, there) for tip, there, side in ((done, by, head), (start, start_by, commit)) if tip and clone.has(there, side))) if own and share else set()
        if clash - (own & both):  # it renamed a file of mine, or main conflicts there with one of us
            before, others = clone.renamed(share, commit), clone.conflicts(head, main, (start, start_by))
            others |= clone.conflicts(main, commit, (done, by)) if fork else set()
            called = {name: name if name in own else before.get(name, name) for name in clash}
            clash = {called[name] for name in clash if called[name] in own & both or name not in others}
        if clash:
            said.append('conflicts with you in ' + plain(*clash))
        if both - clash:
            said.append('also changes ' + plain(*both - clash))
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
    ap.add_argument('command', choices=['look', 'sync', 'trace'])
    ap.add_argument('what', nargs='*', help='see above')
    ap.add_argument('-C', dest='folder', default='.')
    ap.add_argument('-m', dest='text')
    ap.add_argument('--branch')
    ap.add_argument('--onto')
    ap.add_argument('--remote', default='origin')
    ap.add_argument('--no-push', action='store_true')
    ap.add_argument('--offline', action='store_true')
    a = ap.parse_intermixed_args(argv)  # names and options in any order, also with Python 3.11
    for flag, given, commands in (('-m', a.text, ['sync']), ('--branch', a.branch, ['sync']), ('--no-push', a.no_push, ['sync']),
                                  ('--onto', a.onto, ['sync', 'trace']), ('--offline', a.offline, ['look'])):
        if given and a.command not in commands:  # or trace -m TEXT would look as if it had saved something
            ap.error('%s goes with %s' % (flag, ' and '.join(commands)))
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors='replace')  # a title may hold what this terminal cannot show
    for name in [name for name in os.environ if name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_PREFIX')]:
        del os.environ[name]  # git sets these for a command of its own, and they would hide the other clones
    os.environ.update(LC_ALL='C', GIT_TERMINAL_PROMPT='0', GIT_EDITOR='true')
    status = 0
    if a.command != 'sync':
        try:
            lines, well = trace(Clone(a.folder, a.remote), a.onto, a.what) if a.command == 'trace' else look_all(
                [os.path.join(a.folder, name) if os.path.isdir(os.path.join(a.folder, name)) else name for name in a.what or ['']], a.remote, a.offline)
            print('\n'.join(lines))
            return 0 if well else 1
        except Failed as e:
            print(e, file=sys.stderr)
            return 1
    for folder in a.what or ['.']:
        where = shlex.quote(folder) + ': ' if a.what else ''
        try:
            print(where + sync(Clone(os.path.join(a.folder, folder), a.remote), a.onto, a.text, a.branch, not a.no_push))
        except Failed as e:
            print('%s%s' % (where, e), file=sys.stderr)
            status = 1
    return status


if __name__ == '__main__':
    sys.exit(main())
