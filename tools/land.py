#!/usr/bin/env python3
"""Review a pull request and merge it from an agent's own session, without a workflow or a key.

    land.py start 12               once the checks have passed: write what a reviewer needs, and nothing else, into one file
    land.py finish 12 ANSWER       post the review, and merge if it approves and nothing else is in the way
    land.py finish 12              only merge, after a review that is posted already

Between the two, an agent that knows nothing of the work reads that file, and writes its answer where the file says.  Run
this in a clone of the repository.  It needs Python 3.11 or later, git and gh.  See docs/land.md.

    --settings FILE    your organization's settings.  Those in .github/land.toml on the base branch come first
    --wait SECONDS     how long to wait for the checks (20)
    --message FILE     the commit message, title first, instead of GitHub's own
    --agreed           a person has agreed to what this leaves to a person: the size, the files or the reverts

It exits with 1 and says why if the pull request stays open.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import tomllib
import urllib.parse

for action in ('merge', 'review'):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', 'actions', action))
import merge  # noqa: E402
import review  # noqa: E402
from merge import Leave, github  # noqa: E402

DEFAULTS = {
    'method': '',               # squash, merge or rebase.  Without this, the only one that the repository allows
    'max_lines': 0,             # a larger change needs a person's yes.  0: no limit
    'reverts': 0,               # after so many reverts for the same issue the next change needs a person's yes.  0: no limit
    'revert_days': 90,          # how long a revert counts
    'person': merge.BY_HAND,    # patterns of files that need a person's yes
    'checks': ['*'],            # the names of the checks that must have run, `status:name` for a commit status.  `*`: any check
    'level': False,             # whether the branch must hold all of the branch that it goes into
    'spec': [],                 # patterns of files that say what the software must do
    'trusted': [],              # repositories, as owner/name, whose default branch counts as reviewed
    'hold_label': 'hold',       # a label that keeps a pull request open
}
MARK = '<!-- land: %s %s %s -->'  # the verdict, the commit, and what it was read with

CARE = """
These files decide what runs, what is trusted or how agents work. Say in your summary what the change to them does, and
refuse it if a check gets weaker or somebody gains a right without a reason that you can see: %s
"""

ANSWER = """
Write your answer to %s, as JSON that fits the schema below. Use nothing but this file, run nothing, and change nothing
else. Then say only "done" to whoever asked you.

%s
"""


def git(*args):
    said = review.git(*args)
    if said is None:
        raise Leave('git %s failed here.' % ' '.join(args))
    return said


def read_settings(path, about, base):
    """The settings in the file, and over them those of the repository, as they are on the base branch."""
    own = review.git('show', base + ':.github/land.toml')
    try:
        with open(path or os.devnull, encoding='utf-8') as f:
            found = {**tomllib.loads(f.read()), **tomllib.loads(own or '')}
    except (OSError, ValueError) as e:
        raise Leave('The settings cannot be read: %s' % e)
    wrong = [k for k, v in found.items() if type(v) is not type(DEFAULTS.get(k))]
    if wrong:
        raise Leave('These settings are unknown or of the wrong kind: %s.' % ', '.join(wrong))
    allowed = [method for method in merge.METHODS if about.get({'merge': 'allow_merge_commit'}.get(method, 'allow_%s_merge' % method))]
    settings = {**DEFAULTS, 'method': allowed[0] if len(allowed) == 1 else '', **found}
    if settings['method'] not in merge.METHODS:
        raise Leave('Set `method` to one of these: %s.' % ', '.join(merge.METHODS))
    return settings


def ready(repo, pull, settings, options):
    """Raise Leave unless the checks have passed on this commit and nothing else is in the way.  Return the commits that it is between.

    These are the newest one of the base, and the one where the branch left it."""
    number, commit, base = pull['number'], pull['head']['sha'], pull['base']['ref']
    compared = github('repos/%s/compare/%s...%s' % (repo, urllib.parse.quote(base, safe=''), commit))
    newest, old = compared['base_commit']['sha'], compared['merge_base_commit']['sha']
    if settings['level'] and newest != old:
        raise Leave('The branch does not hold all of %s. Bring it up to date first.' % base)
    if '*' in settings['checks'] and not github('repos/%s/commits/%s/check-runs?per_page=1' % (repo, commit))['total_count']:
        raise Leave('No check ran on %s.' % commit[:10])
    merge.wait(repo, commit, None, set(settings['checks']) - {'*'},
               lambda: merge.in_the_way(repo, number, commit, base, settings['hold_label']), options.wait)
    if options.agreed:
        return newest, old
    try:
        merge.objections(repo, number, commit, base, settings['max_lines'] or float('inf'), settings['person'], settings['hold_label'])
        if settings['reverts']:
            merge.pause_after_reverts(repo, pull, settings['reverts'], settings['revert_days'])
    except Leave as e:
        raise Leave('%s Once a person has said yes to that, add --agreed.' % e)
    return newest, old


def may_push(repo, login, known={}):
    """Whether a review by them counts.  On a public repository anybody can post one."""
    if login not in known:
        try:
            known[login] = github('repos/%s/collaborators/%s/permission' % (repo, urllib.parse.quote(login)))['permission'] in ('admin', 'write')
        except Leave:
            known[login] = False
    return known[login]


def last_review(repo, number):
    """The verdict, the commit, the digest and the address of the last review that this tool posted, or None."""
    for posted in reversed(merge.every('repos/%s/pulls/%d/reviews' % (repo, number))):
        # its last line, because what comes before it may repeat words of the pull request
        mark = re.fullmatch(re.escape(MARK).replace('%s', '(.*)'), (posted['body'] or '').rstrip().rsplit('\n', 1)[-1])
        if mark and may_push(repo, (posted['user'] or {}).get('login') or ''):
            return (*mark.groups(), posted['html_url'])


def start(repo, pull, settings, options):
    base, old = ready(repo, pull, settings, options)
    number, commit = pull['number'], pull['head']['sha']
    git('fetch', '-q', '--no-tags', 'origin', base, old, commit)
    os.environ.update(GITHUB_REPOSITORY=repo, SPEC='\n'.join(settings['spec']), TRUSTED=' '.join(settings['trusted']))
    parts = review.gather(number, old, commit, base)
    digest = hashlib.sha256(json.dumps(sorted(parts.items())).encode()).hexdigest()[:16]
    before = last_review(repo, number)
    if before and before[1:3] == (commit, digest):
        raise Leave('This was reviewed already, with the verdict `%s`: %s' % (before[0], before[3]))
    folder = tempfile.mkdtemp(prefix='land-%d-' % number)
    path, answer = os.path.join(folder, 'review.md'), os.path.join(folder, 'answer.json')
    border = '======== %s ' % os.path.basename(folder)  # nobody can write it into a pull request beforehand
    care = [name for name in git('diff', '--name-only', '-z', old, commit).split('\0')
            if name and merge.for_a_person(name, merge.BY_HAND + settings['person'])]
    with open(path, 'w', encoding='utf-8') as f:
        f.write(review.brief('in this file, below. Each part starts at a line with `%s` and its name' % border.strip()))
        f.write((CARE % ', '.join(care) if care else '') + ANSWER % (answer, json.dumps(review.ANSWER)))
        for name, text in parts.items():
            f.write('\n%s%s\n%s' % (border, name, text))
    with open(os.path.join(folder, 'about.json'), 'w', encoding='utf-8') as f:
        json.dump({'repo': repo, 'number': number, 'commit': commit, 'digest': digest}, f)
    print('Give an agent that knows nothing of this work the task: Read all of %s and do what it says.\n'
          'Then run: land.py finish %d %s' % (path, number, answer))


def post(repo, pull, path):
    """Put the answer on the pull request.  Raise Leave if it does not approve."""
    try:
        with open(os.path.join(os.path.dirname(path), 'about.json'), encoding='utf-8') as f:
            about = json.load(f)
        with open(path, encoding='utf-8') as f:
            answer = json.load(f)
        approved = answer['verdict'] == 'approve' and not [f for f in answer['findings'] if f['severity'] == 'blocking']
        text = review.comment('approve' if approved else 'changes', answer)
    except (OSError, ValueError, TypeError, KeyError) as e:
        raise Leave('There is no answer that can be used, so nothing counts as reviewed: %r' % e)
    if (about['repo'], about['number'], about['commit']) != (repo, pull['number'], pull['head']['sha']):
        raise Leave('This is a review of %s in %s#%d, and not of what is there now. Start again.' % (about['commit'][:10], about['repo'], about['number']))
    mark = MARK % ('approve' if approved else 'changes', about['commit'], about['digest'])
    github('repos/%s/pulls/%d/reviews' % (repo, pull['number']), '-f', 'event=COMMENT', '-f', 'commit_id=' + about['commit'],
           '-f', 'body=%s\n\n%s' % (text, mark))
    print(text)


def finish(repo, pull, settings, options):
    number, commit = pull['number'], pull['head']['sha']
    if options.answer:
        post(repo, pull, options.answer)
    verdict, reviewed, _, where = last_review(repo, number) or (None,) * 4
    if reviewed != commit:
        raise Leave('No review of %s is posted.' % commit[:10])
    if verdict != 'approve':
        raise Leave('The review asked for changes: %s' % where)
    ready(repo, pull, settings, options)
    message = []
    if options.message:
        with open(options.message, encoding='utf-8') as f:
            title, _, text = f.read().strip().partition('\n')
        message = ['-f', 'commit_title=' + title, '-f', 'commit_message=' + text.strip()]
    done = github('repos/%s/pulls/%d/merge' % (repo, number), '-X', 'PUT', '-f', 'sha=' + commit, '-f', 'merge_method=' + settings['method'], *message)
    print('Merged as %s.' % done['sha'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('step', choices=['start', 'finish'])
    parser.add_argument('number', type=int)
    parser.add_argument('answer', nargs='?')
    parser.add_argument('--settings')
    parser.add_argument('--wait', type=float, default=20)
    parser.add_argument('--message')
    parser.add_argument('--agreed', action='store_true')
    options = parser.parse_args(argv)
    try:
        url = re.sub(r'(\.git)?/*$', '', git('config', '--get', 'remote.origin.url').strip())
        about = github('repos/' + '/'.join(re.split('[/:]', url)[-2:]))
        repo = about['full_name']
        pull = github('repos/%s/pulls/%d' % (repo, options.number))
        git('fetch', '-q', '--no-tags', 'origin', pull['base']['ref'])
        settings = read_settings(options.settings, about, git('rev-parse', 'FETCH_HEAD').strip())
        (start if options.step == 'start' else finish)(repo, pull, settings, options)
    except (Leave, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
