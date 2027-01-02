#!/usr/bin/env python3
"""Review a pull request and merge it from an agent's own session, without a workflow or a key.

    land.py start 12               once the checks have passed: write what a reviewer needs, and nothing else, into one file
    land.py finish 12 ANSWER       post the review, and merge if it approves and nothing else is in the way
    land.py finish 12              only merge, after a review that this or the workflow posted already

Between the two, an agent that knows nothing of the work reads that file, and writes its answer where the file says.  Where
a workflow reviews first, this only does what that one left undone.  Run it in a clone of the repository.  It needs Python
3.11 or later, git and gh.  See docs/land.md.

    --settings FILE    your organization's settings.  Those in .github/land.toml on the base branch come first
    --wait SECONDS     how long to wait for the checks (20)
    --message FILE     the commit message, title first, instead of GitHub's own
    --agreed CODE      a person has said yes to exactly the reasons that this gave together with that code
    --where TEXT       where that yes is and whose it is, for `finish`, which posts it.  Where all can read it, name a role and no person

It exits with 1 and says why if the pull request stays open.
"""
import argparse
import functools
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse

for near in (('actions', 'merge'), ('actions', 'review'), ('hosts',), ('tools',)):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', *near))
import leaks  # noqa: E402
import merge  # noqa: E402
import review  # noqa: E402
from hosting import Missing, ask, every  # noqa: E402
from merge import Leave  # noqa: E402

DEFAULTS = {
    'method': '',               # squash, merge or rebase.  Without this, the only one that the repository allows
    'max_lines': 0,             # a larger change needs a person's yes.  0: no limit
    'reverts': 2,               # after so many reverts for the same issue the next change needs a person's yes.  0: no limit
    'revert_days': 90,          # how long a revert counts
    'person': ['default'],      # patterns of files that need a person's yes.  `default`: the usual ones, BY_HAND in merge.py
    'checks': ['*'],            # the names of the checks that must have passed, `status:name` for a commit status.  Any one has to in any case
    'workflow': 'review-and-merge.yml',  # the workflow that reviews first, if the repository has one
    'level': False,             # whether the branch must hold all of the branch that it goes into
    'spec': [],                 # patterns of files that say what the software must do
    'rules': [],                # patterns of files with rules for agents, besides every AGENTS.md, CLAUDE.md and REVIEW.md
    'trusted': [],              # repositories, as owner/name, whose default branch counts as reviewed
    'generated': [],            # patterns of files that a tool writes.  The reviewer gets them without what only a program can read
    'light': [],                # patterns of files that are easy to review: for a change to only these a small model is enough
    'rounds': 3,                # from which review on that asks for changes it also says to change the method.  0: never
    'hold_label': ['hold'],     # labels that keep a pull request open
    'before': [],               # commands that must succeed before a review and before the merge.  {branch}, {commit} and {number} stand for the pull request's
}
# At the end of a review: the verdict, a name for all that was read, and one for the change alone, after this tool also the commit
OURS = review.LAND  # the mark of the reviews from this tool, as review.MARK is that of the action in actions/review

CHANGED = 'The description, an issue, a rule, a setting or the branch that it goes into changed after the review, so that it no longer counts. Start again.'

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
            found, own = tomllib.loads(f.read()), tomllib.loads(own or '')
    except (OSError, ValueError) as e:
        raise Leave('The settings cannot be read: %s' % e)
    for part in found, own:
        if isinstance(part.get('hold_label'), str):  # a single one needs no brackets
            part['hold_label'] = [part['hold_label']]
    wrong = [k for part in (found, own) for k, v in part.items() if type(v) is not type(DEFAULTS.get(k))]
    if wrong:
        raise Leave('These settings are unknown or of the wrong kind: %s.' % ', '.join(wrong))
    if 'organization' in map(str.lower, found.get('person', [])):
        raise Leave('Under `person`, `organization` stands for the list in %s, so it cannot be used there. `default` stands for the usual files.' % path)
    settings = {**DEFAULTS, **found, **own}
    if 'person' in own:
        usual = found.get('person', DEFAULTS['person'])
        settings['person'] = [p for one in own['person'] for p in (usual if one.lower() == 'organization' else [one])]
    settings['method'] = merge.way(about, settings['method'])
    settings['person'] = merge.patterns(settings['person'])
    return settings


def reviews(repo, number):
    return every('repos/%s/pulls/%d/reviews' % (repo, number))


def stands(name, refused, parts, commit):
    """Whether a refusal still counts.  `name` is that of the change then, and `refused` the commit.  An older version of the action gives no name."""
    now = review.name_of(parts)
    return name == now or refused == commit and (not name or name.split('-')[0] == now.split('-')[0])


def left_undone(repo, pull, workflow, parts):
    """Raise Leave if the workflow reviews this commit now, or has refused this change under any commit.

    Return its last run for this commit, and the address of the review if that run approved.  Each is None if there is none."""
    commit = pull['head']['sha']
    runs = [r for r in every('repos/%s/actions/runs?head_sha=%s' % (repo, commit), 'workflow_runs')
            if workflow and r['path'].split('@')[0].endswith('/' + workflow) and (r['head_repository'] or {}).get('full_name') == repo]
    for run in runs:
        if not run['conclusion']:
            raise Leave('A workflow reviews this now: %s. Come back only if it ends without a review.' % run['html_url'])
    last, approved = max(runs, key=lambda r: r['run_started_at'], default=None), None
    for words, posted in review.marked(reviews(repo, pull['number']), review.MARKS):
        if (posted['user'] or {}).get('login') != review.BOT or len(words) < 2:
            continue
        verdict, _, *names = words
        hidden = names[-1:] == [review.HIDDEN]
        names = names[:-1] if hidden else names
        if verdict == 'changes' and not hidden and stands(names[0] if names else '', posted['commit_id'], parts, commit):
            raise Leave('A workflow has refused exactly this: %s. Mend what it found, or say in the description why that is wrong or what is different now.' % posted['html_url'])
        # another description or other rules need another review, and an older version of the action does not say what it read
        read = names == [review.name_of(parts), review.held_to(parts, pull['base']['ref'])]
        if verdict == 'approve' and read and last and posted['commit_id'] == commit and posted['submitted_at'] >= last['run_started_at']:
            approved = approved or posted['html_url']
    return last and last['id'], approved


def standing(repo, pull, settings, parts, ends):
    """Raise Leave if the workflow or the state of the branch is in the way.  Return what `left_undone` does."""
    if settings['level'] and ends[0] != ends[1]:
        raise Leave('The branch does not hold all of %s. Bring it up to date first.' % pull['base']['ref'])
    return left_undone(repo, pull, settings['workflow'], parts)


def counts(repo, pull, parts, digest, approved):
    """Raise Leave unless this very commit was approved, by the workflow at `approved` or here, and no review here refused the change."""
    commit = pull['head']['sha']
    said = list(ours(repo, reviews(repo, pull['number'])))
    for verdict, _, name, reviewed, posted in said:
        if verdict == 'changes' and stands(name, reviewed, parts, commit):
            raise Leave('The review asked for changes: %s' % posted['html_url'])
    if approved:
        return
    verdict, read, _, reviewed, _ = said[0] if said else (None,) * 5
    if reviewed != commit:
        raise Leave('No review of %s is posted.' % commit[:10])
    if read != digest or verdict != 'approve':
        raise Leave(CHANGED)


def held(repo, commit, run, approved):
    """Why the workflow left this commit to a person in that run: it has limits of its own.  They hold too if its approval does not count any more."""
    notes = [note for check in every('repos/%s/commits/%s/check-runs' % (repo, commit), 'check_runs')
             if '/runs/%d/' % run in (check['details_url'] or '')
             for note in every('repos/%s/check-runs/%d/annotations' % (repo, check['id']))]
    why = [note['message'] for note in notes if note['title'] == 'Left open']
    if not why and (not approved or any(note['title'] == 'Not merged' for note in notes)):  # GitHub did not let it
        return []
    return ['The workflow left it open: %s If that is no longer so, run its job again instead.' % (' '.join(why) or 'It did not say why.')]


def asked(pull, commands):
    """Raise Leave unless each command of the settings succeeds.  It gets its words one by one and no shell.

    Somebody else chose the name of the branch.  So a command only gets a plain one, as a word of its own and not as a part of a script."""
    for command in commands:
        known = {'{branch}': pull['head']['ref'], '{commit}': pull['head']['sha'], '{number}': str(pull['number'])}
        try:
            words = shlex.split(command)
            for sign in {'&&', '||', '|'}.intersection(words):
                raise ValueError('no shell reads the sign %s. Put it in a script' % sign)
            if any('{branch}' in word and not re.fullmatch(r'(--[a-z-]+=)?\{branch\}', word) for word in words):
                raise ValueError('{branch} has to be a word of its own. A script gets it so: sh -c \'... "$1"\' - {branch}')
            if '{branch}' in command and not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_./+#@-]*', known['{branch}']):
                raise ValueError('the name of the branch has other signs than letters, digits and _ . / + # @ -, so no command is told it')
            words = [re.sub(r'\{(?:branch|commit|number)\}', lambda m: known[m[0]], word) for word in words]
            done = subprocess.run(words, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
        except (OSError, ValueError, TypeError, AttributeError, IndexError, subprocess.SubprocessError) as e:  # it gave no answer, and that is not a yes
            raise Leave('`%s` could not be asked: %s' % (command, e))
        if done.returncode:
            raise Leave('`%s` says no: %s' % (command, done.stdout.decode(errors='replace').strip()[-1000:] or 'it gave no reason'))


def ready(repo, pull, settings, options, parts, digest, ends):
    """Raise Leave unless the checks have passed on this commit and nothing else is in the way.  Return what a person said yes to."""
    number, commit, base = pull['number'], pull['head']['sha'], pull['base']['ref']
    run, approved = standing(repo, pull, settings, parts, ends)
    if options.step == 'finish':
        counts(repo, pull, parts, digest, approved)
    elif approved:
        raise Leave('A workflow has approved this: %s. If it leaves it open, merge it with: land.py finish %d' % (approved, number))
    merge.wait(repo, commit, run, {'*', *settings['checks']},
               lambda: merge.in_the_way(repo, number, commit, base, settings['hold_label']), options.wait)
    asked(pull, settings['before'])
    why = held(repo, commit, run, approved) if run else []
    try:
        merge.objections(repo, number, commit, base, settings['max_lines'] or float('inf'), settings['person'], settings['hold_label'])
    except merge.ForAPerson as e:
        why.append(str(e))
    try:
        if settings['reverts']:
            merge.pause_after_reverts(repo, pull, settings['reverts'], settings['revert_days'])
    except merge.ForAPerson as e:
        why.append(str(e))
    code = hashlib.sha256(json.dumps([repo, number, why]).encode()).hexdigest()[:8]
    if why and options.agreed != code:
        raise Leave('%s Once a person has said yes to exactly that, add this, and for `finish` also --where, which says where that yes can be found: --agreed %s' % (' '.join(why), code))
    if why and options.step == 'finish' and not options.where.strip():
        raise Leave('Say with --where whose yes that is and where it can be found. It is posted, so name no person if everybody can read it.')
    return why


def may_push(repo, login, known={}):
    """Whether a review by them counts.  On a public repository anybody can post one."""
    if login not in known:
        try:
            known[login] = ask('repos/%s/collaborators/%s/permission' % (repo, urllib.parse.quote(login)))['permission'] in ('admin', 'write')
        except Missing:
            known[login] = False
    return known[login]


def ours(repo, posted):
    """What is in the marks of those reviews that this tool posted, the last one first, and the review."""
    for words, one in review.marked(posted, OURS):
        if len(words) == 4 and may_push(repo, (one['user'] or {}).get('login') or ''):
            yield (*words, one)


def material(repo, pull, settings):
    """What a reviewer reads, a name for exactly that and the branch that it is for, and the commits that it is between.

    These are the newest one of the base, and the one where the branch left it."""
    commit = pull['head']['sha']
    compared = ask('repos/%s/compare/%s...%s' % (repo, urllib.parse.quote(pull['base']['ref'], safe=''), commit))
    base, old = compared['base_commit']['sha'], compared['merge_base_commit']['sha']
    git('fetch', '-q', '--no-tags', 'origin', base, old, commit)
    os.environ.update(GITHUB_REPOSITORY=repo, SPEC='\n'.join(settings['spec']), MORE_RULES='\n'.join(settings['rules']),
                      TRUSTED=' '.join(settings['trusted']), GENERATED='\n'.join(settings['generated']), LIGHT='\n'.join(settings['light']))
    parts = review.gather(pull['number'], old, commit, base, settings['person'])
    everything = [pull['base']['ref'], sorted(parts.items()), sorted(review.shown(parts).items())]
    return parts, hashlib.sha256(json.dumps(everything).encode()).hexdigest()[:16], (base, old)


def not_yet(repo, pull, digest, parts):
    """Raise Leave if exactly this was reviewed here before, or if this change was refused under any commit."""
    for i, (verdict, read, name, commit, posted) in enumerate(ours(repo, reviews(repo, pull['number']))):
        where = posted['html_url']
        if verdict == 'changes' and stands(name, commit, parts, pull['head']['sha']):
            raise Leave('This was reviewed already, with the verdict `changes`: %s' % where)
        if i == 0 and (verdict, read, commit) == ('approve', digest, pull['head']['sha']):  # the last one, by which `finish` goes
            raise Leave('This was reviewed already, with the verdict `approve`: %s. To merge it, run: land.py finish %d' % (where, pull['number']))


def start(repo, pull, settings, options):
    parts, digest, ends = material(repo, pull, settings)
    ready(repo, pull, settings, options, parts, digest, ends)
    not_yet(repo, pull, digest, parts)
    said = reviews(repo, pull['number'])
    refused = [posted for verdict, *_, posted in ours(repo, said) if verdict == 'changes'] + [posted for _, posted in review.refusals(said)]
    on = {'LIGHT': ', on a small and cheap model,', 'CAREFUL': ', on the strongest model that you have,'}
    model = on.get(review.weight(parts, review.changed(ends[1], pull['head']['sha'])), '')
    parts = {**review.shown(parts), **review.earlier(refused)}  # not before: a refusal stands for all of the change
    number, commit = pull['number'], pull['head']['sha']
    folder = tempfile.mkdtemp(prefix='land-%d-' % number)
    path, answer = os.path.join(folder, 'review.md'), os.path.join(folder, 'answer.json')
    border = '======== %s ' % os.path.basename(folder)  # nobody can write it into a pull request beforehand
    with open(path, 'w', encoding='utf-8') as f:
        f.write(review.brief('in this file, below. Each part starts at a line with `%s` and its name' % border.strip()))
        f.write(ANSWER % (answer, json.dumps(review.ANSWER)))
        for name, text in parts.items():
            f.write('\n%s%s\n%s' % (border, name, text))
    with open(os.path.join(folder, 'about.json'), 'w', encoding='utf-8') as f:
        json.dump({'repo': repo, 'number': number, 'commit': commit, 'digest': digest}, f)
    spec = re.findall(r'^spec/issue-(\d+)\.md$', '\n'.join(parts), re.M)
    if spec:
        print('By the description, this closes %s. So the reviewer holds the change to that.' % ', '.join('#' + n for n in spec))
    print('Give an agent that knows nothing of this work%s the task: Read all of %s and do what it says.\n'
          'Then run: land.py finish %d %s' % (model, path, number, answer))


@functools.lru_cache(None)
def say(text):
    """Once in a run."""
    print(text, file=sys.stderr)


def unfit(text, private):
    """What keeps a text out of the repository, unless that is private.  It is said only here: a session is private, and the pull request is not."""
    if private:
        return []
    try:
        known = leaks.lists([], needed=False)
        if not known:
            say('No list of private terms is set up here, so what goes out is only searched for keys and tokens. See docs/leaks.md.')
        return leaks.unfit(text, known)
    except Exception as e:  # whatever it is, nothing goes out unchecked
        return ['it could not be checked: %s' % e]


def post(repo, pull, path, digest, parts, private, rounds):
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
    late = '' if approved else review.method(reviews(repo, pull['number']), rounds)
    print(text + late)
    why = unfit(text, private)
    if why:
        print('Only the verdict is posted, because of this: %s' % '; '.join(why))
        text = review.comment('approve' if approved else 'changes', None)
    text += late
    mark = '<!-- %s: %s -->' % (OURS, ' '.join(['approve' if approved else 'changes', digest, review.name_of(parts), about['commit']]))
    ask('repos/%s/pulls/%d/reviews' % (repo, pull['number']), event='COMMENT', commit_id=about['commit'],
        body='%s\n\n_Reviewed by an AI agent._\n\n%s' % (text, mark))


def finish(repo, pull, settings, options, private):
    number, commit, message, whole = pull['number'], pull['head']['sha'], {}, ''
    if options.message:
        with open(options.message, encoding='utf-8') as f:
            whole = f.read()
        title, _, text = whole.strip().partition('\n')
        message = {'commit_title': title, 'commit_message': text.strip()}
    for what, text in (('commit message', whole), ('text of --where', options.where)):
        why = unfit(text, private) if text else []
        if why:
            raise Leave('The %s would become public, and may not: %s' % (what, '; '.join(why)))
    parts, digest, ends = material(repo, pull, settings)
    if options.answer:
        post(repo, pull, options.answer, digest, parts, private, settings['rounds'])
    agreed = ready(repo, pull, settings, options, parts, digest, ends)
    parts, again, ends = material(repo, pull, settings)  # because that may have waited
    if again != digest:
        raise Leave(CHANGED)
    counts(repo, pull, parts, digest, standing(repo, pull, settings, parts, ends)[1])
    if agreed:
        said = 'A person has said yes to this: %s\n\nWhere, as the agent that merges it says: %s' % tuple(map(review.quiet, (' '.join(agreed), options.where)))
        # it is there already if the merge itself failed the last time
        if not any(posted['commit_id'] == commit and ' '.join((posted['body'] or '').split()) == ' '.join(said.split()) for posted in reviews(repo, number)):
            ask('repos/%s/pulls/%d/reviews' % (repo, number), event='COMMENT', commit_id=commit, body=said)
    done = ask('repos/%s/pulls/%d/merge' % (repo, number), 'PUT', sha=commit, merge_method=settings['method'], **message)
    print('Merged as %s.' % done['sha'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('step', choices=['start', 'finish'])
    parser.add_argument('number', type=int)
    parser.add_argument('answer', nargs='?')
    parser.add_argument('--settings')
    parser.add_argument('--wait', type=float, default=20)
    parser.add_argument('--message')
    parser.add_argument('--agreed')
    parser.add_argument('--where', default='')
    options = parser.parse_args(argv)
    try:
        url = re.sub(r'(\.git)?/*$', '', git('config', '--get', 'remote.origin.url').strip())
        about = ask('repos/' + '/'.join(re.split('[/:]', url)[-2:]))
        repo = about['full_name']
        pull = ask('repos/%s/pulls/%d' % (repo, options.number))
        if pull.get('merged_at'):
            raise Leave('It is merged already.')
        base = 'refs/remotes/origin/' + pull['base']['ref']
        git('fetch', '-q', '--no-tags', 'origin', '+refs/heads/%s:%s' % (pull['base']['ref'], base))  # and not a tag of that name
        settings = read_settings(options.settings, about, base)
        if options.step == 'start':
            start(repo, pull, settings, options)
        else:
            finish(repo, pull, settings, options, about['private'])
    except (Leave, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
