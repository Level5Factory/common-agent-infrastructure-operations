#!/usr/bin/env python3
"""The two ends of a review by Claude: lay out what it reads, and publish what it answers.

    review.py prepare    writes .review/ for the reviewer: the description, the changes and the repository's own rules
    review.py publish    posts the answer on the pull request, and fails if the change should not merge

    GITHUB_EVENT_PATH, GITHUB_REPOSITORY, GITHUB_OUTPUT   set by GitHub
    HAS_KEY                                               `true` when there is a key to call Claude with (prepare)
    REVIEW                                                the answer, as JSON (publish)
    GH_TOKEN                                              writes to the pull request (publish)

Both set the output `verdict`: `none` when there is no key, and otherwise `approve` or `changes`.  An answer that is missing
or that contradicts itself never counts as an approval.
"""
import json
import os
import shutil
import subprocess
import sys

FOLDER = '.review'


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
    # the pull request may bring a folder of this name, with rules of its own in it
    if os.path.islink(FOLDER) or os.path.isfile(FOLDER):
        os.remove(FOLDER)
    shutil.rmtree(FOLDER, ignore_errors=True)
    os.makedirs(FOLDER)
    parts = {'pull-request.md': '# %s\n\n%s\n' % (pull['title'], pull['body'] or '(no description)'),
             'changes.diff': git('diff', '--no-ext-diff', '--no-color', 'HEAD^1', 'HEAD'),
             'rules.md': git('show', 'HEAD^1:REVIEW.md')}  # from the base, so that a change cannot loosen its own review
    if not parts['changes.diff']:
        sys.exit('The pull request changes nothing, or its changes could not be read.')
    for name, text in parts.items():
        if text is not None:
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


def publish():
    pull = pull_request()
    try:
        review = json.loads(os.environ.get('REVIEW') or 'null')
        approved = review['verdict'] == 'approve' and not [f for f in review['findings'] if f['severity'] == 'blocking']
        verdict = 'approve' if approved else 'changes'
        text = comment(verdict, review)
    except (ValueError, TypeError, KeyError):
        output('verdict', 'changes')
        sys.exit('The review gave no answer that can be used, so this does not count as approved. Run the job again.')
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
