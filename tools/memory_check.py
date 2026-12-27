#!/usr/bin/env python3
"""Look at a shared memory once in a while: did somebody rewrite it, lose an entry or change what one says?

    memory_check.py ADDRESS NOTE                 what is wrong or new since the last look.  Nothing if there is nothing to say
    memory_check.py ADDRESS NOTE --seen COMMIT   all of that is reported, so the next look starts at this commit

ADDRESS is the git repository that `agent-memory sync` saves to, and --branch the branch, if it is not agent-memory.  NOTE is a
file that holds the commit of the last look.  Keep it where whoever changes the memory doesn't change it by accident.  It moves
on by itself only if nothing was found, so what nobody has reported is said again.

    history    commits that were there are gone from the branch
    gone       an entry is no longer there, and there is no mark that it was purged
    changed    an entry says something else.  A new decision is a new entry, so this never happens in a sound memory
    crossed    a new entry came from another memory (label `from`), or another memory was told of an entry (label `told`)
    tell       an entry was replaced or withdrawn that another memory was told of
    alone      a new entry was confirmed already when it came to the branch, so nobody but its writer has compared the words
    waits      an entry would replace another one, and nobody has confirmed it yet
    both       two entries hold for one key
    unread     a file can't be read

It asks no model, changes nothing in the memory, and shows titles of a private memory: keep what it prints private too.
Ends with 0 if there is nothing to say, with 1 if there is, and with 2 if it could not look.  Python 3.11 or later, and git.
See docs/shared-memory.md.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

OWN = 'x-agent-memory-'
# What an entry says.  The other fields say what became of it, or where it is for, and may change.
SAYS = {'type': 'type', 'title': 'title', 'description': 'description', 'sources': 'sources', OWN + 'key': 'key', OWN + 'words': 'words',
        OWN + 'decided-by': 'decided-by', OWN + 'true-from': 'true-from', OWN + 'true-until': 'true-until', OWN + 'rule': 'rule'}
ENDED = ('superseded', 'withdrawn', 'archived')
COMMIT = re.compile('[0-9a-f]{40}([0-9a-f]{24})?')


class Failed(Exception):
    """Why it could not look, for whoever runs it."""


def plain(text):
    """On one line, and without what could steer a terminal"""
    return re.sub(r'[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]', lambda found: repr(found[0])[1:-1], str(text))


class Branch:
    """A copy of one branch in a folder of its own, so that nothing here depends on what is in anybody's working folder."""

    def __init__(self, folder, address, name):
        self.folder, self.address = folder, address if ':' in address else os.path.abspath(address)
        self.git('init', '-q', '--bare')
        there = 'refs/heads/' + name
        self.tip = ''
        if self.git('ls-remote', '--exit-code', '--', self.address, there, ok=(0, 2)):
            self.git('fetch', '-q', '--no-tags', '--', self.address, there)
            self.tip = self.git('rev-parse', 'FETCH_HEAD').decode().strip()

    def git(self, *args, ok=(0,), given=b''):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') or k.startswith(('GIT_CONFIG', 'GIT_SSH', 'GIT_ASKPASS'))}
        try:
            done = subprocess.run(['git', *args], cwd=self.folder, input=given, capture_output=True, timeout=300, env={**env, 'GIT_TERMINAL_PROMPT': '0', 'GIT_LITERAL_PATHSPECS': '1', 'LC_ALL': 'C'})
        except (OSError, subprocess.TimeoutExpired) as e:
            raise Failed('git %s: %s' % (args[0], e)) from None
        if done.returncode not in ok:
            said, login = done.stderr.decode(errors='replace'), re.match(r'[\w+.-]+://([^/]*@)', self.address)
            if login:  # it may hold a password, and git doesn't always leave it out
                said = said.replace(login[1], '')
            raise Failed('git %s: %s' % (args[0], ' '.join(said.split()) or 'it gave no reason'))
        return done.stdout

    def has(self, commit):
        """Is this commit here, or can it still be had?  A server may keep for a while what no branch holds."""
        def is_here():
            return self.git('cat-file', '--batch-check', given=commit.encode()).split()[1:2] == [b'commit']
        if not is_here():
            try:
                self.git('fetch', '-q', '--no-tags', '--', self.address, commit)
            except Failed:
                return False
        return is_here()

    def is_before(self, old, new):
        """Is all that the old commit has in the history of the new one?"""
        return self.git('rev-list', '--count', '--max-count=1', old, '--not', new).strip() == b'0'

    def first(self, path, old, new):
        """The text of a file as it came to the branch after the old commit"""
        came = self.git('log', '--format=%H', '--diff-filter=A', '--no-renames', '--reverse', '%s..%s' % (old, new), '--', path).split()
        return self.git('cat-file', 'blob', '%s:%s' % (came[0].decode(), path)) if came else b''

    def files(self, commit):
        """The text of each file, by its path"""
        found = [line.split(b'\t', 1) for line in self.git('ls-tree', '-r', '-z', commit).split(b'\0') if line]
        names = [(about.split()[2], path.decode(errors='replace')) for about, path in found if about.split()[1] == b'blob']
        out, texts = self.git('cat-file', '--batch', given=b''.join(name + b'\n' for name, _ in names)), {}
        for name, path in names:
            head, _, out = out.partition(b'\n')
            size = int(head.split()[2])
            if head.split()[0] != name or len(out) <= size:
                raise Failed('git cat-file: it gave another file than the one that was asked for')
            texts[path], out = out[:size], out[size + 1:]
        return texts


def value(raw):
    try:
        return json.loads(raw)
    except ValueError:
        return raw.strip('\'"')


def read(text):
    """The fields of an entry as they are written, and what stands below them.  None if it is no entry."""
    try:
        found = re.fullmatch(r'---\r?\n(.*?\n)---[ \t]*(?:\r?\n(.*))?', text.decode(), re.DOTALL)
    except UnicodeDecodeError:
        return None
    if not found:
        return None
    fields, name = {}, ''
    for line in found[1].splitlines():
        if start := re.match(r'([\w-]+):(?: +(.*))?$', line):
            name, fields[start[1]] = start[1], (start[2] or '').strip()
        elif name:
            fields[name] += '\n' + line.rstrip()
    return {**fields, '': (found[2] or '').strip().replace('\r\n', '\n')} if fields else None


class Entry:
    def __init__(self, path, fields):
        self.path, self.fields = path, fields
        self.id = path.rpartition('/')[2].removesuffix('.md')
        self.key, self.status = (str(self.own(name) or '') for name in ('key', 'status'))
        labels, replaces = self.own('labels'), self.own('replaces')
        self.labels = {str(k).casefold(): v for k, v in labels.items()} if isinstance(labels, dict) else {}
        self.replaces = replaces if isinstance(replaces, list) else []
        self.ended = self.status in ENDED or 'superseded_by' in fields or (not self.status and value(fields.get('status', '')) == 'deprecated')

    def own(self, name):
        return value(self.fields[OWN + name]) if OWN + name in self.fields else None

    def says(self):
        return {name: value(self.fields.get(field, '')) for field, name in SAYS.items()} | {'text': self.fields['']}

    def times(self):
        """From when until when it is true, as far as it says so"""
        found = []
        for name, otherwise in (('true-from', datetime.datetime.min), ('true-until', datetime.datetime.max)):
            try:
                at = datetime.datetime.fromisoformat(str(self.own(name) or ''))
            except ValueError:
                at = otherwise
            found.append(at.replace(tzinfo=at.tzinfo or datetime.UTC))
        return found


class Memory:
    """The files of a memory as they were at one commit, the entries in them, and the paths of those that can't be read"""

    def __init__(self, files):
        self.files, self.entries, self.unread = sorted(path for path in files if '/' in path), {}, []
        for path in self.files:
            if path.endswith('.md'):
                if fields := read(files[path]):
                    self.entries[path] = Entry(path, fields)
                else:
                    self.unread.append(path)


def lost_or_changed(old, new):
    """What no memory does by itself."""
    for path in old.files:
        mark = 'removed/' + hashlib.sha256(path.rpartition('/')[2].rpartition('.')[0].encode()).hexdigest()[:32]
        if path not in new.files and mark not in new.files:
            yield 'gone: %s%s' % (path, ', the mark that an entry was purged' * path.startswith('removed/'))
    for path in sorted(old.entries.keys() & new.entries.keys()):
        one, other = old.entries[path].says(), new.entries[path].says()
        if names := [name for name in one if one[name] != other[name]]:
            yield 'changed: %s, its %s' % (path, ', '.join(names))


def crossed(old, new):
    before, now = old.entries, new.entries
    for path, entry in now.items():
        labels = before[path].labels if path in before else {}
        for name in ('from', 'told'):
            if entry.labels.get(name) and entry.labels.get(name) != labels.get(name):
                yield 'crossed: %s, %s %s: %s' % (path, name, entry.labels[name], value(entry.fields.get('title', '')))
    for path, entry in now.items():
        if entry.ended and entry.labels.get('told') and not (path in before and before[path].ended):
            yield 'tell: %s, of %s, which is %s now' % (entry.labels['told'], path, entry.status or 'no longer in force')


def alone(branch, old, new, last):
    for path, entry in new.entries.items():
        by_check = str(entry.own('settled-by') or '').startswith('process:')  # a person may confirm at once
        if path not in old.entries and by_check and entry.own('words'):
            came = read(branch.first(path, last, branch.tip))
            if came and Entry(path, came).status == 'confirmed':
                yield 'alone: %s' % path


def contradictions(new):
    held = {}
    now = [entry for entry in new.entries.values() if not entry.ended]
    for entry in now:
        yield from ('waits: %s would replace %s' % (entry.path, old.path) for old in now if old.id in entry.replaces)
        if entry.key:
            held.setdefault(entry.key, []).append(entry)
    for key, those in sorted(held.items()):
        for i, one in enumerate(those):
            for other in those[i + 1:]:
                waits = one.id in other.replaces or other.id in one.replaces
                if not waits and max(one.times()[0], other.times()[0]) < min(one.times()[1], other.times()[1]):
                    yield 'both: %s and %s hold for the key %s' % (one.path, other.path, key)


def look(branch, last):
    """All that there is to say, always in the same order"""
    if not branch.tip:
        return ['history: the branch is gone']
    new, said = Memory(branch.files(branch.tip)), []
    if last and not branch.has(last):
        said.append('history: %s is not there any more, so nobody can say what else is gone or changed' % last[:12])
    elif last:
        if not branch.is_before(last, branch.tip):
            said.append('history: %s is no longer on the branch' % last[:12])
        old = Memory(branch.files(last))
        said += [*lost_or_changed(old, new), *crossed(old, new), *alone(branch, old, new, last)]  # at the first look there is nothing to compare with
    return [*said, *contradictions(new), *('unread: %s' % path for path in new.unread)]


def noted(path):
    try:
        with open(path, encoding='ascii') as f:
            text = f.read().strip()
    except FileNotFoundError:
        return ''
    except (OSError, ValueError) as e:
        raise Failed('%s: %s' % (path, e)) from None
    if not COMMIT.fullmatch(text):  # also if it is empty: then somebody has to say where to start
        raise Failed('%s holds no commit' % path)
    return text


def note(path, commit):
    try:
        with open(path, 'w', encoding='ascii') as f:
            f.write(commit + '\n')
    except OSError as e:
        raise Failed('%s: %s' % (path, e)) from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('address')
    parser.add_argument('note')
    parser.add_argument('--branch', default='agent-memory')
    parser.add_argument('--seen', metavar='COMMIT')
    options = parser.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory() as folder:
            branch, last = Branch(folder, options.address, options.branch), noted(options.note)
            if not branch.tip and (not last or options.seen):
                raise Failed('there is no branch %s' % options.branch)
            if options.seen:
                if not COMMIT.fullmatch(options.seen) or not branch.has(options.seen) or not branch.is_before(options.seen, branch.tip):
                    raise Failed('%s is no commit of the branch' % options.seen)
                note(options.note, options.seen)
                return 0
            said = look(branch, last)
            if not said and last != branch.tip:
                note(options.note, branch.tip)
    except Failed as e:
        print('memory_check: could not look. %s' % plain(e), file=sys.stderr)
        return 2
    for line in said:
        print(plain(line))
    if said and branch.tip:
        print('Once all of this is reported: --seen %s' % branch.tip)
    return 1 if said else 0


if __name__ == '__main__':
    sys.exit(main())
