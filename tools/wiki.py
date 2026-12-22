#!/usr/bin/env python3
"""Write the wiki of a repository with OpenWiki, from inside a coding agent, so that it also meets OKF and AI-XF.

    wiki.py begin [init|update]    start a run, or go on with one that was interrupted
    wiki.py plan <file>            hand in the pages to write
    wiki.py next                   the next page to write
    wiki.py submit <file>          hand in that page, once it is written, with the claims that it makes
    wiki.py finish                 complete the run

Run it at the top of the repository.  `wiki.py --level <folder> <command>` is for the wiki of a part that has its own, in
<folder>/openwiki.  The files are YAML, or JSON if PyYAML is missing, and `-` is the standard input.  The agent that calls this
is the model: it reads and writes the pages itself, so no key is needed and nothing is sent anywhere else.
Linux or macOS, Python 3.11 or later, git and Node.js 22.22 or later.  See docs/documentation.md.
"""
import contextlib
import fcntl
import glob
import hashlib
import json
import os
import re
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
USAGE = {'begin': (0, 1), 'plan': (1, 1), 'next': (0, 0), 'submit': (1, 1), 'finish': (0, 0)}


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
        try:
            self.ask('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'wiki.py', 'version': '1'}})
            self.tell({'method': 'notifications/initialized'})
        except Failed:
            self.close()
            raise

    def tell(self, message):
        with contextlib.suppress(BrokenPipeError):  # it has ended, and `ask` says so
            self.process.stdin.write(json.dumps({'jsonrpc': '2.0', **message}) + '\n')
            self.process.stdin.flush()

    def ask(self, method, params):
        self.last += 1
        self.tell({'id': self.last, 'method': method, 'params': params})
        for line in self.process.stdout:
            answer = json.loads(line)
            if answer.get('id') == self.last:
                if 'error' in answer:
                    raise Failed(answer['error'].get('message', 'OpenWiki refused'))
                return answer['result']
        raise Failed('OpenWiki ended without an answer. It needs Node.js 22.22 or later.')

    def call(self, tool, arguments):
        result = self.ask('tools/call', {'name': 'openwiki_' + tool, 'arguments': arguments})
        text = '\n'.join(part.get('text', '') for part in result.get('content', []))
        if result.get('isError'):
            raise Failed(text)
        return result.get('structuredContent') or json.loads(text)

    def close(self):
        with contextlib.suppress(BrokenPipeError):  # as above, for what was not sent
            self.process.stdin.close()
        self.process.wait()


def git(*args):
    done = subprocess.run(['git', *args], capture_output=True, text=True)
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


def begin(server, mode, level):
    """Start a run, or take up the one that the repository records."""
    wiki = folder(level)
    state = os.path.join(wiki, '.run.json')
    if os.path.isfile(state):
        mode = read(state).get('mode', mode)
    elif mode == 'init' and set(os.listdir(wiki) if os.path.isdir(wiki) else []) - {'INSTRUCTIONS.md'}:
        raise Failed('%s/ is not empty, and init would delete what is in it. Use `begin update`, or move it away.' % wiki)
    elif mode == 'update':
        with finished(wiki) as pages:
            # OpenWiki does not start while a page is not as it left it.  One that it knows nothing of is one to look at again
            for page in list(pages):
                text = (content(page.lstrip('/')) or '').encode('utf-8', 'surrogateescape')
                if pages[page].get('pageVersion') != 'sha256:' + hashlib.sha256(text).hexdigest():
                    del pages[page]
    had = os.path.exists(WORKFLOW)
    try:
        return server.call('begin', {'root': os.getcwd(), 'mode': mode})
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
        return begin(server, mode, level)
    if not os.path.isfile(os.path.join(wiki, '.run.json')):
        raise Failed('No run is open here. Start one with `begin`.')
    run_id = begin(server, 'update', level)['runId']
    if command == 'plan':
        return server.call('submit_plan', {**read(args[0]), 'runId': run_id})
    if command == 'finish':
        with finished(wiki) as pages:
            for page in pages.values():
                if page.get('completedRunId') == run_id:
                    page['completedBy'] = AUTHOR  # goes from here into the page
        answer = server.call('finish', {'runId': run_id})
        return {**answer, **write_manifest(wiki, level)}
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
        with tempfile.TemporaryDirectory() as own, scoped(level):
            wiki = OpenWiki(list(server), ignored(os.path.join(own, 'ignore')))
            try:
                print(json.dumps(run(wiki, command, args, level), indent=1, ensure_ascii=False))
            finally:
                wiki.close()
    except Failed as e:
        raise SystemExit('wiki.py: %s' % e) from e


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so that what a level changed is put back
    main(sys.argv[1:])
