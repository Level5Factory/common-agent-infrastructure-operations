#!/usr/bin/env python3
"""Tell somebody when a push changes the default branch without a pull request, or replaces its history.

Rulesets and branch protection stop such a push.  Not every repository has them, and there this action is the next best
thing: run on each push to the default branch, it opens an issue about what it saw.

    GITHUB_EVENT_PATH, GITHUB_REPOSITORY   set by GitHub
    GH_TOKEN                               reads pull requests and writes issues
    GUARD_NOTE                             a text to end the issue with
    GUARD_PATIENCE                         how many seconds to give GitHub to connect a commit to its pull request (60)

The very first push to a repository is not reported.  Neither is a push that GitHub gives no answer about: the log says so.
The exit status is always 0, because the push has happened and failing would only hide the jobs that follow.
"""
import json
import os
import subprocess
import time


class NoAnswer(Exception):
    pass


def github(path, **fields):
    """Read `path`, or write `fields` to it."""
    command = ['gh', 'api', path]
    for key, value in fields.items():
        command += ['-f', '%s=%s' % (key, value)]
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode:
        raise NoAnswer(done.stderr.strip()[:300])
    return json.loads(done.stdout)


def code(text):
    """Somebody else's text as inline code on one line, so that it formats nothing and notifies nobody."""
    return '`%s`' % ' '.join(text.replace('`', "'").split())[:100]


def pull_request_for(repo, branch, commit, patience, pause=time.sleep):
    """The number of the merged pull request that put `commit` on `branch`, or None if it had none.

    GitHub makes the connection some seconds after a merge, so "none" is believed only when it is still the answer after
    `patience` seconds.  The pauses double: 5, 10, 20 and so on."""
    waited, step = 0, 5
    while True:
        for pull in github('repos/%s/commits/%s/pulls' % (repo, commit)):
            if pull['merged_at'] and pull['base']['ref'] == branch:
                return pull['number']
        if waited >= patience:
            return None
        step = min(step, patience - waited)
        pause(step)
        waited, step = waited + step, step * 2


def look(event, repo, patience):
    """[(a short name, a sentence)] for each thing in the push that somebody should know about."""
    branch = event['repository']['default_branch']
    old, new = event['before'], event['after']
    nothing = '0' * len(new)
    if event['ref'] != 'refs/heads/' + branch or nothing in (old, new):
        return []
    seen = []
    if event['forced']:
        seen.append(('history replaced', 'A forced push moved `%s` from %s to %s. Commits may have been lost.' % (branch, old, new)))
    if event['commits']:
        try:
            if pull_request_for(repo, branch, new, patience) is None:
                subject = event['commits'][-1]['message'].partition('\n')[0]
                seen.append(('no pull request', 'No merged pull request accounts for %s, %s. The push held %d commit(s).'
                             % (new, code(subject), len(event['commits']))))
        except NoAnswer as e:
            print('GitHub did not say where %s came from, so that is left out: %s' % (new, e))
    return seen


def main():
    repo = os.environ['GITHUB_REPOSITORY']
    with open(os.environ['GITHUB_EVENT_PATH'], encoding='utf-8') as f:
        event = json.load(f)
    seen = look(event, repo, float(os.environ.get('GUARD_PATIENCE') or 60))
    if not seen:
        print('Nothing to report.')
        return
    title = 'Unexpected push to %s: %s' % (event['repository']['default_branch'], ' and '.join(name for name, _ in seen))
    parts = [sentence for _, sentence in seen]
    parts.append('The push was made by %s. If it was meant, close this issue. If not, undo it in a pull request.'
                 % code(event['pusher']['name']))
    parts.append(os.environ.get('GUARD_NOTE', '').strip())
    body = '\n\n'.join(filter(None, parts))
    print(title + '\n\n' + body)
    try:
        print('Opened issue #%s.' % github('repos/%s/issues' % repo, title=title, body=body)['number'])
    except NoAnswer as e:
        print('The issue could not be opened: %s' % e)


if __name__ == '__main__':
    main()
