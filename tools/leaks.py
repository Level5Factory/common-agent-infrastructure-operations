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
import codecs
import os
import re
import subprocess
import sys
import unicodedata

WORDS = ('re', 'zone', 'author', 'private')  # a line that starts with one of these and a colon is not a plain term
GIT = ['git', '--no-replace-objects']
KEYS = r'''
re:-----BEGIN [A-Z ]*PRIVATE KEY
re:\b(gh[oprsu]_[a-z0-9]{36}|github_pat_\w{50}|glpat-[\w-]{20})
re:\bsk-[\w-]{20}
re:\b(AKIA|ASIA)[0-9A-Z]{16}\b
re:\bAIza[\w-]{35}
re:\bxox[abeoprs]-[\w-]{10}
re:\beyJ[\w-]{10,}\.eyJ[\w-]{10}
re:://[^/\s:@]+:[^/\s:@]{6,}@
'''  # what keys, tokens and addresses with a password look like, for a text that others can read at once


def latin_1(error):
    """What is no UTF-8 in a text counts as Latin-1, byte by byte, so that the rest is still read as UTF-8."""
    return error.object[error.start:error.end].decode('latin-1'), error.end


codecs.register_error('or-latin-1', latin_1)


class Unchecked(Exception):
    """Something could not be checked, so nothing may pass."""


def run(*args, given=None):
    """Git with these arguments.  Where it is sent to another folder (-C), the repository there counts, and not the one that git
    names in the environment of a hook."""
    env = {k: v for k, v in os.environ.items() if args[0] != '-C' or k not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_PREFIX')}
    return subprocess.run([*GIT, *args], capture_output=True, input=given, env={**env, 'LC_ALL': 'C'})


def git(*args, given=None):
    r = run(*args, given=given)
    if r.returncode:
        raise Unchecked('git %s: %s' % (args[0], text_of(r.stderr).strip()))
    return r.stdout


def text_of(data):
    """The text in one form, whatever wrote it: no mark at the start, plain line ends, no colours of a terminal, and each letter
    as one sign."""
    text = data.decode('utf-16', 'replace') if data[:2] in (b'\xff\xfe', b'\xfe\xff') else data.decode('utf-8', 'or-latin-1')
    text = re.sub(r'\x1b\[[\d;:]*[mK]', '', text.removeprefix('\ufeff'))
    return unicodedata.normalize('NFC', re.sub('\r\n?', '\n', text))


def inside_of(folder):
    """The way from the root of the repository to this folder, with a `/` at its end; nothing where there is no repository."""
    r = run('-C', folder, 'rev-parse', '--show-prefix')
    if r.returncode and b'not a git repository' not in r.stderr:
        raise Unchecked('git rev-parse: %s' % text_of(r.stderr).strip())
    return os.fsdecode(r.stdout).removesuffix('\n')


def content(path):
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError as e:
        raise Unchecked('a file cannot be read: %s' % e.strerror) from e


# ---- the lists --------------------------------------------------------------------------------------------------------
class List:
    """One organization's private terms, and what else it asks of a commit."""

    def __init__(self, number, path, data=None):
        self.name, self.terms, self.zones, self.authors, self.homes = 'list %d' % number, [], [], [], []
        try:
            lines = re.split('\r\n|\r|\n', (content(path) if data is None else data).decode('utf-8-sig'))
        except ValueError as e:
            raise Unchecked('%s is not in UTF-8' % self.name) from e
        for n, line in enumerate(lines, 1):
            line = unicodedata.normalize('NFC', line.strip())
            if not line or line.startswith('#'):
                continue
            word, colon, rest = line.partition(':')
            if not colon or word.lower() not in WORDS:
                word, rest = 'term', line
            try:
                self.add(n, word.lower(), rest.strip())
            except re.error as e:
                raise Unchecked('%s, line %d is not a regular expression' % (self.name, n)) from e
        if not (self.terms or self.zones or self.authors):
            raise Unchecked('%s asks for nothing' % self.name)

    def add(self, n, word, rest):
        if not rest:
            raise Unchecked('%s, line %d is empty after `%s:`' % (self.name, n, word))
        if re.search(r'\s#', rest):  # it would become a part of the term, which then is never found
            raise Unchecked('%s, line %d has a comment at its end: give that a line of its own, and write [#] in a pattern' % (self.name, n))
        if word == 'zone':
            self.zones.append(rest)
        elif word == 'author':
            self.authors.append(re.compile(rest, re.I))
        elif word == 'private':
            self.homes.append(address(rest))
            if len(self.homes[-1]) < 2:
                raise Unchecked('%s, line %d needs an owner and a name, such as acme/tools' % (self.name, n))
        else:
            if word == 'term':  # not inside a longer word, and `Blue Heron` is also blue-heron and BlueHeron
                before, after = ('(?<![^\\W_])' * rest[0].isalnum(), '(?![^\\W_])' * rest[-1].isalnum())
                rest = before + r'[\W_]*'.join(map(re.escape, rest.split())) + after
            self.terms.append((n, re.compile(rest, re.I | re.M)))

    def keeps(self, url):
        """Whether the terms may go to this repository, because it is one of the private ones that the list names: as the
        whole address, or without a host, which would have a dot."""
        parts = address(url)
        return any(home == parts or home == parts[1:] and '.' not in home[0] for home in self.homes)


def address(url):
    """The parts of a repository's address: https://me@git.example/acme/tools.git and git@git.example:acme/tools are the same."""
    return [p for p in re.split(r'[/:]+', re.sub(r'^(\w+://)?([^/@]*@)?|(\.git)?/*$', '', url.strip().lower())) if p]


def lists(given, needed=True):
    paths = given or [p for p in os.environ.get('LEAKS_LISTS', '').split(os.pathsep) if p]
    if not paths:
        r = subprocess.run(['git', 'config', '--type=path', '--get-all', 'leaks.list'], capture_output=True, text=True)
        if r.returncode not in (0, 1):  # 1 says that nothing is set
            raise Unchecked('git config: %s' % r.stderr.strip())
        paths = r.stdout.splitlines()
    if not paths and needed:
        raise Unchecked('there is no list of private terms: give --list, LEAKS_LISTS or `git config leaks.list`')
    return [List(n, p) for n, p in enumerate(paths, 1)]


def unfit(text, known):
    """Where a text that is about to be published holds a term of these lists, or what looks like a key.  Other tools call this."""
    general = List(0, None, KEYS.encode())
    general.name = 'keys and tokens'
    search = Search([general, *known])
    # signs that nobody sees could stand in the middle of a term
    search.text(''.join(c for c in text if unicodedata.category(c) != 'Cf'), 'the text')
    return list(search.found)


# ---- what is found ----------------------------------------------------------------------------------------------------
class Search:
    def __init__(self, known, url=None):
        self.all = known  # none of their terms is shown, also where a list does not hold
        self.rules = [ls for ls in known if not (url and ls.keeps(url))]
        self.found, self.objects, self.seen = {}, None, {}  # a dict keeps the order, and each finding once
        self.behind = False  # whether the destination has branches whose commits are missing here

    def note(self, what):
        self.found[what] = True

    def hits(self, text, rules=None):
        """(line, which term, the whole line or lines) for each place where a private term stands; once for each line."""
        text = unicodedata.normalize('NFC', text)  # whoever calls, an o with two dots is one sign, as in the lists
        for ls in self.rules if rules is None else rules:
            for n, term in ls.terms:
                line, at, done = 1, 0, -1
                for m in term.finditer(text):
                    if m.end() <= done:  # the same line again
                        continue
                    first, last = text.rfind('\n', 0, m.start()) + 1, text.find('\n', m.end())
                    last = last if last >= 0 else len(text)
                    line, at, done = line + text.count('\n', at, first), first, -1 if '\n' in m[0] else last
                    yield line, '%s, line %d' % (ls.name, n), text[first:last]

    def read(self, name):
        """The kind and the content of a git object."""
        if self.objects is None:
            self.objects = subprocess.Popen([*GIT, 'cat-file', '--batch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.objects.stdin.write(name.encode() + b'\n')
        self.objects.stdin.flush()
        head = self.objects.stdout.readline().decode().split()
        if len(head) != 3:
            raise Unchecked('an object is missing: %s' % name)
        return head[1], self.objects.stdout.read(int(head[2]) + 1)[:-1]

    def close(self):
        if self.objects:
            self.objects.communicate()

    def name(self, path, where=None):
        """The path as it may be shown.  With `where` it is a new name, so a term in it is a finding."""
        for term in sorted({term for _, term, _ in self.hits(path)}) if where is not None else ():
            self.note('the name of a file%s: %s' % (where, term))
        return self.shown(path, '(a file with such a name)')

    def shown(self, text, instead):
        return instead if any(self.hits(text, self.all)) else text

    def text(self, text, path):
        for line, term, _ in self.hits(text):
            self.note('%s:%d: %s' % (path, line, term))

    def object(self, data, where):
        """A commit or an annotated tag as git keeps it: who, when, and the message."""
        text = text_of(data)
        for _, term, _ in self.hits(text):
            self.note('%s, its message or who made it: %s' % (where, term))
        # the merge of a signed tag keeps that tag too, with a space before each line; its message starts after a line of one space
        head = re.sub(r'(?m)^ $(\n .*)*', '', text.partition('\n\n')[0])
        for who, zone in re.findall(r'(?m)^(?:author|committer| ?tagger) (.*?)(?: -?\d+ ([+-]\d+))?$', head):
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
            if not os.path.isdir(path):
                self.file(content(path), path, inside_of(os.path.dirname(path) or '.') + os.path.basename(path))
                continue
            above = inside_of(path)
            for name in git('-C', path, 'ls-files', '-z', '--cached', '--others', '--exclude-standard').split(b'\0'):
                inside = os.path.join(path, os.fsdecode(name))
                if os.path.islink(inside):  # git keeps where it leads, and not what is there
                    data = os.fsencode(os.readlink(inside))
                elif os.path.isfile(inside):
                    data = content(inside)
                else:  # a submodule, or deleted and not committed yet
                    continue
                self.file(data, inside, above + os.fsdecode(name))

    def file(self, data, path, name):
        """The name is what may leave; the path may lead there through folders of this computer."""
        name = text_of(os.fsencode(name))
        shown = self.name(name, '')
        self.text(text_of(data), self.shown(text_of(os.fsencode(os.path.normpath(path))), name) if shown == name else shown)

    def commits(self, revisions):
        """The commits that `git rev-list` gives for the revisions, each by itself, so that what came and went counts too."""
        names = revisions and git('rev-list', '--stdin', given=('\n'.join(revisions) + '\n').encode())
        if not names:
            return
        for commit in names.decode().split():
            self.object(self.read(commit)[1], 'commit ' + commit[:12])
        # for each commit the files that differ from all of its parents (-c): `:modes objects letters`, and the path
        rows = iter(git('diff-tree', '--stdin', '-r', '-c', '--root', '--raw', '-z', '--no-renames', given=names).split(b'\0'))
        for row in rows:
            if not row.startswith(b':'):
                where = ' in commit ' + text_of(row)[:12]
                continue
            path, parents = text_of(next(rows)), len(row) - len(row.lstrip(b':'))
            fields = text_of(row[parents:]).split()
            modes, things, letters = fields[:parents + 1], fields[parents + 1:-1], fields[-1]
            if set(letters) == {'A'}:
                self.name(path, where)
            if modes[-1] not in ('000000', '160000'):  # deleted, or a submodule
                self.change(things[-1], [t for t, m in zip(things, modes[:-1]) if m not in ('000000', '160000')], path, where)

    def change(self, new, old, path, where):
        """A term counts if its line is in none of the versions before."""
        if new not in self.seen:
            self.seen[new] = list(self.hits(text_of(self.read(new)[1])))
        before = ['\n%s\n' % text_of(self.read(t)[1]) for t in old] if self.seen[new] else []
        for line, term, whole in self.seen[new]:
            if not any('\n%s\n' % whole in text for text in before):
                self.note('%s:%d%s: %s' % (self.name(path), line, where, term))

    def reference(self, name, thing):
        """A branch or tag by its name; the commit that it leads to."""
        for _, term, _ in self.hits(name):
            self.note('the name of a branch or tag: %s' % term)
        kind, data = self.read(thing)
        while kind == 'tag':
            self.object(data, 'a tag')
            kind, data = self.read(data.split(None, 2)[1].decode())
        if kind != 'commit':
            raise Unchecked('a branch or tag leads to no commit, but to a %s' % kind)
        return thing

    def history(self):
        """Every branch and tag of this clone, and where it stands now."""
        if git('rev-parse', '--is-shallow-repository').strip() != b'false':
            raise Unchecked('older commits are missing in this clone: get them with `git fetch --unshallow`')
        rows = [row.split(' ', 1) for row in text_of(git('for-each-ref', '--format=%(objectname) %(refname)')).split('\n') if row]
        here = run('rev-parse', '-q', '--verify', 'HEAD')  # it ends with 1 where there is no commit yet
        if here.returncode not in (0, 1):
            raise Unchecked('git rev-parse: %s' % text_of(here.stderr).strip())
        self.commits([self.reference(name, thing) for thing, name in rows] + here.stdout.decode().split())

    def push(self, url, rows):
        """What git tells its pre-push hook: `<local ref> <local object> <remote ref> <remote object>` in each row.

        Only the destination says what it has already.  The branches that this clone remembers may be those of another
        repository, if the address of the remote was changed."""
        if not self.rules:  # each list has this repository among its private ones
            return
        sent = [row.rsplit(' ', 3) for row in rows if row]  # the first may be `HEAD^{/some words}`, as it was typed
        wanted = [self.reference(name, ours) for _, ours, name, _ in sent if ours.strip('0')]  # all zeros: it deletes a branch
        if wanted:
            there = [row.split(None, 1) for row in git('ls-remote', '--', url).splitlines()]
            asked = b'\n'.join({thing for thing, _ in there}) + b'\n'
            here = set(re.findall(rb'(?m)^(\w+) (?:commit|tag) ', git('cat-file', '--batch-check', given=asked)))
            self.behind = any(thing not in here for thing, name in there if name.startswith(b'refs/heads/'))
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
    search = Search([])
    try:
        search = Search(lists(a.list), a.push and a.push[1])
        if a.paths:
            search.files(a.paths)
        elif a.history:
            search.history()
        else:
            search.push(a.push[1], text_of(sys.stdin.buffer.read()).split('\n'))
    except (Unchecked, OSError, ValueError) as e:
        print('leaks: not checked: %s' % search.shown(str(e), 'the reason holds a private term'), file=sys.stderr)
        return 2
    finally:
        search.close()
    for what in search.found:
        print(what)
    if search.found and search.behind:
        print('leaks: the destination has newer commits than this clone knows.  After `git fetch` only yours count.', file=sys.stderr)
    if search.found:
        print('leaks: %d found.  The number is the line in the private list.' % len(search.found), file=sys.stderr)
    return 1 if search.found else 0


if __name__ == '__main__':
    sys.exit(main())
