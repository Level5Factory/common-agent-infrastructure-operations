#!/usr/bin/env python3
"""Keep files that several repositories share equal to their source.  Run it at the top of the repository with the copies.

    copies.py check [--latest]      does each copy hold what the source has at the commit in copies.toml?
    copies.py update [NAME ...]     bring the copies to the newest commit of their source, and write that commit down

`--latest` also names the copies of which the source has a newer version.  `update` changes nothing at all if a copy was
edited here, unless you give `--overwrite`; `--to` takes a branch, tag or commit.  It commits nothing.
Ends with 0 when all is well, with 1 when copies differ, and with 2 when it could not check.
Python 3.11 or later and git.  See docs/copies.md.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
import tomllib

SETTINGS = 'copies.toml'
KEYS = {'from': str, 'commit': str, 'files': list, 'blocks': list}


class Unchecked(Exception):
    """The settings are wrong or the source cannot be read, so nothing may be called equal."""


def git(*args):
    # started by a hook, git has set these to the repository that it works on, and they would hold for the source too
    env = {k: v for k, v in os.environ.items() if k not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY', 'GIT_PREFIX')}
    r = subprocess.run(['git', *args], capture_output=True, env={**env, 'GIT_TERMINAL_PROMPT': '0'})
    if r.returncode:
        raise Unchecked('git %s: %s' % (args[2 if args[0] == '-C' else 0], r.stderr.decode(errors='replace').strip()))
    return r.stdout


def place(path):
    """Where a copy stands: inside this repository, and not behind a link, which could lead out of it."""
    root = os.path.realpath('.')
    full = os.path.normpath(os.path.join(root, path))
    if not full.startswith(root + os.sep) or '.git' in full[len(root):].lower().split(os.sep) or os.path.realpath(full) != full:
        raise Unchecked('%s is outside of this repository, or behind a link' % path)
    if os.path.isdir(full):
        raise Unchecked('%s is a folder: name each file' % path)
    return full


class Absent(Unchecked):
    """The source has no such file."""


class Copy:
    """A file here that is the same as one in the source, or a block between two marks in a file here."""

    def __init__(self, source, entry, block):
        there, arrow, here = (part.strip() for part in entry.partition('->'))
        self.source, self.there, self.here, self.block = source, there, here or there, block
        if there.endswith('/') or here.endswith('/'):
            raise Unchecked('[%s] has an entry for a folder: name each file instead of %s' % (source, entry))
        if not there or arrow and not here:
            raise Unchecked('[%s] has an entry that is not `path` or `path there -> path here`: %s' % (source, entry))
        self.full = place(self.here)
        self.name = '%s (%s)' % (self.here, there) if block else self.here

    def marks(self):
        return ['%s %s: %s' % (words, self.source, self.there) for words in ('copied from', 'end of')]

    def around(self):
        """The text before the block, the block, and the text after it; or None where the two marks are not there once each."""
        with open(self.full, encoding='utf-8', newline='') as f:
            text = f.read()
        found = [list(re.finditer(r'(?m)^.*%s(?!\S).*$\n?' % re.escape(mark), text)) for mark in self.marks()]
        if [len(f) for f in found] != [1, 1] or found[0][0].end() > found[1][0].start():
            return None
        start, end = found[0][0].end(), found[1][0].start()
        return text[:start], text[start:end], text[end:]

    def differs(self, version):
        """What is wrong with the copy, if anything, against a version of the source: the mode, name and content of a file."""
        mode, thing, data = version
        if not os.path.isfile(self.full):
            return 'is missing'
        if self.block:
            parts = self.around()
            if parts is None:
                return 'needs one line with `%s`, and after it one with `%s`' % tuple(self.marks())
            here, there = plain(parts[1]), plain(data.decode())
            return None if here == there else 'differs' if here.strip() else 'is missing'
        if git('hash-object', '--', os.path.relpath(self.full)).decode().strip() != thing:  # as git would keep it, whatever its line ends are here
            return 'differs'
        if os.name != 'nt' and bool(os.stat(self.full).st_mode & 0o100) != (mode == '100755'):
            return 'should %sbe executable' % ('' if mode == '100755' else 'not ')
        return None

    def writable(self):
        """Whether it is clear where the copy goes: a block needs its file and the two marks in it."""
        return not self.block or os.path.isfile(self.full) and self.around() is not None

    def write(self, version):
        mode, _, data = version
        if self.block:
            before, _, after = self.around()
            ends = '\r\n' if '\r\n' in before else '\n'
            data = (before + (plain(data.decode()) + '\n').replace('\n', ends) + after).encode()
        os.makedirs(os.path.dirname(self.full), exist_ok=True)
        with open(self.full, 'wb') as f:
            f.write(data)
        if not self.block:
            now = os.stat(self.full).st_mode
            os.chmod(self.full, now | (now & 0o444) >> 2 if mode == '100755' else now & ~0o111)


def plain(text):
    return text.replace('\r\n', '\n').strip('\n')


class Source:
    def __init__(self, name, table, store):
        wrong = [k for k in table if k not in KEYS or not isinstance(table[k], KEYS[k])] if isinstance(table, dict) else [name]
        if wrong or not re.fullmatch(r'[\w-]+', name) or not table.get('from'):
            raise Unchecked('[%s] needs `from`, and may have `commit`, `files` and `blocks`: %s' % (name, ', '.join(wrong) or 'see docs/copies.md'))
        if not all(isinstance(e, str) for key in ('files', 'blocks') for e in table.get(key, [])):
            raise Unchecked('[%s] has an entry that is no text' % name)
        self.name, self.commit, self.store = name, table.get('commit', ''), store
        self.address = os.path.abspath(table['from']) if os.path.isdir(table['from']) else table['from']
        self.copies = [Copy(name, e, block) for block, key in enumerate(('files', 'blocks')) for e in table.get(key, [])]
        if not self.copies:
            raise Unchecked('[%s] names no file' % name)
        if self.commit and not re.fullmatch('[0-9a-f]{40}', self.commit):
            raise Unchecked('[%s] needs a full commit, or `commit = ""` before the first update' % name)

    def fetch(self, ref):
        """The commit of the source at a branch, tag or commit, whose files can then be read."""
        git('-C', self.store, 'fetch', '-q', '--no-tags', '--depth=1', '--', self.address, ref)
        return git('-C', self.store, 'rev-parse', 'FETCH_HEAD^{commit}').decode().strip()

    def version(self, copy, commit):
        rows = git('-C', self.store, '--literal-pathspecs', 'ls-tree', '-z', commit, '--', copy.there).decode().split('\0')
        about, _, path = rows[0].partition('\t')
        if path != copy.there or not about.startswith(('100644 ', '100755 ')):  # nothing there, or a link, a folder or a submodule
            raise Absent('%s has no file %s at %s' % (self.name, copy.there, commit[:12]))
        mode, _, thing = about.split()
        return mode, thing, git('-C', self.store, 'cat-file', 'blob', thing)

    def as_noted(self, copy):
        """Whether the copy is still what the source had at the commit in the settings, so that nothing was changed here."""
        try:
            return bool(self.commit) and not copy.differs(self.version(copy, self.commit))
        except Absent:  # the source got it later
            return False


def read(path, store):
    try:
        with open(path, encoding='utf-8', newline='') as f:
            text = f.read()
        sources = [Source(name, table, store) for name, table in tomllib.loads(text).items()]
    except (OSError, ValueError) as e:
        raise Unchecked('%s: %s' % (path, e)) from e
    whole = [c.full for s in sources for c in s.copies if not c.block]
    twice = {c.here for s in sources for c in s.copies if whole.count(c.full) > (not c.block)}
    if twice or not sources:
        raise Unchecked('%s names %s' % (path, 'no source' if not sources else 'two sources for ' + ', '.join(sorted(twice))))
    return text, sources


def check(sources, latest):
    wrong = 0
    for s in sources:
        if not s.commit:
            raise Unchecked('[%s] has no commit yet: run `copies.py update %s`' % (s.name, s.name))
        s.fetch(s.commit)
        newest = s.fetch('HEAD') if latest else s.commit
        for c in s.copies:
            version = s.version(c, s.commit)
            problem = c.differs(version)
            if problem:
                print('%s: %s; its source is %s at %s' % (c.name, problem, s.name, s.commit[:12]))
            elif newest != s.commit and s.version(c, newest)[:2] != version[:2]:
                problem = 'older'
                print('%s: %s has a newer version; run `copies.py update %s`' % (c.name, s.name, s.name))
            wrong += bool(problem)
    print('%d of %d copies need something.' % (wrong, sum(len(s.copies) for s in sources)) if wrong else 'Every copy is as in its source.')
    return 1 if wrong else 0


def noted(text, source, commit):
    """The settings with the new commit of one source, and nothing else changed."""
    wanted = tomllib.loads(text)
    wanted[source.name]['commit'] = commit
    new = re.sub(r'(?ms)(^\[%s\][^\n]*\n(?:(?!^\[).)*?^commit *= *)"[^"\n]*"' % re.escape(source.name), r'\g<1>"%s"' % commit, text)
    if tomllib.loads(new) != wanted:
        raise Unchecked('[%s] needs a line `commit = ""` for the update to fill in' % source.name)
    return new


def update(path, text, sources, to, overwrite):
    todo, unclear, edited = [], [], []
    for s in sources:
        if s.commit:
            s.fetch(s.commit)
        new = s.fetch(to)
        text = noted(text, s, new)
        for c in s.copies:
            version = s.version(c, new)
            problem = c.differs(version)
            if not problem:
                continue
            todo.append((c, version))
            if not c.writable():
                unclear.append('%s: %s' % (c.name, problem))
            elif not (overwrite or problem == 'is missing' or s.as_noted(c)):
                edited.append('%s: was changed here, or never came from %s' % (c.name, s.name))
    if unclear or edited:
        print('\n'.join(unclear + edited))
        print('Nothing was updated.' + ' Take a change made here to the source first, or lose it with --overwrite.' * bool(edited))
        return 1
    for c, version in todo:
        c.write(version)
        print('%s: updated' % c.name)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    print('%d of %d copies were updated.' % (len(todo), sum(len(s.copies) for s in sources)))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--settings', default=SETTINGS, metavar='FILE')
    commands = ap.add_subparsers(dest='command', required=True)
    commands.add_parser('check').add_argument('--latest', action='store_true')
    up = commands.add_parser('update')
    up.add_argument('names', nargs='*', metavar='NAME')
    up.add_argument('--to', default='HEAD', metavar='REF')
    up.add_argument('--overwrite', action='store_true')
    a = ap.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory() as store:
            git('init', '-q', '--bare', '--object-format=sha1', store)
            text, sources = read(a.settings, store)
            if a.command == 'check':
                return check(sources, a.latest)
            unknown = set(a.names) - {s.name for s in sources}
            if unknown:
                raise Unchecked('%s has no [%s]' % (a.settings, ', '.join(sorted(unknown))))
            return update(a.settings, text, [s for s in sources if not a.names or s.name in a.names], a.to, a.overwrite)
    except (Unchecked, OSError, ValueError) as e:
        print('copies: not checked: %s' % e, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
