"""Reach GitHub through its command gh, which finds the token itself.  See hosting.py for what a host's file does."""
import json
import os
import re
import subprocess

from hosting import Failed, Missing

NAME = 'GitHub'
LINK = r'github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/(\d+)\b'


def here(address):
    known = {'github.com', 'ssh.github.com', os.environ.get('GH_HOST', 'github.com').lower()}
    found = re.match(r'(?:\w+://)?(?:[^@/]*@)?([\w.-]+)', address)
    return os.environ.get('GITHUB_ACTIONS') == 'true' or bool(found) and found[1].lower() in known


def gh(*command, token=None):
    try:
        done = subprocess.run(['gh', *command], capture_output=True, text=True, env=None if token is None else {**os.environ, 'GH_TOKEN': token})
    except OSError as e:
        raise Failed('gh does not start: %s' % e)
    if done.returncode:
        kind = Missing if re.search(r'HTTP (404|410|422)', done.stderr) else Failed
        raise kind('GitHub did not answer, or refused: %s' % (' '.join(done.stderr.split())[-500:] or 'gh gave no reason'))
    return done.stdout


def ask(path, method, fields, token):
    given = [text for name, value in fields.items() for one in (value if isinstance(value, list) else [value])
             for text in ('-f', '%s%s=%s' % (name, '[]' * isinstance(value, list), one))]
    return json.loads(gh('api', *(['-X', method] if method else []), *given, path, token=token))


def release(tag, commit, title, notes, files):
    gh('release', 'create', tag, '--target', commit, '--title', title, '--notes-file', notes, '--latest=false', *files)
