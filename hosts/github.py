"""Reach GitHub through its command gh, which finds the token itself.  See hosting.py for what a host's file does."""
import contextlib
import json
import os
import re
import secrets
import subprocess
import time

from hosting import Failed, Missing

NAME = 'GitHub'
LONGEST = 256, 65536, 131000  # the last one is what Linux hands to gh
APART = 1
LINK = r'github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/(\d+)\b'


def here(address):
    known = {'github.com', 'ssh.github.com', os.environ.get('GH_HOST', 'github.com').lower()}
    found = re.match(r'(?:\w+://)?(?:[^@/]*@)?([\w.-]+)', address)
    return os.environ.get('GITHUB_ACTIONS') == 'true' or bool(found) and found[1].lower() in known


def gh(*command):
    try:  # a byte that is no UTF-8, as the log of a job may have, comes as a sign of its own, and can be turned back
        done = subprocess.run(['gh', *command], capture_output=True, encoding='utf-8', errors='surrogateescape')
    except OSError as e:
        raise Failed('gh does not start: %s' % e)
    if done.returncode:
        raise (Missing if re.search('HTTP (404|410)|No commit found for SHA', done.stderr) else Failed)('GitHub did not answer, or refused: %s' % (' '.join(done.stderr.split()) or 'gh gave no reason'))
    return done.stdout


PAUSES = 2, 8  # seconds before a question is asked again
PASSES = re.compile(r'HTTP 5\d\d|error connecting|connection re(?:set|fused)|time(?:d )?out|\bEOF\b', re.I)  # a fault that a moment can mend


def read(*asked):
    """What stands at a path, as it comes.  The path is last, after the options of `gh api`.  A question that changes nothing is asked again after a fault that passes."""
    for pause in PAUSES:
        try:
            return gh('api', *asked)
        except Failed as e:
            if not PASSES.search(str(e)):
                raise
        time.sleep(pause)
    return gh('api', *asked)


def ask(path, method, fields):
    given = [text for name, value in fields.items() for one in (value if isinstance(value, list) else [value])
             for text in ('-f', '%s%s=%s' % (name, '[]' * isinstance(value, list), one))]
    if not method and not given:
        return json.loads(read(path))
    # what writes is done once: a fault does not say whether GitHub did it
    return json.loads(gh('api', *(['-X', method] if method else []), *given, path))


def release(tag, commit, title, notes, files, draft, early):
    part = '%s-unfinished-%s' % (tag, secrets.token_hex(4))  # its tag until all files are there, so that nobody takes half a release for the whole
    about = ['--target', commit, *['--prerelease'] * early, '--latest=false']
    try:
        gh('release', 'create', part, '--title', 'Unfinished: ' + title, '--notes-file', notes, '--draft', *about, *files)
        return gh('release', 'edit', part, '--tag', tag, '--title', title, '--draft=%s' % str(draft).lower(), *about).strip()
    except Failed:
        with contextlib.suppress(Failed):  # there is nothing by this name, or it stays and the name says so
            gh('release', 'delete', part, '--yes')
        raise
