#!/usr/bin/env python3
"""Review a pull request and merge it from an agent's own session, without a workflow or a key.

    land.py start 12               once the checks have passed: write what a reviewer needs, and nothing else, into one file
    land.py finish 12 ANSWER       post the review, and merge if it approves and nothing else is in the way
    land.py finish 12              only merge, after a review that this posted already

Between the two, an agent that knows nothing of the work reads that file, and writes its answer where the file says.  Where
a workflow reviews first, this only does what that one left undone.  Run it in a clone of the repository.  It needs Python
3.11 or later, git and gh.  See docs/land.md.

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
    'reverts': merge.REVERTS,   # after so many reverts for the same issue the next change needs a person's yes.  0: no limit
    'revert_days': merge.DAYS,  # how long a revert counts
    'person': merge.BY_HAND,    # patterns of files that need a person's yes
    'checks': ['*'],            # the names of the checks that must have passed, `status:name` for a commit status.  Any one has to in any case
    'workflow': 'review-and-merge.yml',  # the workflow that reviews first, if the repository has one
    'level': False,             # whether the branch must hold all of the branch that it goes into
    'spec': [],                 # patterns of files that say what the software must do
    'trusted': [],              # repositories, as owner/name, whose default branch counts as reviewed
    'generated': [],            # patterns of files that a tool writes.  The reviewer gets them without what only a program can read
    'hold_label': 'hold',       # a label that keeps a pull request open
}
# At the end of a review: the verdict, a name for all that was read, and one for the change alone, after this tool also the commit
MARK = '<!-- %s: %s -->'
OURS, THEIRS = 'land', 'claude-review'  # from this tool, and from the action in actions/review

CARE = """
These files decide what runs, what is trusted or how agents work. Say in your summary what the change to them does, and
refuse it if a check gets weaker or somebody gains a right without a reason that you can see: %s
"""

CHANGED = 'The description, an issue, a rule or the branch that it goes into changed after the review, so that it no longer counts. Start again.'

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


def marked(repo, number, whose):
    """The reviews that end with such a mark, the last one first: the words in the mark, and the review.  Anybody can post one."""
    for posted in reversed(merge.every('repos/%s/pulls/%d/reviews' % (repo, number))):
        # its last line, because what comes before it may repeat words of the pull request
        found = re.fullmatch(MARK % (whose, '(.*)'), (posted['body'] or '').rstrip().rsplit('\n', 1)[-1])
        if found:
            yield found[1].split(), posted


def stands(name, refused, parts, commit):
    """Whether a refusal still counts.  `name` is that of the change then, and `refused` the commit.  An older version of the action gives no name."""
    now = review.name_of(parts)
    return name == now or refused == commit and (not name or name.split('-')[0] == now.split('-')[0])


def left_undone(repo, pull, workflow, parts):
    """Raise Leave if the workflow reviews this commit or has approved it, or has refused this change under any commit.

    Return its last run for this commit, or None if it did not run."""
    commit = pull['head']['sha']
    runs = [r for r in merge.every('repos/%s/actions/runs?head_sha=%s' % (repo, commit), 'workflow_runs')
            if workflow and r['path'].split('@')[0].endswith('/' + workflow) and (r['head_repository'] or {}).get('full_name') == repo]
    for run in runs:
        if not run['conclusion']:
            raise Leave('A workflow reviews this now: %s. Come back only if it ends without a review.' % run['html_url'])
    last = max(runs, key=lambda r: r['run_started_at'], default=None)
    for words, posted in marked(repo, pull['number'], THEIRS):
        if (posted['user'] or {}).get('login') != review.BOT or len(words) < 2:
            continue
        verdict, _, *name = words
        if verdict == 'changes' and stands(name[0] if name else '', posted['commit_id'], parts, commit):
            raise Leave('A workflow has refused exactly this: %s. Mend what it found, or say in the description why that is wrong or what is different now.' % posted['html_url'])
        if verdict == 'approve' and last and posted['commit_id'] == commit and posted['submitted_at'] >= last['run_started_at']:
            raise Leave('A workflow has approved this: %s. It merges this too, or says why not: %s' % (posted['html_url'], last['html_url']))
    return last and last['id']


def standing(repo, pull, settings, parts, ends):
    """Raise Leave if the workflow or the state of the branch is in the way.  Return the last run of the workflow."""
    if settings['level'] and ends[0] != ends[1]:
        raise Leave('The branch does not hold all of %s. Bring it up to date first.' % pull['base']['ref'])
    return left_undone(repo, pull, settings['workflow'], parts)


def ready(repo, pull, settings, options, parts, ends):
    """Raise Leave unless the checks have passed on this commit and nothing else is in the way."""
    number, commit, base = pull['number'], pull['head']['sha'], pull['base']['ref']
    run = standing(repo, pull, settings, parts, ends)
    merge.wait(repo, commit, run, {'*', *settings['checks']},
               lambda: merge.in_the_way(repo, number, commit, base, settings['hold_label']), options.wait)
    if options.agreed:
        return
    try:
        merge.objections(repo, number, commit, base, settings['max_lines'] or float('inf'), settings['person'], settings['hold_label'])
        if settings['reverts']:
            merge.pause_after_reverts(repo, pull, settings['reverts'], settings['revert_days'])
    except merge.ForAPerson as e:
        raise Leave('%s Once a person has said yes to that, add --agreed.' % e)


def may_push(repo, login, known={}):
    """Whether a review by them counts.  On a public repository anybody can post one."""
    if login not in known:
        try:
            known[login] = github('repos/%s/collaborators/%s/permission' % (repo, urllib.parse.quote(login)))['permission'] in ('admin', 'write')
        except Leave:
            known[login] = False
    return known[login]


def ours(repo, number):
    """What is in the marks of the reviews that this tool posted, the last one first, and where each review is."""
    for words, posted in marked(repo, number, OURS):
        if len(words) == 4 and may_push(repo, (posted['user'] or {}).get('login') or ''):
            yield (*words, posted['html_url'])


def last_review(repo, number):
    """The verdict, the digest, the commit and the address of the last review that this tool posted, or None."""
    for verdict, digest, _, commit, where in ours(repo, number):
        return verdict, digest, commit, where


def material(repo, pull, settings):
    """What a reviewer reads, a name for exactly that and the branch that it is for, and the commits that it is between.

    These are the newest one of the base, and the one where the branch left it."""
    commit = pull['head']['sha']
    compared = github('repos/%s/compare/%s...%s' % (repo, urllib.parse.quote(pull['base']['ref'], safe=''), commit))
    base, old = compared['base_commit']['sha'], compared['merge_base_commit']['sha']
    git('fetch', '-q', '--no-tags', 'origin', base, old, commit)
    os.environ.update(GITHUB_REPOSITORY=repo, SPEC='\n'.join(settings['spec']), TRUSTED=' '.join(settings['trusted']), GENERATED='\n'.join(settings['generated']))
    parts = review.gather(pull['number'], old, commit, base)
    return parts, hashlib.sha256(json.dumps([pull['base']['ref'], sorted(parts.items())]).encode()).hexdigest()[:16], (base, old)


def not_yet(repo, pull, digest, parts):
    """Raise Leave if exactly this was reviewed here before, or if this change was refused under any commit."""
    for verdict, read, name, commit, where in ours(repo, pull['number']):
        if verdict == 'changes' and stands(name, commit, parts, pull['head']['sha']):
            raise Leave('This was reviewed already, with the verdict `changes`: %s' % where)
        if (verdict, read, commit) == ('approve', digest, pull['head']['sha']):
            raise Leave('This was reviewed already, with the verdict `approve`: %s. To merge it, run: land.py finish %d' % (where, pull['number']))


def start(repo, pull, settings, options):
    parts, digest, ends = material(repo, pull, settings)
    ready(repo, pull, settings, options, parts, ends)
    not_yet(repo, pull, digest, parts)
    parts = review.shown(parts)  # not before: the names above stand for all of the change
    number, commit = pull['number'], pull['head']['sha']
    folder = tempfile.mkdtemp(prefix='land-%d-' % number)
    path, answer = os.path.join(folder, 'review.md'), os.path.join(folder, 'answer.json')
    border = '======== %s ' % os.path.basename(folder)  # nobody can write it into a pull request beforehand
    care = [name for name in git('diff', '--name-only', '--no-renames', '-z', ends[1], commit).split('\0')
            if name and merge.for_a_person(name, merge.BY_HAND + settings['person'])]
    with open(path, 'w', encoding='utf-8') as f:
        f.write(review.brief('in this file, below. Each part starts at a line with `%s` and its name' % border.strip()))
        f.write((CARE % json.dumps(care) if care else '') + ANSWER % (answer, json.dumps(review.ANSWER)))
        for name, text in parts.items():
            f.write('\n%s%s\n%s' % (border, name, text))
    with open(os.path.join(folder, 'about.json'), 'w', encoding='utf-8') as f:
        json.dump({'repo': repo, 'number': number, 'commit': commit, 'digest': digest}, f)
    print('Give an agent that knows nothing of this work the task: Read all of %s and do what it says.\n'
          'Then run: land.py finish %d %s' % (path, number, answer))


def post(repo, pull, path, digest, parts):
    """Put the answer on the pull request.  Raise Leave if it does not approve."""
    try:
        with open(os.path.join(os.path.dirname(path), 'about.json'), encoding='utf-8') as f:
            about = json.load(f)
        with open(path, encoding='utf-8') as f:
            answer = json.load(f)
        found = {f['severity'] for f in answer['findings']}
        if answer['verdict'] not in ('approve', 'changes') or found - {'blocking', 'minor'}:
            raise ValueError('a verdict or a severity that the schema does not know')
        approved = answer['verdict'] == 'approve' and 'blocking' not in found
        text = review.comment('approve' if approved else 'changes', answer)
    except (OSError, ValueError, TypeError, KeyError) as e:
        raise Leave('There is no answer that can be used, so nothing counts as reviewed: %r' % e)
    if (about['repo'], about['number'], about['commit']) != (repo, pull['number'], pull['head']['sha']):
        raise Leave('This is a review of %s in %s#%d, and not of what is there now. Start again.' % (about['commit'][:10], about['repo'], about['number']))
    if about['digest'] != digest:
        raise Leave(CHANGED)
    not_yet(repo, pull, digest, parts)
    mark = MARK % (OURS, ' '.join(['approve' if approved else 'changes', digest, review.name_of(parts), about['commit']]))
    github('repos/%s/pulls/%d/reviews' % (repo, pull['number']), '-f', 'event=COMMENT', '-f', 'commit_id=' + about['commit'],
           '-f', 'body=%s\n\n%s' % (text, mark))
    print(text)


def finish(repo, pull, settings, options):
    number, commit = pull['number'], pull['head']['sha']
    parts, digest, ends = material(repo, pull, settings)
    if options.answer:
        post(repo, pull, options.answer, digest, parts)
    verdict, read, reviewed, where = last_review(repo, number) or (None,) * 4
    if reviewed != commit:
        raise Leave('No review of %s is posted.' % commit[:10])
    if read != digest:
        raise Leave(CHANGED)
    if verdict != 'approve':
        raise Leave('The review asked for changes: %s' % where)
    ready(repo, pull, settings, options, parts, ends)
    parts, again, ends = material(repo, pull, settings)  # because that may have waited
    if again != digest:
        raise Leave(CHANGED)
    standing(repo, pull, settings, parts, ends)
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
        git('fetch', '-q', '--no-tags', 'origin', 'refs/heads/' + pull['base']['ref'])  # and not a tag of that name
        settings = read_settings(options.settings, about, git('rev-parse', 'FETCH_HEAD').strip())
        (start if options.step == 'start' else finish)(repo, pull, settings, options)
    except (Leave, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
