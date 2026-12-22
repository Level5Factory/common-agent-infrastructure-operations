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
Python 3.11 or later, git and Node.js 22.22 or later.  See docs/documentation.md.
"""
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'formats.toml'), 'rb') as versions:
    FORMATS = tomllib.load(versions)
OPENWIKI = '%(npm)s@%(version)s' % FORMATS['openwiki']
AI_XF = '.'.join(FORMATS['ai-xf']['version'].split('.')[:2])
FOLDER = 'openwiki'
MANIFEST = 'manifest.ai-xf.yaml'
WORKFLOW = '.github/workflows/openwiki-update.yml'
CONFIG, IGNORE = '.openwiki.json', '.openwikiignore'
USAGE = {'begin': (0, 1), 'plan': (1, 1), 'next': (0, 0), 'submit': (1, 1), 'finish': (0, 0)}


class Failed(Exception):
    pass


class OpenWiki:
    """A conversation with OpenWiki's own server, which keeps its state in the repository between two of them."""

    def __init__(self, command, ignore):
        self.last = 0
        settings = int(os.environ.get('GIT_CONFIG_COUNT') or 0)
        env = {**os.environ, 'OPENWIKI_TELEMETRY_DISABLED': '1', 'DO_NOT_TRACK': '1',  # or it reports each run to its makers
               'npm_config_ignore_scripts': 'true',  # nothing that it is made of runs anything while it is installed
               'GIT_CONFIG_COUNT': str(settings + 1), 'GIT_CONFIG_KEY_%d' % settings: 'core.excludesFile', 'GIT_CONFIG_VALUE_%d' % settings: ignore}
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8', env=env)
        except OSError as e:
            raise Failed('%s does not start: %s' % (command[0], e)) from e
        self.ask('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'wiki.py', 'version': '1'}})
        self.tell({'method': 'notifications/initialized'})

    def tell(self, message):
        self.process.stdin.write(json.dumps({'jsonrpc': '2.0', **message}) + '\n')
        self.process.stdin.flush()

    def ask(self, method, params):
        self.last += 1
        try:
            self.tell({'id': self.last, 'method': method, 'params': params})
        except BrokenPipeError:
            pass  # it has ended, and the loop below says so
        for line in self.process.stdout:
            answer = json.loads(line)
            if answer.get('id') == self.last:
                if 'error' in answer:
                    raise Failed(answer['error'].get('message', 'OpenWiki refused'))
                return answer['result']
        raise Failed('OpenWiki ended without an answer. It needs Node.js 22.22 or later.')

    def call(self, tool, **arguments):
        result = self.ask('tools/call', {'name': 'openwiki_' + tool, 'arguments': arguments})
        text = '\n'.join(part.get('text', '') for part in result.get('content', []))
        if result.get('isError'):
            raise Failed(text)
        return result.get('structuredContent') or json.loads(text)

    def close(self):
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
    """The rules that show OpenWiki this level alone, and of a level below it only the README."""
    name = os.path.basename(folder('.'))
    marks = git('ls-files', '-co', '--exclude-standard', '--', *('*/%s/%s' % (name, mark) for mark in ('.last-update.json', '.run.json')))
    others = sorted({os.path.dirname(os.path.dirname(mark)) for mark in marks.splitlines() if os.path.dirname(mark) != folder('.')} - {level})
    below = [o for o in others if level == '.' or o.startswith(level + '/')]
    return ([] if level == '.' else ['/*', '!/' + level]) + [rule for o in below for rule in ('/' + o, '!/%s/README.md' % o)]


@contextlib.contextmanager
def scoped(level):
    """OpenWiki knows one wiki for each repository.  Point it at this level while it runs, and put back what was there."""
    rules, wiki = scope(level), folder(level)
    kept = {}
    for path in ([IGNORE] if rules else []) + ([CONFIG, 'AGENTS.md', 'CLAUDE.md'] if level != '.' else []):
        kept[path] = None
        if os.path.isfile(path):
            with open(path, 'rb') as f:
                kept[path] = f.read()
    try:
        if rules:
            with open(IGNORE, 'wb') as f:  # the repository's own rules come last, so that they win
                f.write('\n'.join([*rules, '']).encode() + (kept[IGNORE] or b''))
        if level != '.':
            with open(CONFIG, 'w', encoding='utf-8') as f:
                json.dump({'wikiDirectory': wiki}, f)
        yield
    finally:
        for path, content in kept.items():
            if content is not None:
                with open(path, 'wb') as f:
                    f.write(content)
            elif os.path.exists(path):
                os.remove(path)


def slug(text):
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')


def id_of(text):
    """The id in the block of settings that a page starts with."""
    block = re.match(r'---\n(.*?)^---$', text, re.S | re.M)
    found = block and re.search(r'^id:[ \t]*["\']?([^"\'\s#]+)', block.group(1), re.M)
    return found.group(1) if found else None


def give_id(page, wiki):
    """Give a page the permanent id that AI-XF asks for.  An id that the page has, or had in the last commit, stays."""
    with open(page, encoding='utf-8') as f:
        text = f.read()
    if id_of(text) or not text.startswith('---\n'):
        return
    name = id_of(git('show', 'HEAD:' + page)) or slug(os.path.relpath(page, wiki)[:-len('.md')])
    with open(page, 'w', encoding='utf-8') as f:
        f.write('---\nid: %s\n' % name + text[len('---\n'):])


def write_manifest(wiki, level):
    """AI-XF's description of the whole wiki.  In one that is there only the version moves: the namespace must never change."""
    path = os.path.join(wiki, MANIFEST)
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            text = f.read()
        with open(path, 'w', encoding='utf-8') as f:
            f.write(re.sub(r'(?m)^ai-xf:.*$', 'ai-xf: "%s"' % AI_XF, text))
        return
    parts = re.split('[/:]', re.sub(r'(\.git)?/*$', '', git('remote', 'get-url', 'origin')))[-2:]
    below = '' if level == '.' else '-' + level
    name = slug((slug(parts[-1]) or os.path.basename(os.getcwd())) + below)
    with open(path, 'w', encoding='utf-8') as f:
        f.write('ai-xf: "%s"\nname: %s\nnamespace: %s\nconformance: 2\n' % (AI_XF, name, slug('-'.join(parts) + below) if parts[-1] else name))


def read(path):
    try:
        if path == '-':
            text = sys.stdin.read()
        else:
            with open(path, encoding='utf-8') as f:
                text = f.read()
        try:
            return json.loads(text)
        except ValueError:
            import yaml
            return yaml.safe_load(text)
    except (OSError, ImportError) as e:
        raise Failed('%s: %s' % (path, e)) from e
    except yaml.YAMLError as e:
        raise Failed('%s: %s' % (path, e)) from e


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


def begin(server, mode, level):
    """Start a run, or take up the one that the repository records."""
    wiki = folder(level)
    state = os.path.join(wiki, '.run.json')
    if os.path.isfile(state):
        mode = read(state).get('mode', mode)
    elif mode == 'init' and set(os.listdir(wiki) if os.path.isdir(wiki) else []) - {'INSTRUCTIONS.md'}:
        raise Failed('%s/ is not empty, and init would delete what is in it. Use `begin update`, or move it away.' % wiki)
    had = os.path.exists(WORKFLOW)
    try:
        return server.call('begin', root=os.getcwd(), mode=mode)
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
        return server.call('submit_plan', runId=run_id, **read(args[0]))
    if command == 'finish':
        answer = server.call('finish', runId=run_id)
        write_manifest(wiki, level)
        return answer
    answer = server.call('next_page', runId=run_id)
    if command == 'submit':
        if 'job' not in answer:
            raise Failed('Every page is handed in. Complete the run with `finish`.')
        page = answer['job']['path'].lstrip('/')
        if not os.path.isfile(page):
            raise Failed('%s is not written yet.' % page)
        give_id(page, wiki)
        answer = server.call('submit_page', runId=run_id, jobId=answer['job']['id'], **read(args[0]))
    return answer


def main(argv, server=('npx', '-y', OPENWIKI, 'mcp', '--host', 'coding-agent')):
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
    main(sys.argv[1:])
