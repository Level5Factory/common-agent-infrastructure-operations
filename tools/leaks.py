#!/usr/bin/env python3
"""Stop private terms before they reach a repository or a page that others can read.  It never prints the term itself.

    leaks.py PATH ...               files, or folders of a git repository (what git ignores is left out); `-` reads a text
    leaks.py --history              all branches, tags and commits here: added lines, names, messages, authors and time zones
    leaks.py --push REMOTE URL      the same for what a push would add; for git's pre-push hook

The private lists come from --list FILE, from LEAKS_LISTS (a path, or several as in PATH), or from `git config leaks.list`.
Ends with 0 when nothing was found, with 1 when something was, and with 2 when it could not check.
Python 3.11 or later and git.  See docs/leaks.md.
"""
import argparse
import collections
import os
import re
import subprocess
import sys
import tempfile

WORDS = ('re', 'zone', 'author', 'private')  # a line that starts with one of these and a colon is not a plain term


# a merge is shown once against each parent (-m), and no setting of the user changes the form
LOG = ('git --no-replace-objects -c core.quotePath=false -c log.diffMerges=separate log --stdin --format=commit_%H_%P -m --root -U0 --text '
       '--no-renames --no-color --no-ext-diff --no-textconv --no-show-signature --no-relative --submodule=short --src-prefix=a/ --dst-prefix=b/').split()


class Unchecked(Exception):
    """Something could not be checked, so nothing may pass."""


def git(*args, given=None):
    r = subprocess.run(['git', '--no-replace-objects', *args], capture_output=True, input=given)
    if r.returncode:
        raise Unchecked('git %s: %s' % (args[0], text_of(r.stderr).strip()))
    return r.stdout


def text_of(data):
    return data.decode('utf-8', 'replace')


def content(path):
    try:
        if os.path.islink(path):
            return os.fsencode(os.readlink(path))
        with open(path, 'rb') as f:
            return f.read()
    except OSError as e:
        raise Unchecked('a file cannot be read: %s' % e.strerror) from e


# ---- the lists --------------------------------------------------------------------------------------------------------
class List:
    """One organization's private terms, and what else it asks of a commit."""

    def __init__(self, number, path):
        self.name, self.terms, self.zones, self.authors, self.homes = 'list %d' % number, [], [], [], []
        try:
            lines = content(path).decode('utf-8-sig').splitlines()
        except ValueError as e:
            raise Unchecked('%s is not in UTF-8' % self.name) from e
        for n, line in enumerate(lines, 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            word, colon, rest = line.partition(':')
            if not colon or word not in WORDS:
                word, rest = 'term', line
            try:
                self.add(n, word, rest.strip())
            except re.error as e:
                raise Unchecked('%s, line %d is not a regular expression' % (self.name, n)) from e
        if not (self.terms or self.zones or self.authors):
            raise Unchecked('%s asks for nothing' % self.name)

    def add(self, n, word, rest):
        if not rest:
            raise Unchecked('%s, line %d is empty after `%s:`' % (self.name, n, word))
        if word == 'zone':
            self.zones.append(rest)
        elif word == 'author':
            self.authors.append(re.compile(rest, re.I))
        elif word == 'private':
            self.homes.append(address(rest))
            if len(self.homes[-1]) < 2:
                raise Unchecked('%s, line %d needs an owner and a name, such as acme/tools' % (self.name, n))
        else:
            if word == 'term':  # as a whole word: not inside a longer one, but beside a sign or an underscore
                rest = r'(?<![^\W_])%s(?![^\W_])' % r'\s+'.join(map(re.escape, rest.split()))
            self.terms.append((n, re.compile(rest, re.I)))

    def keeps(self, url):
        """Whether the terms may go to this repository, because it is one of the private ones that the list names."""
        parts = address(url)
        return any(parts[-len(home):] == home for home in self.homes)


def address(url):
    """The parts of a repository's address, so that `acme/tools` is the end of https://github.com/acme/tools.git."""
    return [p for p in re.split(r'[/:]+', re.sub(r'(\.git)?/*$', '', url.strip().lower())) if p]


def lists(given):
    paths = given or [p for p in os.environ.get('LEAKS_LISTS', '').split(os.pathsep) if p]
    if not paths:
        r = subprocess.run(['git', 'config', '--type=path', '--get-all', 'leaks.list'], capture_output=True, text=True)
        paths = r.stdout.splitlines()
    if not paths:
        raise Unchecked('there is no list of private terms: give --list, LEAKS_LISTS or `git config leaks.list`')
    return [List(n, p) for n, p in enumerate(paths, 1)]


# ---- what is found ----------------------------------------------------------------------------------------------------
class Search:
    def __init__(self, rules):
        self.rules, self.found = rules, {}  # a dict keeps the order, and each finding once

    def note(self, what):
        self.found[what] = True

    def hits(self, text):
        """(line of the text, which term) for each place where a private term stands."""
        for ls in self.rules:
            for n, term in ls.terms:
                for m in term.finditer(text):
                    yield text.count('\n', 0, m.start()), '%s, line %d' % (ls.name, n)

    def name(self, path, where=None):
        """The path as it may be shown.  With `where` it is a new name, so a term in it is a finding."""
        bad = {term for _, term in self.hits(path)}
        for term in sorted(bad) if where is not None else ():
            self.note('the name of a file%s: %s' % (where, term))
        return '(a file with such a name)' if bad else path

    def text(self, text, path, where='', first=1):
        for line, term in self.hits(text):
            self.note('%s:%d%s: %s' % (path, first + line, where, term))

    def object(self, data, where):
        """A commit or an annotated tag as git keeps it: who, when, and the message."""
        text = text_of(data)
        for _, term in self.hits(text):
            self.note('%s, its message or who made it: %s' % (where, term))
        for who, zone in re.findall(r'(?m)^(?:author|committer|tagger) (.*) \d+ ([+-]\d+)$', text.partition('\n\n')[0]):
            for ls in self.rules:
                if ls.zones and zone not in ls.zones:
                    self.note('%s: a time zone that %s does not allow' % (where, ls.name))
                if ls.authors and not any(a.fullmatch(who) for a in ls.authors):
                    self.note('%s: an author or committer that %s does not allow' % (where, ls.name))

    def files(self, paths):
        for path in paths:
            if path == '-':
                self.text(text_of(sys.stdin.buffer.read()), 'the text')
                continue
            inside = [path]
            if os.path.isdir(path):
                names = git('-C', path, 'ls-files', '-z', '--cached', '--others', '--exclude-standard')
                inside = [os.path.join(path, os.fsdecode(n)) for n in names.split(b'\0') if n]
                # not a submodule, and not what is deleted and not committed yet
                inside = [n for n in inside if os.path.islink(n) or os.path.isfile(n)]
            for name in inside:
                self.text(text_of(content(name)), self.name(os.path.normpath(name), ''))

    def commits(self, revisions):
        """The commits that `git rev-list` gives for the revisions, each by itself, so that what came and went counts too."""
        given = ('\n'.join(revisions) + '\n').encode()
        names = revisions and git('rev-list', '--stdin', given=given)
        if not names:
            return
        data, at = git('cat-file', '--batch', given=names), 0
        while at < len(data):
            end = data.index(b'\n', at)
            commit, _, size = data[at:end].split()
            self.object(data[end + 1:end + 1 + int(size)], 'commit ' + commit.decode()[:12])
            at = end + 2 + int(size)
        with tempfile.TemporaryFile() as wanted:  # a file, because a pipe that nobody empties would stop both
            wanted.write(given)
            wanted.seek(0)
            with subprocess.Popen(LOG, stdin=wanted, stdout=subprocess.PIPE) as log:
                self.patches(line.removesuffix(b'\n') for line in log.stdout)
        if log.returncode:
            raise Unchecked('git log failed')

    def patches(self, lines):
        """Look at the lines and the file names that a commit has and none of its parents."""
        head, added, times = None, {}, collections.Counter()
        for line in lines:
            if line.startswith(b'commit_'):
                if line != head:  # else the same merge against its next parent
                    self.commit(head, added, times)
                    head, added, times = line, {}, collections.Counter()
            elif line.startswith(b'diff --git '):
                m = re.fullmatch(r'diff --git ("?)a/(.*) \1b/\2', text_of(line))
                path = m[2].strip('"') if m else text_of(line)
            elif line.startswith(b'new file mode '):
                times[path] += 1
            elif line.startswith(b'@@ '):
                old, at, new = re.match(rb'@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@', line).groups(b'1')
                old, at, new = int(old), int(at), int(new)
                while old or new:
                    line = next(lines)
                    if line.startswith(b'+'):
                        added[path, at] = line[1:]
                        times[path, at] += 1
                    old -= line.startswith((b'-', b' '))
                    new -= line.startswith((b'+', b' '))
                    at += line.startswith((b'+', b' '))
        self.commit(head, added, times)

    def commit(self, head, added, times):
        """`added` has the text of each line, and `times` says for how many parents a line or a file is new."""
        if head is None:
            return
        _, commit, parents = text_of(head).split('_')
        where, needed, block = ' in commit ' + commit[:12], max(1, len(parents.split())), []
        for path in [p for p, n in times.items() if isinstance(p, str) and n == needed]:
            self.name(path, where)
        places = [p for p in added if times[p] == needed]
        for n, (path, at) in enumerate(places):  # lines that follow each other are one text, as a term can go over two
            block.append(added[path, at])
            if places[n + 1:n + 2] != [(path, at + 1)]:
                self.text(text_of(b'\n'.join(block)), self.name(path), where, at + 1 - len(block))
                block = []

    def reference(self, name, thing):
        """A branch or tag by its name; the commit that it leads to."""
        for _, term in self.hits(name):
            self.note('the name of a branch or tag: %s' % term)
        while (kind := git('cat-file', '-t', thing).strip()) == b'tag':
            tag = git('cat-file', 'tag', thing)
            self.object(tag, 'a tag')
            thing = tag.split(None, 2)[1].decode()
        if kind != b'commit':
            raise Unchecked('a branch or tag leads to no commit, but to a %s' % text_of(kind))
        return thing

    def history(self):
        """Every branch and tag of this clone, and where it stands now."""
        rows = [row.split(' ', 1) for row in text_of(git('for-each-ref', '--format=%(objectname) %(refname)')).splitlines()]
        here = subprocess.run(['git', 'rev-parse', '-q', '--verify', 'HEAD'], capture_output=True, text=True).stdout.split()
        self.commits([self.reference(name, thing) for thing, name in rows] + here)

    def push(self, url, rows):
        """What git tells its pre-push hook: `<local ref> <local object> <remote ref> <remote object>` in each row.

        Only the destination says what it has already.  The branches that this clone remembers may be those of another
        repository, if the address of the remote was changed."""
        sent = [row.split() for row in rows]
        wanted = [self.reference(name, ours) for _, ours, name, _ in sent if ours.strip('0')]  # all zeros: it deletes a branch
        if wanted:
            there = b'\n'.join({row.split()[0] for row in git('ls-remote', '--', url).splitlines()})
            here = re.findall(rb'(?m)^(\w+) (?:commit|tag) ', git('cat-file', '--batch-check', given=there + b'\n'))
            self.commits(wanted + ['^' + commit.decode() for commit in here])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--list', action='append', metavar='FILE', help='a list of private terms; may be given several times')
    ap.add_argument('--history', action='store_true')
    ap.add_argument('--push', nargs=2, metavar=('REMOTE', 'URL'))
    ap.add_argument('paths', nargs='*', metavar='PATH')
    a = ap.parse_args(argv)
    if sum(map(bool, (a.history, a.push, a.paths))) != 1:
        ap.error('give paths, --history or --push')
    try:
        search = Search([ls for ls in lists(a.list) if not (a.push and ls.keeps(a.push[1]))])
        if a.paths:
            search.files(a.paths)
        elif a.history:
            search.history()
        else:
            search.push(a.push[1], sys.stdin.read().splitlines())
    except Unchecked as e:
        print('leaks: not checked: %s' % e, file=sys.stderr)
        return 2
    for what in search.found:
        print(what)
    if search.found:
        print('leaks: %d found.  The number is the line in the private list.' % len(search.found), file=sys.stderr)
    return 1 if search.found else 0


if __name__ == '__main__':
    sys.exit(main())
