#!/usr/bin/env python3
"""The two ends of a review by Claude: lay out what it reads, and publish what it answers.

    review.py prepare    leaves nothing in the checkout but .review/: the changes, the spec and the repository's rules
    review.py publish    posts the answer on the pull request, and fails if the change should not merge

    GITHUB_EVENT_PATH, GITHUB_REPOSITORY, GITHUB_OUTPUT   set by GitHub
    SPEC                                                  patterns of files that belong to the spec, one on each line (prepare)
    HAS_KEY                                               `true` when there is a key to call Claude with (prepare)
    REVIEW                                                the answer, as JSON (publish)
    LOG                                                   the file in which Claude Code kept what happened (publish)
    GH_TOKEN                                              reads issues (prepare), writes to the pull request (publish)

Both set the output `verdict`: `none` when there is no key, and otherwise `approve` or `changes`.  An answer that is missing
or that contradicts itself never counts as an approval.
"""
import fnmatch
import json
import os
import re
import subprocess
import sys

FOLDER = '.review'
RULES = ('AGENTS.md', 'CLAUDE.md', 'REVIEW.md')
CLOSES = re.compile(r'\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+#(\d+)\b', re.I)


def pull_request():
    with open(os.environ['GITHUB_EVENT_PATH'], encoding='utf-8') as f:
        event = json.load(f)
    if 'pull_request' not in event:
        sys.exit('This action reviews pull requests: run it on the `pull_request` event.')
    return event['pull_request']


def output(name, value):
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as f:
        f.write('%s=%s\n' % (name, value))


def git(*args):
    done = subprocess.run(['git', *args], capture_output=True)
    return done.stdout.decode('utf-8', 'replace') if done.returncode == 0 else None


def issue(number):
    done = subprocess.run(['gh', 'api', 'repos/%s/issues/%s' % (os.environ['GITHUB_REPOSITORY'], number)], capture_output=True, text=True)
    if done.returncode:
        sys.exit('Issue #%s, which says what the change is for, could not be read: %s' % (number, done.stderr.strip()[:300]))
    found = json.loads(done.stdout)
    return '# %s\n\n%s\n' % (found['title'], found['body'] or '(no description)')


def prepare():
    if os.environ.get('HAS_KEY') != 'true':
        print('::warning title=Not reviewed::There is no key to call Claude with, so nothing was reviewed. '
              'Add the secret CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY.')
        output('verdict', 'none')
        return
    pull = pull_request()
    # GitHub checks out a trial merge: its first parent is the base, its second the head of the pull request
    if (git('rev-parse', '-q', '--verify', 'HEAD^2') or '').strip() != pull['head']['sha']:
        sys.exit('The checkout is not the trial merge of %s. Use actions/checkout with `fetch-depth: 2` and no `ref`. If it '
                 'does, a newer commit came in, and its own run reviews it.' % pull['head']['sha'])
    parts = {'pull-request.md': '# %s\n\n%s\n' % (pull['title'], pull['body'] or '(no description)'),
             'changes.diff': git('diff', '--no-ext-diff', '--no-color', '--unified=20', 'HEAD^1', 'HEAD')}
    if not parts['changes.diff']:
        sys.exit('The pull request changes nothing, or its changes could not be read.')
    for number in CLOSES.findall(pull['body'] or ''):
        parts['spec/issue-%s.md' % number] = issue(number)
    # from the base, so that a change cannot loosen its own review
    for path in (git('ls-tree', '-r', '-z', '--name-only', 'HEAD^1') or '').split('\0'):
        for folder, wanted in (('rules', os.path.basename(path) in RULES),
                               ('spec', any(fnmatch.fnmatchcase(path, p.strip()) for p in os.environ['SPEC'].splitlines() if p.strip()))):
            if wanted:
                parts['%s/%s' % (folder, path)] = git('show', 'HEAD^1:' + path) or ''
    # Take the rest out of sight, unless it has changes of its own. `git sparse-checkout disable` brings it back
    git('sparse-checkout', 'set', '--no-cone', '!/*')
    left = [f for f in git('ls-files', '-z').split('\0') if f and os.path.lexists(f)]
    if left:
        sys.exit('The reviewer would see more than the change, the spec and the rules: %s.' % ', '.join(left[:5]))
    for name, text in parts.items():
        os.makedirs(os.path.dirname(os.path.join(FOLDER, name)), exist_ok=True)
        with open(os.path.join(FOLDER, name), 'w', encoding='utf-8') as f:
            f.write(text)
    print('Reviewing %d lines of changes.' % parts['changes.diff'].count('\n'))


def quiet(text):
    """Text on one line that notifies nobody: a zero-width space keeps GitHub from reading `@name` as a mention."""
    return ' '.join(text.split()).replace('@', '@\u200b')


def comment(verdict, review):
    lines = ['**Review: %s.** %s' % ('approved' if verdict == 'approve' else 'changes needed', quiet(review['summary']))]
    for severity, title in (('blocking', 'To fix before this can merge'), ('minor', 'Worth a look, but not in the way')):
        found = [f for f in review['findings'] if f['severity'] == severity]
        if found:
            lines += ['', '%s:' % title, '']
            lines += ['- `%s`: %s' % (quiet(f['path']).replace('`', "'") + (':%d' % f['line'] if f['line'] > 0 else ''),
                                      quiet(f['text'])) for f in found]
    return '\n'.join(lines)


def refusal():
    """What Claude Code gave as the reason, if it ended with an error, such as a key that is not valid."""
    try:
        with open(os.environ.get('LOG') or os.devnull, encoding='utf-8') as f:
            last = [m for m in json.load(f) if m['type'] == 'result'][-1]
        return quiet(last['result'])[:300] if last['is_error'] else None
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return None


def publish():
    pull = pull_request()
    try:
        review = json.loads(os.environ.get('REVIEW') or 'null')
        approved = review['verdict'] == 'approve' and not [f for f in review['findings'] if f['severity'] == 'blocking']
        verdict = 'approve' if approved else 'changes'
        text = comment(verdict, review)
    except (ValueError, TypeError, KeyError):
        output('verdict', 'changes')
        sys.exit('::error title=Not reviewed::The review gave no answer that can be used, so this does not count as approved. '
                 'Run the job again once that is solved. The reason: %s' % (refusal() or 'see the log of the step before.'))
    print(text)
    output('verdict', verdict)
    done = subprocess.run(['gh', 'api', 'repos/%s/pulls/%d/reviews' % (os.environ['GITHUB_REPOSITORY'], pull['number']),
                           '-f', 'event=COMMENT', '-f', 'commit_id=' + pull['head']['sha'], '-f', 'body=' + text],
                          capture_output=True, text=True)
    if done.returncode:
        print('::warning::The review could not be posted: ' + done.stderr.strip()[:300])
    if verdict != 'approve':
        sys.exit('Changes are needed before this can merge.')


if __name__ == '__main__':
    {'prepare': prepare, 'publish': publish}[sys.argv[1]]()
