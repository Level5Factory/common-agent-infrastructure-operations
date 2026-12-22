#!/usr/bin/env python3
"""Keep the formats of documentation, and the programs that write and check them, at their latest versions.

    formats.py update    look for newer versions, write them into formats.toml, and say what changed
    formats.py try       write a small wiki with these versions, in a folder of its own, and check it

`try` downloads and runs the programs.  `update` only reads what their makers publish.
Python 3.11 or later, git and curl.  `try` also needs Node.js.  See docs/documentation.md.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, 'formats.toml')
RAW = 'https://raw.githubusercontent.com/'
PAGE = '---\ntype: concept\ntitle: %s\ndescription: %s\nlinks:\n  - rel: relates-to\n    to: %s\n---\n\n# %s\n\nSee [the other page](/openwiki/%s.md).\n'


class Failed(Exception):
    pass


def get(url):
    done = subprocess.run(['curl', '-fsSL', '--retry', '3', url], capture_output=True)
    if done.returncode:
        raise Failed('%s: %s' % (url, done.stderr.decode().strip()))
    return done.stdout


def head(repository):
    """The commit that a repository's default branch is at."""
    done = subprocess.run(['git', 'ls-remote', 'https://github.com/' + repository, 'HEAD'], capture_output=True, text=True)
    if not done.stdout:
        raise Failed('%s: %s' % (repository, done.stderr.strip()))
    return done.stdout.split()[0]


def latest(entry):
    """The same entry at the version that its makers now offer."""
    if 'npm' in entry:
        package = json.loads(get('https://registry.npmjs.org/' + entry['npm']))
        version = package['dist-tags']['latest']
        return {'npm': entry['npm'], 'version': version, 'before': package['time'][version]}
    owner, name, _, path = entry['validator'].split('/', 3)
    base = '%s/%s/%s/' % (owner, name, head(owner + '/' + name))
    version = re.search(r'\*\*Version:?(?:\*\*)?\s*(\d+(?:\.\d+)*)', get(RAW + base + 'SPEC.md').decode())
    if not version:
        raise Failed('%sSPEC.md does not say which version it is.' % base)
    return {'validator': base + path, 'sha256': hashlib.sha256(get(RAW + base + path)).hexdigest(), 'version': version.group(1)}


def number(entry):
    return [int(n) for n in re.findall(r'\d+', entry['version'])]


def update(path=FILE):
    """Write down what is newer, and return a line about each."""
    with open(path, encoding='utf-8') as f:
        text = f.read()
    entries, news = tomllib.loads(text), []
    for name, old in entries.items():
        new = latest(old)
        if not re.fullmatch(r'\d+(\.\d+)*', new['version']):
            raise Failed('%s calls its latest version %r, which is not a number.' % (name, new['version']))
        if number(new) > number(old):
            entries[name] = new
            news.append('%s %s, was %s' % (name, new['version'], old['version']))
    if news:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text[:text.index('\n[') + 1] + '\n'.join(
                '[%s]\n%s' % (name, ''.join('%s = %s\n' % (k, json.dumps(v)) for k, v in entry.items())) for name, entry in entries.items()))
    return news


def attempt():
    """A wiki of two pages, from the first step to the check.  Then a link to a new page is written into one of them by hand."""
    def run(*command, given=None):
        done = subprocess.run(command, input=json.dumps(given), stdout=subprocess.PIPE, text=True, cwd=box, env=env)
        if done.returncode:
            raise Failed('%s ended with %d. %s' % (' '.join(command), done.returncode, done.stdout))
        return done.stdout

    def wiki(*args, given=None):
        return run(sys.executable, os.path.join(HERE, 'wiki.py'), *args, given=given)

    def hand_in(pages):
        """Write these pages, each with a link to another one.  A page that is there already stays as it is, with its claims."""
        wiki('plan', '-', given={'pages': [
            {'path': '/openwiki/%s.md' % p, 'title': p, 'purpose': 'What it does', 'seedPaths': ['greet.py']} for p in pages]})
        while 'job' in (answer := json.loads(wiki('next'))):
            path = os.path.join(box, answer['job']['path'].lstrip('/'))
            name = os.path.relpath(path, os.path.join(box, 'openwiki'))[:-len('.md')]
            claims = {}
            if not os.path.exists(path):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(PAGE % (name, 'What it does.', pages[name].replace('/', '-'), name, pages[name]))
                claims = {'claims': [{'statement': 'greet puts Hello before a name.', 'evidence': [{'resource': 'repo://greet.py#L1-L2'}]}]}
            wiki('submit', '-', given=claims)
        wiki('finish')
        run('git', 'add', '-A')

    env = {**os.environ, **{'GIT_%s_%s' % (who, what): 'a@example.com' for who in ('AUTHOR', 'COMMITTER') for what in ('NAME', 'EMAIL')}}
    with tempfile.TemporaryDirectory() as box:
        with open(os.path.join(box, 'greet.py'), 'w', encoding='utf-8') as f:
            f.write('def greet(name):\n    return "Hello, " + name\n')
        run('git', 'init', '-q')
        run('git', 'add', '-A')
        run('git', 'commit', '-qm', 'Greet')
        wiki('begin')
        run('git', 'add', 'AGENTS.md')  # or this would count as a change of the code later on
        run('git', 'commit', '-qm', 'Rules')
        hand_in({'quickstart': 'parts/greeting', 'parts/greeting': 'quickstart'})
        run('git', 'commit', '-qm', 'Wiki')
        with open(os.path.join(box, 'openwiki/quickstart.md'), 'a', encoding='utf-8') as f:
            f.write('\nThen comes the [farewell](parts/farewell.md).\n')
        windows = json.loads(wiki('begin', 'update')).get('pageUpdateWindows') or []
        if [page for window in windows if window.get('fullReview') for page in window.get('pages', [])] != ['/openwiki/quickstart.md']:
            raise Failed('An update does not ask for a review of the page that was edited by hand, and of no other.')
        hand_in({'quickstart': 'parts/greeting', 'parts/farewell': 'quickstart'})
        return run(sys.executable, os.path.join(HERE, '../actions/check/check.py'), 'docs')


def main(argv):
    if argv not in (['update'], ['try']):
        raise SystemExit(__doc__.strip())
    try:
        print('\n'.join(update()) if argv == ['update'] else attempt())
    except Failed as e:
        raise SystemExit('formats.py: %s' % e) from e


if __name__ == '__main__':
    main(sys.argv[1:])
