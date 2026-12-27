#!/usr/bin/env python3
"""Write the wiki of a repository with OpenWiki, from inside a coding agent, so that it also meets OKF and AI-XF.

The first time:

    wiki.py begin [init|update]    start a run, or go on with one that was interrupted
    wiki.py plan <file>            hand in the pages to write
    wiki.py next                   the next page to write
    wiki.py submit <file>          hand in that page, once it is written, with the claims that it makes
    wiki.py finish                 complete the run

After that:

    wiki.py due [days]             whether an update is worth it, which is once in so many days (7) or after a larger change, and
                                   all that an agent needs for it: the statements whose code changed, and how it changed
    wiki.py update <file>          hand in the edited pages with what was decided about these statements, from `begin` to `finish`
    wiki.py proof [commit]         what is new in the pages since that commit (HEAD), with its code, for a reader who checks it

Run it at the top of the repository.  `wiki.py --level <folder> <command>` is for the wiki of a part that has its own, in
<folder>/openwiki.  The files are YAML, or JSON if PyYAML is missing, and `-` is the standard input.  The agent that calls this
is the model: it reads and writes the pages itself, so no key is needed and nothing is sent anywhere else.
Linux or macOS, Python 3.11 or later, git and Node.js 22.22 or later.  See docs/documentation.md.
"""
import contextlib
import datetime
import difflib
import fcntl
import functools
import glob
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'formats.toml'), 'rb') as versions:
    FORMATS = tomllib.load(versions)
OPENWIKI = '%(npm)s@%(version)s' % FORMATS['openwiki']
AGENT = 'coding-agent'  # as OpenWiki wants it, without a version
AUTHOR = '%s/%s' % (AGENT, OPENWIKI.replace('@', '-'))  # as OKF wants it
AI_XF = '.'.join(FORMATS['ai-xf']['version'].split('.')[:2])
FOLDER = 'openwiki'
MANIFEST = 'manifest.ai-xf.yaml'
WORKFLOW = '.github/workflows/openwiki-update.yml'
CONFIG, IGNORE = '.openwiki.json', '.openwikiignore'
SETTINGS = re.compile(r'---([^\n]*)\n(.*?)^---([^\n]*)$', re.S | re.M)  # what a page starts with, and what else the lines around it hold
SECTION = re.compile('<!-- OPENWIKI:START -->.*?<!-- OPENWIKI:END -->', re.S)  # what OpenWiki writes into the files for agents
USAGE = {'begin': (0, 1), 'plan': (1, 1), 'next': (0, 0), 'submit': (1, 1), 'finish': (0, 0), 'due': (0, 1), 'update': (1, 1), 'proof': (0, 1)}
MANY = 10  # so many statements with other code are a larger change
CITED = re.compile(r'repo://([^#]+)#L(\d+)(?:-L(\d+))?')
LINES = re.compile(r'repo-lines-v1:sha256:([0-9a-f]{64}):.*')  # how OpenWiki remembers the lines that a statement rests on
TODO = """\
What to do, on a new branch from the main branch with nothing else in it. You need no other guide for it.
1. Edit the pages where a statement below no longer holds. Write about a new file only if a reader of the wiki needs to know it.
   A new page starts with the same settings as the others.
2. Write a YAML file outside of the repository. It names each statement below once:
     confirmed: [c3d0967c]             # still true, word for word
     retracted: [c9f3929c]             # no longer in the page
     claims:
       - id: c1f308ae                  # says something else now. With `evidence` too, if it rests on other lines
         statement: An order that is not paid within a day is cancelled.
       - page: openwiki/orders.md      # new, in a page that is there or in one that you wrote
         statement: An order can be paid in parts.
         evidence: [src/orders.py#L40-L58]
3. `wiki.py%(level)s update <file>` does the rest. `deletePages: [...]` in the file deletes pages.
4. Have a fresh agent run `wiki.py%(level)s proof` and do what it says. Mend what it finds, and run `update` once more. Commit it after that.
"""
PROOF = """\
Check this part of a wiki against the code. You get the text that is new in its pages, the statements that are new or whose code
has changed, and the lines that they cite. Report each sentence that is wrong, misleading or not shown by these lines: the page,
the sentence, what is wrong, and the lines that show it. Open a file only where the lines here are not enough. Change nothing.
"""


class Failed(Exception):
    pass


class OpenWiki:
    """A conversation with OpenWiki's own server, which keeps its state in the repository between two of them."""

    def __init__(self, command, ignore):
        self.last = 0
        settings = int(os.environ.get('GIT_CONFIG_COUNT') or 0)
        env = {'OPENWIKI_PRESERVE_LAYOUT': 'false',  # or it refuses to add or delete a page while the code is as it was
               **os.environ, 'OPENWIKI_TELEMETRY_DISABLED': '1', 'DO_NOT_TRACK': '1',  # or it reports each run to its makers
               'npm_config_ignore_scripts': 'true',  # nothing that it is made of runs anything while it is installed
               'npm_config_before': FORMATS['openwiki']['before'],  # and all of it is at the version of that day
               'GIT_CONFIG_COUNT': str(settings + 1), 'GIT_CONFIG_KEY_%d' % settings: 'core.excludesFile', 'GIT_CONFIG_VALUE_%d' % settings: ignore}
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8', env=env)
        except OSError as e:
            raise Failed('%s does not start: %s' % (command[0], e)) from e
        self.ask('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'wiki.py', 'version': '1'}})
        self.tell({'method': 'notifications/initialized'})

    def tell(self, message):
        with contextlib.suppress(BrokenPipeError):  # it has ended, and `ask` says so
            self.process.stdin.write(json.dumps({'jsonrpc': '2.0', **message}) + '\n')
            self.process.stdin.flush()

    def ask(self, method, params):
        self.last += 1
        try:
            self.tell({'id': self.last, 'method': method, 'params': params})
            for line in self.process.stdout:
                answer = json.loads(line)
                if answer.get('id') == self.last:
                    if 'error' in answer:
                        raise Failed(answer['error'].get('message', 'OpenWiki refused'))
                    return answer['result']
            raise Failed('OpenWiki ended without an answer. It needs Node.js 22.22 or later.')
        except BaseException:  # also a signal in the middle.  Files are put back after this, so it must not write any more
            self.close()
            raise

    def call(self, tool, arguments):
        result = self.ask('tools/call', {'name': 'openwiki_' + tool, 'arguments': arguments})
        text = '\n'.join(part.get('text', '') for part in result.get('content', []))
        if result.get('isError'):
            raise Failed(text)
        return result.get('structuredContent') or json.loads(text)

    def close(self):
        with contextlib.suppress(BrokenPipeError):  # as above, for what was not sent
            self.process.stdin.close()
        self.process.stdout.buffer.read()  # it cannot end while nobody takes its answer
        self.process.wait()


def git(*args):
    done = subprocess.run(['git', *args], capture_output=True, encoding='utf-8', errors='surrogateescape')
    return done.stdout.strip() if done.returncode == 0 else ''


def folder(level):
    """Where the wiki of a level is: OpenWiki's usual place, or the one that the repository chose."""
    name = FOLDER
    if os.path.isfile(CONFIG):
        with open(CONFIG, encoding='utf-8') as f:
            name = json.load(f).get('wikiDirectory', FOLDER)
    return name if level == '.' else level + '/' + os.path.basename(name)


def scope(level):
    """The rules that show OpenWiki this level alone, and of the levels right below it only the README.

    A rule that shows something works only if nothing above it is hidden, as in .gitignore.  So they go down folder by folder."""
    name = os.path.basename(folder('.'))
    marks = git('ls-files', '-z', '-co', '--exclude-standard', '--', *('*/%s/%s' % (name, mark) for mark in ('.last-update.json', '.run.json')))
    others = sorted({os.path.dirname(os.path.dirname(mark)) for mark in marks.split('\0') if os.path.dirname(mark) not in ('', folder('.'))} - {level})
    rules, above = [], ''
    for part in [] if level == '.' else level.split('/'):
        rules += [above + '/*', '!%s/%s' % (above, part)]
        above += '/' + part
    below = [o for o in others if level == '.' or o.startswith(level + '/')]
    return rules + [rule for o in below if not any(o.startswith(b + '/') for b in below) for rule in ('/%s/*' % o, '!/%s/README.md' % o)]


def content(path):
    if not os.path.isfile(path):
        return None
    with open(path, encoding='utf-8', errors='surrogateescape', newline='') as f:
        return f.read()


def write(path, text):
    """Make a file hold this text, or be gone if there is none."""
    if text is not None:
        with open(path, 'w', encoding='utf-8', errors='surrogateescape', newline='') as f:
            f.write(text)
    elif os.path.exists(path):
        os.remove(path)


def put_back(note):
    """Give the files that a level changed what they held before.

    One of OpenWiki's settings that is neither as it was nor as the level left it stays: somebody has changed it since, or a write
    was cut off.  What it held before is then kept beside the note.  A file for agents that somebody has changed since just stays."""
    for path, (before, ours) in json.loads(content(note) or '{}').items():
        now = content(path)
        if now is not None and (now == ours or path not in (CONFIG, IGNORE) and
                                SECTION.sub('', now).strip() == SECTION.sub('', before or '').strip()):
            write(path, before)
        elif now != before and ours is not None:
            said = 'There was no such file before.'
            if before is not None:
                handle, kept = tempfile.mkstemp('-' + path.lstrip('.'), 'wiki-kept-', os.path.dirname(note))  # a new name each time
                os.close(handle)
                write(kept, before)
                said = 'What it held before is in %s.' % kept
            print('wiki.py: %s was not put back, because it has changed since. %s' % (path, said), file=sys.stderr)
    write(note, None)


@contextlib.contextmanager
def scoped(level):
    """OpenWiki knows one wiki for each repository.  Point it at this level while it runs, and put back what was there.

    What was there is first noted in git's own folder.  If this is killed, the next command puts it back from there."""
    own = git('rev-parse', '--absolute-git-dir')
    note = os.path.join(own, 'wiki-level.json')
    with open(os.path.join(own, 'wiki.lock'), 'w', encoding='utf-8') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise Failed('Another command of wiki.py is still at work in this checkout.') from e
        put_back(note)
        rules, new = scope(level), {}
        if rules:  # the repository's own rules come last, so that they win
            new[IGNORE] = '\n'.join([*rules, '']) + (content(IGNORE) or '')
        if level != '.':
            new.update({CONFIG: json.dumps({'wikiDirectory': folder(level)}), 'AGENTS.md': None, 'CLAUDE.md': None})
        write(note + '.new', json.dumps({path: (content(path), ours) for path, ours in new.items()}))
        os.replace(note + '.new', note)
        try:
            for path, ours in new.items():
                if ours is not None:
                    write(path, ours)
            yield
        finally:
            put_back(note)


def slug(text):
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')


def id_of(text):
    """The id in the settings that a page starts with, also where one of the lines around them holds more than it may."""
    block = SETTINGS.match(text)
    found = re.search(r'^id:[ \t]*["\']?([^"\'\s#]+)', block.group(2) if block else '', re.M)
    return found.group(1) if found else None


def give_id(page, wiki):
    """Give a page the permanent id that AI-XF asks for.  The one that it had in the last commit stays, whatever it says now."""
    with open(page, encoding='utf-8') as f:
        text = f.read()
    block, now = SETTINGS.match(text), id_of(text)
    if not block or block.group(1) or block.group(3):
        raise Failed('%s does not start with settings between two lines that hold only `---`.' % page)
    name = id_of(git('show', 'HEAD:' + page)) or now or slug(os.path.relpath(page, wiki)[:-len('.md')])
    taken = [path for path in glob.glob(glob.escape(wiki) + '/**/*.md', recursive=True)
             if os.path.normpath(path) != os.path.normpath(page) and id_of(content(path) or '') == name]
    if not name or taken:
        raise Failed('%s needs an `id` of its own at its top: %s.' % (page, '%s has the id %s already' % (taken[0], name) if taken else 'its name gives none'))
    top = block.group(2)
    if now != name or len(re.findall('(?m)^id:', top)) > 1:
        with open(page, 'w', encoding='utf-8') as f:
            f.write('---\nid: %s\n' % name + re.sub(r'(?m)^id:.*\n', '', top) + text[len('---\n' + top):])


def repository():
    """The owner and the name of this repository, and whether GitHub says that it is still called that.

    The address of a clone can hold an old name, which GitHub sends on, and also a password, which must not get anywhere."""
    url = git('remote', 'get-url', 'origin')
    url = urllib.parse.urlsplit(url if '://' in url else 'ssh://' + url.replace(':', '/', 1))
    parts = [part for part in re.sub(r'(\.git)?/*$', '', url.path.split('@')[-1]).split('/') if part][-2:]
    if url.hostname != 'github.com' or len(parts) != 2:
        return parts, False
    try:
        done = subprocess.run(['gh', 'api', 'repos/' + '/'.join(parts)], capture_output=True, text=True)
        return json.loads(done.stdout)['full_name'].split('/'), True
    except (OSError, ValueError, KeyError, TypeError):
        return parts, False


def write_manifest(wiki, level):
    """AI-XF's description of the whole wiki, and what to know about a new one.  In one that is there only the version moves: the
    namespace must never change."""
    path = os.path.join(wiki, MANIFEST)
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            text = f.read()
        with open(path, 'w', encoding='utf-8') as f:
            f.write(re.sub(r'(?m)^ai-xf:.*$', 'ai-xf: "%s"' % AI_XF, text))
        return {}
    parts, sure = repository()
    # slug never makes two dashes, so no level of one repository gets the name of another repository.  A level always has a name
    below = [] if level == '.' else [slug(part) or part.encode().hex() for part in level.split('/')]
    top = (slug(parts[-1]) if parts else '') or slug(os.path.basename(os.getcwd()))
    name, space = ('--'.join([whole, *below]) for whole in (top, slug('-'.join(parts)) or top))
    with open(path, 'w', encoding='utf-8') as f:
        f.write('ai-xf: "%s"\nname: %s\nnamespace: %s\nconformance: 2\n' % (AI_XF, name, space))
    return {'namespace': space, 'look': 'The namespace in %s must never change after the first merge. %s' % (
        path, 'GitHub confirmed the name of the repository.' if sure else 'It is from the address of this clone, so correct it if the repository was renamed.')}


def read(path):
    """The names and values in a file."""
    try:
        if path == '-':
            text = sys.stdin.read()
        else:
            with open(path, encoding='utf-8') as f:
                text = f.read()
        try:
            found = json.loads(text)
        except ValueError:
            import yaml
            try:
                loader = yaml.SafeLoader(text)
                loader.yaml_implicit_resolvers = {  # JSON has no dates, so one stays the text that it is
                    first: [(tag, form) for tag, form in forms if not tag.endswith(':timestamp')] for first, forms in loader.yaml_implicit_resolvers.items()}
                found = loader.get_single_data()
            except yaml.YAMLError as e:
                raise Failed('%s: %s' % (path, e)) from e
        found = json.loads(json.dumps(found, allow_nan=False))  # refuses what JSON does not have, and makes each name a text
    except (OSError, ImportError, ValueError, TypeError) as e:
        raise Failed('%s: %s' % (path, e)) from e
    if not isinstance(found, dict):
        raise Failed('%s holds no names with values, such as `pages:` or `claims:`.' % path)
    return found


def ignored(path):
    """Write what git ignores for this person into a file, with what is only there for the run, so that it is not taken for source."""
    own = os.path.expanduser(git('config', 'core.excludesFile') or os.path.join(os.environ.get('XDG_CONFIG_HOME') or '~/.config', 'git/ignore'))
    text = ''
    if os.path.isfile(own):
        with open(own, encoding='utf-8') as f:
            text = f.read() + '\n'
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text + '/%s\n/%s\n/%s\n' % (WORKFLOW, CONFIG, IGNORE))
    return path


@contextlib.contextmanager
def finished(wiki):
    """OpenWiki's own list of the pages that are written, to change something in it."""
    path = os.path.join(wiki, '.page-manifest.json')
    found = read(path) if os.path.exists(path) else {'pages': {}}
    before = json.dumps(found)
    yield found['pages']
    if json.dumps(found) != before:
        write(path, json.dumps(found, indent=2, ensure_ascii=False) + '\n')


def files_in(wiki):
    """The files of a wiki, and the links in it that lead to a folder, but not what is behind these."""
    return [os.path.join(top, name) for top, folders, names in os.walk(wiki)
            for name in names + [f for f in folders if os.path.islink(os.path.join(top, f))]]


def in_checkout(path):
    """Whether this is a file of the checkout itself.  A wiki can come from somebody else, and a link in it can lead to any file."""
    return os.path.realpath(path) == os.path.join(os.path.realpath('.'), path)


def pages_in(wiki):
    """The pages that say something: not the lists of pages, and not the instructions for the wiki."""
    return [path for path in sorted(files_in(wiki)) if path.endswith('.md') and os.path.basename(path) not in ('index.md', 'INSTRUCTIONS.md')]


def lines_of(text):
    """The lines as OpenWiki counts them, which end nowhere but at a line feed."""
    return re.findall('[^\n]*\n|[^\n]+', text or '')


def commit_of(name):
    """The full name of a commit, or nothing if this clone does not have it."""
    return git('rev-parse', '--verify', '-q', '--end-of-options', '%s^{commit}' % name)


@functools.lru_cache(None)
def at(commit, path):
    """What a file held in a commit, given by its full name, or nothing."""
    done = subprocess.run(['git', 'cat-file', 'blob', '--end-of-options', '%s:%s' % (commit, path)], capture_output=True)
    if commit and done.returncode and not commit_of(commit):
        raise lacking(commit)
    return done.stdout.decode('utf-8', 'surrogateescape') if commit and done.returncode == 0 else ''


def lacking(commit):
    if not re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', str(commit)):  # a wiki can come from somebody else, and this gets into a command
        return Failed('The wiki does not say which commit it describes: `.last-update.json` or `.page-manifest.json` is damaged.')
    return Failed('This clone lacks a commit that the wiki describes. Fetch it first: git fetch origin %s\n'
                  'GitHub has it even if it was only in the branch of a pull request. If nobody has it any more, '
                  'start with `begin update` instead, as docs/documentation.md says.' % commit)


def claims_in(wiki, commit=None):
    """The statements of the wiki by their id, each with its page, as they are now or were in a commit."""
    top = wiki + '/.claims/'
    names = git('ls-tree', '-r', '-z', '--name-only', commit, '--', top).split('\0') if commit else sorted(files_in(top))
    return {claim['id']: {**claim, 'page': wiki + '/' + name[len(top):-len('.json')] + '.md'} for name in names if name
            for claim in json.loads((at(commit, name) if commit else content(name)) or '{}').get('claims', [])}


@functools.lru_cache(None)
def differences(old, new):
    return difflib.SequenceMatcher(None, old, new, False).get_opcodes()


def compare(old, new, first, last):
    """Where these lines of an old file are in the new one, and how they differ.  Lines count from 0, and the last is not in."""
    places, said = [], []
    for what, a, b, c, d in differences(tuple(old), tuple(new)):
        start, end = max(a, first), min(b, last)
        if start > end or start == end and not first < a == b < last:
            continue
        if what == 'equal':
            places += [c + start - a, c + end - a]
            same = [' ' + line for line in old[start:end]]
            said += same if len(same) < 7 else [*same[:2], ' ...', *same[-2:]]
        else:
            places += [c, d]
            said += ['-' + line for line in old[start:end]] + ['+' + line for line in new[c:d]]
    return min(places, default=0), max(places, default=0), ''.join(line.rstrip('\n') + '\n' for line in said)


class Cited:
    """Lines of code that a statement rests on, looked up in the code as it is now."""

    def __init__(self, evidence, commits, files):
        """The commits are those in which the lines may have been where the evidence says.  Nothing is read but these files, and
        whoever prints a line takes it from `lines`."""
        cited, known = CITED.fullmatch(evidence['resource']), LINES.fullmatch(evidence.get('version', ''))
        self.before = urllib.parse.unquote(evidence['resource'].removeprefix('repo://'))
        self.path = urllib.parse.unquote(cited[1]) if cited else self.before
        self.changed, self.now, self.said, self.lines = True, None, '', []
        if not cited or not known:  # a whole file, or something that this does not understand
            return
        first, last = int(cited[2]) - 1, int(cited[3] or cited[2])
        self.before, count = '%s#L%d-L%d' % (self.path, first + 1, last), last - first
        if self.path not in files or not in_checkout(self.path) or not 0 <= first < last:
            return
        lines = self.lines = lines_of(content(self.path))

        def as_noted(lines):  # OpenWiki sees one sign in place of any that is no UTF-8
            if last > len(lines):
                return False
            text = ''.join(lines[first:last]).encode('utf-8', 'surrogateescape').decode('utf-8', 'replace')
            return hashlib.sha256(text.encode('utf-8')).hexdigest() == known[1]
        if as_noted(lines):
            self.changed, self.now = False, (first, last)
            return
        old = next(filter(as_noted, (lines_of(at(commit, self.path)) for commit in commits)), None)
        if not old or not lines:
            return
        there, before = ([n for n in range(len(text) - count + 1) if text[n:n + count] == old[first:last]] for text in (lines, old))
        if len(there) == len(before) == 1:  # moved.  If there were two before, one may be gone, and this may be the other
            start, end = there[0], there[0] + count
        else:
            start, end, self.said = compare(old, lines, first, last)
        self.changed, self.now = end - start != count or start not in there, (start, end) if end > start else None

    def __str__(self):
        return '%s#L%d-L%d' % (self.path, self.now[0] + 1, self.now[1]) if self.now else self.before

    def where(self):
        """Where the lines are now, in words."""
        return 'now L%d-L%d' % (self.now[0] + 1, self.now[1]) if self.now else 'not found'


def short(claim):
    return claim.replace('laim_', '')[:8]


def looked_up(wiki):
    """The statements of the wiki, and for each the lines that it cites."""
    last, told = read(wiki + '/.last-update.json').get('gitHead'), read(wiki + '/.page-manifest.json')['pages']
    known, files = claims_in(wiki), tracked()
    commits = {name: [str(c) for c in (told.get('/' + claim['page'], {}).get('gitHead'), last) if c] for name, claim in known.items()}
    return known, {name: [Cited(e, commits[name], files) for e in claim['evidence']] for name, claim in known.items()}


def tracked():
    """The files that git knows.  Others, such as one with passwords, are nothing that a wiki may show."""
    return set(git('ls-files', '-z', '--recurse-submodules').split('\0'))


def added(level, commit):
    """The files that are new since a commit, with their number of lines, as far as the wiki of this level sees them."""
    new = [line.split('\t', 2) for line in git('diff', '--numstat', '-z', '--no-renames', '--diff-filter=A', commit, 'HEAD').split('\0') if line]
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', errors='surrogateescape') as rules:
        rules.write('\n'.join([*scope(level), content(IGNORE) or '']))
        rules.flush()
        hidden = subprocess.run(['git', '-c', 'core.excludesFile=' + rules.name, 'check-ignore', '--no-index', '-z', '--stdin'],
                                input='\0'.join(path for _, _, path in new), capture_output=True, encoding='utf-8', errors='surrogateescape').stdout.split('\0')
    return ['%s (%s)' % (path, count) for count, _, path in new if path not in hidden and not path.startswith(folder(level) + '/')]


def due(level, days):
    """Whether the wiki is due for an update, and what an agent has to know for it."""
    which = {'level': '' if level == '.' else ' --level ' + shlex.quote(level)}  # in the commands that it names
    wiki = folder(level)
    last = read(wiki + '/.last-update.json')
    commit = commit_of(last.get('gitHead'))
    if not commit:
        raise lacking(last.get('gitHead'))
    known, cited = looked_up(wiki)
    pages, code, changed = {}, {}, {name: where for name, where in cited.items() if any(c.changed for c in where)}
    for name, where in changed.items():
        places = ', '.join('%s (%s)' % (c.before, c.where()) if c.changed else str(c) for c in where)
        pages.setdefault(known[name]['page'], []).append('- %s: %s\n  %s\n' % (short(name), known[name]['statement'], places))
        for c in where:
            if c.changed:
                code.setdefault((c.path, c.said or 'What was there is not known, or the file is gone. Look for yourself.\n'), []).append(short(name))
    new = added(level, commit)
    age = (datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(last['updatedAt'])).days
    said = '%d of %d statements rest on lines that have changed, and %d files are new. The last update was %d days ago.\n' % (len(changed), len(known), len(new), age)
    if not (changed or new):
        return 'Not due: ' + said
    if age < days and len(changed) < MANY:
        return 'Not due: ' + said + '`wiki.py%(level)s due 0` shows them all the same.\n' % which
    parts = ['Due.\n\n', TODO % which, '\n', said] + ['\n%s\n%s' % (page, ''.join(lines)) for page, lines in sorted(pages.items())]
    parts += ['\n%s, for %s\n%s' % (path, ', '.join(dict.fromkeys(names)), text) for (path, text), names in sorted(code.items())]
    if new:
        parts.append('\nNew files, with their number of lines: %s\n' % ', '.join(new[:40] + ['and %d more' % (len(new) - 40)] * (len(new) > 40)))
    return ''.join(parts)


def cite(evidence):
    """What an agent gives as evidence, as OpenWiki wants it: with a mark in front, and signs such as spaces in another form."""
    places = [e.get('resource') if isinstance(e, dict) else e for e in (evidence if isinstance(evidence, list) else [evidence])]
    parts = [(e, *found.groups()) for e in places if isinstance(e, str) and (found := re.fullmatch(r'(?s)(.+)(#L\d+(?:-L\d+)?)', e))]
    if len(parts) != len(places):  # OpenWiki took whole files once, but does not any more
        raise Failed('`evidence` is a list of places with their lines, such as src/orders.py#L40-L58, not %s.' % evidence)
    return [{'resource': e if e.startswith('repo://') else 'repo://' + urllib.parse.quote(path, safe="/!~*'()") + lines} for e, path, lines in parts]


def decided(wiki, given):
    """What to hand in for each page, from what an agent has decided about the statements."""
    if set(given) - {'confirmed', 'retracted', 'claims', 'deletePages'}:
        raise Failed('The file holds `confirmed`, `retracted`, `claims` and `deletePages`, and nothing else: %s.' % ', '.join(sorted(given)))
    known, cited = looked_up(wiki)
    work, done = {}, set()

    def full(name):
        found = [i for i in known if i == name or i.replace('laim_', '').startswith(str(name))]
        if len(found) != 1 or found[0] in done:
            raise Failed('%s: %s' % (name, 'There is no such statement.' if not found else 'It is there twice.' if len(found) == 1 else
                                     'This can be ' + ' or '.join(found)))
        done.add(found[0])
        return found[0]

    def job(page):
        return work.setdefault('/' + page.lstrip('/'), {'claims': [], 'retractedClaimIds': []})
    for name in map(full, given.get('retracted') or []):
        job(known[name]['page'])['retractedClaimIds'].append(name)
    for claim in [{'id': name} for name in given.get('confirmed') or []] + (given.get('claims') or []):
        if not isinstance(claim, dict):
            raise Failed('Under `claims`, each one has its own names and values, such as `statement: ...`, not: %s' % claim)
        if 'id' in claim:  # what is not said stays as it was, and lines that have moved are cited where they are now
            name = full(claim['id'])
            if 'evidence' not in claim and any(c.changed and not c.now for c in cited[name]):
                raise Failed('%s rests on lines that were not found, so it needs new `evidence`, or to be retracted.' % short(name))
            claim = {'page': known[name]['page'], 'statement': known[name]['statement'], 'evidence': list(map(str, cited[name])), **claim, 'id': name}
        if not all(claim.get(part) for part in ('page', 'statement', 'evidence')):
            raise Failed('A new statement needs `page`, `statement` and `evidence`: %s' % claim)
        job(claim.pop('page'))['claims'].append({**claim, 'evidence': cite(claim['evidence'])})
    away = {'/' + page.lstrip('/') for page in given.get('deletePages') or []}
    left = ['%s: %s' % (short(name), known[name]['statement']) for name, where in cited.items()
            if any(c.changed for c in where) and name not in done and '/' + known[name]['page'] not in away]
    if left:
        raise Failed('Not decided yet:\n' + '\n'.join(left))
    told = read(wiki + '/.page-manifest.json')['pages']
    for page in pages_in(wiki):  # those that somebody has edited, or written
        if '/' + page not in away and told.get('/' + page, {}).get('pageVersion') != version_of(page):
            job(page)
    for page in sorted(away & set(work)):
        if work.pop(page)['claims']:
            raise Failed('%s is under `deletePages`, so it can hold no statements. Move them to another page, or retract them.' % page.lstrip('/'))
    for page in work:
        if not os.path.isfile(page.lstrip('/')):
            raise Failed('%s is not written yet.' % page.lstrip('/'))
    return work, away


def update(server, given, level):
    """All from `begin` to `finish`, for pages that are edited and statements that are decided on.  If it fails, nothing has changed."""
    wiki = folder(level)
    if os.path.exists(wiki + '/.run.json'):
        raise Failed('A run is open here. Complete it with `next`, `submit` and `finish`.')
    work, away = decided(wiki, given)
    before = {path: content(path) for path in [*files_in(wiki), 'AGENTS.md', 'CLAUDE.md']}  # it writes into these two as well
    try:
        answer = begin(server, 'update', level, force=bool(work or away))
        if answer['status'] == 'noop':
            return answer
        run_id = answer['runId']
        server.call('submit_plan', {'runId': run_id, 'deletePages': sorted(away), 'pages': [
            {'path': page, 'title': page, 'purpose': 'Say what the code does now'} for page in sorted(work)]})
        while 'job' in (answer := server.call('next_page', {'runId': run_id})):
            page = answer['job']['path']
            give_id(page.lstrip('/'), wiki)
            server.call('submit_page', {**work.get(page, {}), 'runId': run_id, 'jobId': answer['job']['id']})
        return finish(server, run_id, level)
    except BaseException:
        undo(wiki, before)
        raise


def undo(wiki, before):
    """Put back what the files held.  Nobody can tell what OpenWiki has changed from what somebody else has written there meanwhile.
    So what they held until now is kept in git's own folder, and a new file stays if it is not one of OpenWiki's own."""
    aside = None
    for path in sorted({*before, *files_in(wiki)}):
        now, old = content(path), before.get(path)
        if now == old or path not in before and '/.' not in path[len(wiki):] and os.path.basename(path) != 'index.md':
            continue
        if now is not None:
            aside = aside or tempfile.mkdtemp('', 'wiki-kept-', git('rev-parse', '--absolute-git-dir'))
            os.makedirs(os.path.dirname(os.path.join(aside, path)), exist_ok=True)
            write(os.path.join(aside, path), now)
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        write(path, old)
    if aside:
        print('wiki.py: The files are as they were before the update. What they held when it failed is in %s' % aside, file=sys.stderr)


def body(page):
    """A page without its settings."""
    block = SETTINGS.match(page)
    return page[block.end():] if block else page


def proof(wiki, since):
    """What a reader has to check: the new text, the statements that are new or have other code, and the lines that they cite."""
    def text(page):
        block = SETTINGS.match(page)
        return re.findall('(?m)^(?:title|description):.*\n(?:[ \t].*\n)*', block.group(2) if block else '') + lines_of(body(page))

    def words(claim):
        return claim['statement'], [e.get('version') for e in claim['evidence']]
    commit = commit_of(since)
    if not commit:
        raise Failed('There is no commit %s here.' % since)
    before, now, files, said, code = claims_in(wiki, commit), claims_in(wiki), tracked(), [], {}
    for page in pages_in(wiki):
        old, new = text(at(commit, page)), text(content(page) or '')
        fresh = [line.rstrip('\n') + '\n' for what, _, _, c, d in differences(tuple(old), tuple(new)) if what != 'equal'
                 for line in new[c:d] if line.strip()]
        for claim in [c for name, c in now.items() if c['page'] == page and (name not in before or words(c) != words(before[name]))]:
            where = [Cited(e, [commit], files) for e in claim['evidence']]
            fresh.append('- %s [%s]\n' % (claim['statement'], ', '.join(map(str, where))))
            for c in where:
                if c.now:
                    code.setdefault(c.path, {}).update((n, c.lines[n]) for n in range(*c.now))
        if fresh:
            said += ['\n## %s\n' % page, *fresh]
    if not said:
        return 'Nothing in the wiki is new since %s.\n' % since
    for path, lines in sorted(code.items()):
        last = -1
        said.append('\n## %s\n' % path)
        for n, line in sorted(lines.items()):
            said += (['...\n'] if n != last + 1 else []) + ['%d %s\n' % (n + 1, line.rstrip('\n'))]
            last = n
    return ''.join([PROOF, *said])


def version_of(page):
    return 'sha256:' + hashlib.sha256((content(page) or '').encode('utf-8', 'surrogateescape')).hexdigest()


def finish(server, run_id, level):
    with finished(folder(level)) as pages:
        for page in pages.values():
            if page.get('completedRunId') == run_id:
                page['completedBy'] = AUTHOR  # goes from here into the page
    answer = server.call('finish', {'runId': run_id})
    return {**answer, **write_manifest(folder(level), level)}


def begin(server, mode, level, force=False):
    """Start a run, or take up the one that the repository records.  With `force` also if neither the code nor a page has changed."""
    wiki = folder(level)
    state = os.path.join(wiki, '.run.json')
    if os.path.isfile(state):
        mode = read(state).get('mode', mode)
    elif mode == 'init' and set(os.listdir(wiki) if os.path.isdir(wiki) else []) - {'INSTRUCTIONS.md'}:
        raise Failed('%s/ is not empty, and init would delete what is in it. Use `due` and `update`, or move it away.' % wiki)
    elif mode == 'update':
        with finished(wiki) as pages:
            # OpenWiki does not start while a page is not as it left it.  One that it knows nothing of is one to look at again
            for page in list(pages):
                if pages[page].get('pageVersion') != version_of(page.lstrip('/')):
                    del pages[page]
    had = os.path.exists(WORKFLOW)
    try:
        return server.call('begin', {'root': os.getcwd(), 'mode': mode, 'force': force})
    finally:
        if not had and os.path.exists(WORKFLOW):  # it would run a model on a schedule, with a key of its own
            os.remove(WORKFLOW)
            for path in ('.github/workflows', '.github'):
                if not os.listdir(path):
                    os.rmdir(path)


def run(server, command, args, level):
    wiki = folder(level)
    if command == 'begin':
        mode = args[0] if args else 'update' if os.path.isfile(os.path.join(wiki, '.last-update.json')) else 'init'
        if mode not in ('init', 'update'):
            raise Failed('A run is init or update, not %s.' % mode)
        answer = begin(server, mode, level)
        for window in answer.get('pageUpdateWindows', []):  # long lists, which `git log` can show
            window.pop('commits', None)
            window.pop('changedPaths', None)
        return answer
    if command == 'update':
        return update(server, read(args[0]), level)
    if not os.path.isfile(os.path.join(wiki, '.run.json')):
        raise Failed('No run is open here. Start one with `begin`.')
    run_id = begin(server, 'update', level)['runId']
    if command == 'plan':
        return server.call('submit_plan', {**read(args[0]), 'runId': run_id})
    if command == 'finish':
        return finish(server, run_id, level)
    answer = server.call('next_page', {'runId': run_id})
    if command == 'submit':
        if 'job' not in answer:
            raise Failed('Every page is handed in. Complete the run with `finish`.')
        page = answer['job']['path'].lstrip('/')
        if not os.path.isfile(page):
            raise Failed('%s is not written yet.' % page)
        give_id(page, wiki)
        answer = server.call('submit_page', {**read(args[0]), 'runId': run_id, 'jobId': answer['job']['id']})
    return answer


def main(argv, server=('npx', '-y', OPENWIKI, 'mcp', '--host', AGENT)):
    level = '.'
    if argv[:1] == ['--level'] and len(argv) > 1:
        level, argv = os.path.normpath(argv[1]).replace(os.sep, '/'), argv[2:]
    command, args = (argv or [''])[0], argv[1:]
    if command not in USAGE or not USAGE[command][0] <= len(args) <= USAGE[command][1]:
        raise SystemExit(__doc__.strip())
    try:
        if git('rev-parse', '--show-toplevel') != os.path.realpath('.'):
            raise Failed('Run this at the top of the repository.')
        if not os.path.isdir(level) or level.startswith(('..', '/')):
            raise Failed('%s is not a folder of this repository.' % level)
        if command in ('due', 'update', 'proof') and not os.path.isfile(folder(level) + '/.last-update.json'):
            raise Failed('There is no wiki here yet. Start with `begin`, as docs/documentation.md says.')
        for path in files_in(folder(level)) if command in ('due', 'update', 'proof') else []:
            if not in_checkout(path):
                raise Failed('%s is a link, or in a folder that is one, so nothing is read here.' % path)
        if command == 'due':
            if args and not args[0].isdecimal():
                raise Failed('`due` takes a number of days, not %s.' % args[0])
            return print(due(level, int((args or [7])[0])), end='')
        if command == 'proof':
            return print(proof(folder(level), (args or ['HEAD'])[0]), end='')
        with tempfile.TemporaryDirectory() as own, scoped(level):
            wiki = OpenWiki(list(server), ignored(os.path.join(own, 'ignore')))
            try:
                print(json.dumps(run(wiki, command, args, level), indent=1, ensure_ascii=False))
            finally:
                wiki.close()
    except Failed as e:
        raise SystemExit('wiki.py: %s' % e) from e


if __name__ == '__main__':
    sys.stdout.reconfigure(errors='backslashreplace')  # type: ignore[union-attr]  # code can hold signs that are no UTF-8
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so that what a level changed is put back
    main(sys.argv[1:])
