#!/usr/bin/env python3
"""Merge the pull request that this runs on, once every other check on its commit has passed.

    GITHUB_EVENT_PATH, GITHUB_REPOSITORY, GITHUB_RUN_ID   set by GitHub
    GH_TOKEN                                              writes contents and pull requests, reads checks and statuses
    MERGE_METHOD                                          squash, merge or rebase
    MERGE_BY_HAND                                         patterns of files that only a person merges, one on each line
    MERGE_HOLD_LABEL                                      a label that keeps a pull request open
    MERGE_PATIENCE                                        how many seconds to wait for the other checks

Only the commit in the event is ever merged: when a newer one has come in, that one has a run of its own.  A pull request
that is left open is not an error, so the exit status is 0, and the reason is in the log and the summary.
"""
import fnmatch
import json
import os
import subprocess
import time

GOOD = ('success', 'neutral', 'skipped')


class Leave(Exception):
    """A reason to leave the pull request open."""


def github(path, *more):
    done = subprocess.run(['gh', 'api', *more, path], capture_output=True, text=True)
    if done.returncode:
        raise Leave('GitHub did not answer, or refused: %s' % ' '.join(done.stderr.split())[:300])
    return json.loads(done.stdout)


def every(path, key=None):
    """All items of a list that GitHub gives in pages of 100."""
    found, page = [], 1
    while True:
        got = github('%s?per_page=100&page=%d' % (path, page))
        got = got[key] if key else got
        found += got
        if len(got) < 100:
            return found
        page += 1


def objections(repo, number, commit, by_hand, hold):
    """Raise Leave if the pull request should stay open whatever its checks say.  Say whether GitHub knows it can merge."""
    pull = github('repos/%s/pulls/%d' % (repo, number))
    if pull['state'] != 'open' or pull['draft']:
        raise Leave('It is %s.' % ('a draft' if pull['state'] == 'open' else 'already closed'))
    if pull['head']['sha'] != commit:
        raise Leave('A newer commit came in, and its own run decides.')
    if (pull['head']['repo'] or {}).get('full_name') != repo:
        raise Leave('It comes from a fork, so a person merges it.')
    if hold in [label['name'] for label in pull['labels']]:
        raise Leave('It has the label "%s".' % hold)
    if pull['mergeable'] is False:
        raise Leave('It conflicts with %s.' % pull['base']['ref'])
    for f in every('repos/%s/pulls/%d/files' % (repo, number)):
        for name in filter(None, (f['filename'], f.get('previous_filename'))):
            if any(fnmatch.fnmatchcase(name, pattern) for pattern in by_hand):
                raise Leave('It changes %s, so a person merges it.' % name)
    last = {}
    for review in every('repos/%s/pulls/%d/reviews' % (repo, number)):
        if review['state'] in ('APPROVED', 'CHANGES_REQUESTED', 'DISMISSED'):
            last[(review['user'] or {}).get('login')] = review['state']
    if 'CHANGES_REQUESTED' in last.values():
        raise Leave('A reviewer asked for changes.')
    return pull['mergeable'] is True


def waiting_for(repo, commit, run):
    """The names of the checks that are still running.  Raise Leave if one has failed."""
    checks = [c for c in every('repos/%s/commits/%s/check-runs' % (repo, commit), 'check_runs')]
    # This workflow's own jobs do not count, and neither do those of its earlier runs on the same commit
    own = {c['name'] for c in checks if '/actions/runs/%s/' % run in (c['details_url'] or '')}
    latest = {}
    for c in sorted(checks, key=lambda c: c['id']):
        if not (c['app']['slug'] == 'github-actions' and c['name'] in own):
            latest[(c['app']['slug'], c['name'])] = c
    state = {name: c['conclusion'] if c['status'] == 'completed' else 'pending' for (_, name), c in latest.items()}
    for s in github('repos/%s/commits/%s/status' % (repo, commit))['statuses']:
        state[s['context']] = s['state']
    failed = sorted(name for name, s in state.items() if s not in GOOD + ('pending',))
    if failed:
        raise Leave('These checks did not pass: %s.' % ', '.join(failed))
    return sorted(name for name, s in state.items() if s == 'pending')


def merge(repo, number, commit, run, method, by_hand, hold, patience, pause=time.sleep):
    waited, step = 0, 5
    while True:
        known = objections(repo, number, commit, by_hand, hold)
        waiting = waiting_for(repo, commit, run)
        if known and not waiting:
            break
        if waited >= patience:
            raise Leave('Still waiting for %s after %d seconds.' % (', '.join(waiting) or 'GitHub to work out if it can merge', waited))
        step = min(step, patience - waited)
        pause(step)
        waited, step = waited + step, min(step * 2, 30)
    github('repos/%s/pulls/%d/merge' % (repo, number), '-X', 'PUT', '-f', 'sha=' + commit, '-f', 'merge_method=' + method)


def main():
    with open(os.environ['GITHUB_EVENT_PATH'], encoding='utf-8') as f:
        pull = json.load(f)['pull_request']
    try:
        merge(os.environ['GITHUB_REPOSITORY'], pull['number'], pull['head']['sha'], os.environ['GITHUB_RUN_ID'],
              os.environ['MERGE_METHOD'], [p.strip() for p in os.environ['MERGE_BY_HAND'].splitlines() if p.strip()], os.environ['MERGE_HOLD_LABEL'],
              float(os.environ['MERGE_PATIENCE']))
        said = 'Merged.'
    except Leave as e:
        said = 'Left open. %s' % e
        print('::notice title=Left open::%s' % e)
    print(said)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f:
            f.write(said + '\n')


if __name__ == '__main__':
    main()
