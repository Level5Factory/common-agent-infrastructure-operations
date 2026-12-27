#!/usr/bin/env python3
"""Merge the pull request that this runs on into its base, once every check on its commit has passed.

    GITHUB_EVENT_PATH, GITHUB_REPOSITORY, GITHUB_RUN_ID   set by GitHub
    GH_TOKEN                                              writes contents and pull requests, reads checks, statuses and
                                                          workflow runs
    MERGE_METHOD                                          squash, merge or rebase, or nothing for the only one that the
                                                          repository allows
    MERGE_CHECKS                                          the check for each of KINDS, as `kind: name`, one on each line, or as
                                                          `kind: status:name` for a commit status
    MERGE_MAX_LINES                                       how many lines may change, added and deleted ones together.  0: any number
    MERGE_REVERTS, MERGE_REVERT_DAYS                      after how many reverts for one issue, in how many days, a person decides.
                                                          0: never
    MERGE_BY_HAND                                         files that only a person merges, one pattern on each line.  `default` stands
                                                          for BY_HAND, and `none` for no file
    MERGE_HOLD_LABEL                                      labels that keep a pull request open, one on each line
    MERGE_PATIENCE                                        how many seconds to wait for the other checks
    MERGE_ONLY_WAIT                                       `true` to merge nothing, and to fail unless every check has passed and
                                                          nothing else is in the way of a review

Only the commit in the event is ever merged: when a newer one has come in, that one has a run of its own.  A pull request
that is left open is not an error, so the exit status is 0, and the reason is in the log and the summary.  With MERGE_ONLY_WAIT
it is 1 then, so that a job which reviews nothing does not look like one that found nothing.
"""
import datetime
import fnmatch
import json
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', '..', 'hosts'))
import hosting  # noqa: E402
from hosting import Failed as Leave  # noqa: E402 - a reason to leave the pull request open. No answer from the host is one too
from hosting import Missing, ask, every  # noqa: E402

GOOD = ('success', 'neutral', 'skipped')
METHODS = ('squash', 'merge', 'rebase')
KINDS = ('build', 'types', 'tests', 'lint', 'secrets', 'security')
# Usually for a person, at any depth: what runs the checks, what pins the dependencies, what tells agents how to work,
# and the settings of tests, linters and scanners.  prompteng.toml sets up prompts for agents, cognition.toml names the
# commands that prove an agent's work, memory.toml those that prove what it remembers, and agent-policy.toml says which vendors
# may read what
BY_HAND = """
    .github/workflows/* .github/actions/* .github/dependabot.y*ml CODEOWNERS .gitlab-ci.yml .circleci/* .buildkite/*
    .travis.yml azure-pipelines*.yml Jenkinsfile
    *.lock *.lockb *.lockfile *.lock.hcl *.lock.json *-lock.json *-lock.y*ml npm-shrinkwrap.json go.sum go.work.sum
    Package.resolved *requirements*.txt
    AGENTS.md AGENTS.override.md CLAUDE.md CLAUDE.local.md GEMINI.md REVIEW.md SKILL.md .mcp.json .cursorrules
    .claude/* .agents/* .codex/* .cursor/* .gemini/* .github/copilot-instructions.md .github/instructions/*
    .github/agents/* .github/prompts/* .github/land.toml prompteng.toml prompts/*.md agent-policy.toml memory.toml
    .github/release-lines.toml pytest.ini .pytest.ini pytest.toml .pytest.toml tox.ini setup.cfg cognition.toml
    ruff.toml .ruff.toml mypy.ini .mypy.ini .bandit .gitleaks.toml .gitleaksignore zizmor.y*ml .github/actionlint.y*ml
""".split()


class ForAPerson(Leave):
    """A reason that a person can overrule."""


class Refused(Leave):
    """The host did not merge it, although all that is asked for here is there."""


def patterns(given):
    """The patterns of a setting, with BY_HAND in place of `default`, and nothing in place of `none`."""
    return [p for one in given for p in {'default': BY_HAND, 'none': []}.get(one.lower(), [one])]


def for_a_person(name, patterns):
    """Whether a pattern matches the file, in any folder and in whatever case."""
    parts = name.lower().split('/')
    return any(fnmatch.fnmatchcase('/'.join(parts[i:]), pattern.lower()) for i in range(len(parts)) for pattern in patterns)


def held(files, patterns):
    """The names in a change that these patterns match, those from before a move too."""
    return {name for f in files for name in (f['filename'], f.get('previous_filename')) if name and for_a_person(name, patterns)}


def in_the_way(repo, number, commit, base, hold):
    """Raise Leave if the pull request can go no further as it is, not even to a person, and return it otherwise."""
    pull = ask('repos/%s/pulls/%d' % (repo, number))
    if pull['state'] != 'open' or pull['draft']:
        raise Leave('It is %s.' % ('a draft' if pull['state'] == 'open' else 'already closed'))
    if pull['head']['sha'] != commit:
        raise Leave('A newer commit came in, and its own run decides.')
    if pull['base']['ref'] != base:
        raise Leave('It was reviewed for %s and now goes into %s. Push a commit to it, so that everything runs again.' % (base, pull['base']['ref']))
    if (pull['head']['repo'] or {}).get('full_name') != repo:
        raise Leave('It comes from a fork, so a person merges it.')
    holding = [label['name'] for label in pull['labels'] if label['name'] in hold]
    if holding:
        raise Leave('It has the label "%s".' % '" and "'.join(holding))
    if pull['mergeable'] is False:
        raise Leave('It conflicts with %s.' % base)
    last = {}
    for review in every('repos/%s/pulls/%d/reviews' % (repo, number)):
        if review['state'] in ('APPROVED', 'CHANGES_REQUESTED', 'DISMISSED'):
            last[(review['user'] or {}).get('login')] = review['state']
    if 'CHANGES_REQUESTED' in last.values():
        raise Leave('A reviewer asked for changes.')
    return pull


def objections(repo, number, commit, base, max_lines, by_hand, hold):
    """Raise Leave, with every reason, if the pull request should stay open whatever its checks say, and return it otherwise."""
    pull = in_the_way(repo, number, commit, base, hold)
    why = []
    if pull['additions'] + pull['deletions'] > max_lines:
        why.append('It changes %d lines, and more than %d are for a person.' % (pull['additions'] + pull['deletions'], max_lines))
    files = every('repos/%s/pulls/%d/files' % (repo, number))
    if by_hand and len(files) >= 3000:
        why.append('It changes so many files that not all are listed, so a person merges it.')
    names = held(files, by_hand)
    if names:
        why.append('It changes %s, so a person merges it.' % ', '.join(sorted(names)))
    if why:
        raise ForAPerson(' '.join(why))
    return pull


def mentions(repo, text):
    """The issues and pull requests that a text names, as `owner/name#number`."""
    found = re.findall(r'(?:([\w.-]+/[\w.-]+))?(?<!&)#(\d+)\b', text)
    found += re.findall(hosting.host().LINK, text)
    return {'%s#%s' % (where.lower() or repo.lower(), number) for where, number in found}


def words(item):
    return '%s\n%s' % (item['title'], item['body'] or '')


def lookup(path):
    try:
        return ask(path)
    except Missing:
        return []


def reverted(repo, branch, days):
    """For each change that was taken back on the branch lately, the issues and pull requests that it had to do with."""
    since = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
    for c in every('repos/%s/commits?sha=%s&since=%s' % (repo, urllib.parse.quote(branch, safe=''), since.strftime('%Y-%m-%dT00:00:00Z'))):
        message = c['commit']['message']
        nested = len(re.match(r'(revert ")*', message, re.I)[0]) // len('revert "')
        if not re.match(r'revert\b', message, re.I) or nested and nested % 2 == 0:
            continue  # an ordinary change, or a revert of a revert, which brings the change back
        about = [pull for sha in re.findall(r'This reverts commit ([0-9a-f]{7,40})', message)
                 for pull in lookup('repos/%s/commits/%s/pulls' % (repo, sha))]
        about += filter(None, [lookup('repos/%s/issues/%s' % tuple(name.split('#'))) for name in mentions(repo, message)
                               if name.startswith(repo.lower() + '#')])
        yield mentions(repo, '\n'.join([message, *map(words, about)]))


def pause_after_reverts(repo, pull, most, days):
    """Raise Leave if changes for the same issue were taken back too often.  Without an issue, any revert may be of the same thing."""
    own = mentions(repo, words(pull))
    taken_back = [names for names in reverted(repo, pull['base']['ref'], days) if not own or own & names]
    if len(taken_back) >= most:
        same = ', '.join(sorted(own & set().union(*taken_back)))
        raise ForAPerson('%d changes %s were reverted in the last %d days, so a person merges it.' % (
            len(taken_back), 'to do with ' + same if own else '(it names no issue, so all count)', days))


def named(lines):
    """The kind and the name of each check in the settings."""
    pairs = [[part.strip() for part in line.split(':', 1)] for line in lines if ':' in line]
    return [(kind, name) for kind, name in pairs if name]


def required(lines):
    """The names of the checks that must pass.  Raise Leave if one of KINDS has none."""
    lacking = [kind for kind in KINDS if kind not in dict(named(lines))]
    if lacking:
        raise Leave('No check is named for %s, so a person merges it.' % ', '.join(lacking))
    return {name for _, name in named(lines)}


def result(item):
    return item['conclusion'] or 'pending'  # not its status: GitHub can leave a check that has ended at `in_progress`


def waiting_for(repo, commit, workflow, needed):
    """The names of the checks that have not finished, or not appeared.  Raise Leave if one has failed.

    The jobs of `workflow`, which is the one that this runs in, do not count, and neither do those of its earlier runs.  Runs
    for a fork that has the same commit do not count either: a stranger can start those.

    A commit status is called `status:` and its name here, so that it cannot stand in for a check: a check comes from an app,
    and a status from anybody who can push.  `*` needs any of the two that has really passed."""
    runs = {r['id']: r for r in every('repos/%s/actions/runs?head_sha=%s' % (repo, commit), 'workflow_runs')}
    ignored = {i for i, r in runs.items() if r['workflow_id'] == workflow or (r['head_repository'] or {}).get('full_name') != repo}
    latest = {}
    for c in sorted(every('repos/%s/commits/%s/check-runs' % (repo, commit), 'check_runs'), key=lambda c: c['id']):
        run = re.search(r'/actions/runs/(\d+)/', c['details_url'] or '') if c['app']['slug'] == 'github-actions' else None
        source = runs.get(int(run[1]), {}).get('workflow_id') if run else None
        if not (run and int(run[1]) in ignored):
            # Only a re-run of the same suite takes the place of a result, unless that one was cancelled for a newer run
            for key in [k for k, old in latest.items() if k[:3] == (c['app']['slug'], source, c['name']) and old['conclusion'] == 'cancelled']:
                del latest[key]
            latest[(c['app']['slug'], source, c['name'], c['check_suite']['id'])] = c
    state = [(c['name'], result(c)) for c in latest.values()]
    state = [(name, 'not run' if name in needed and s in ('neutral', 'skipped') else s) for name, s in state]
    state += [('status:' + s['context'], s['state']) for s in every('repos/%s/commits/%s/status' % (repo, commit), 'statuses')]
    state += [(name, 'pending') for name in needed - {'*'} - {name for name, _ in state}]
    if '*' in needed and not {'success', 'pending'} & {s for _, s in state}:
        state.append(('any check that passes', 'pending'))
    # A run as a whole shows that a job waits for another one before it starts, or that the workflow could not start
    last = {r['workflow_id']: i for i, r in sorted(runs.items()) if i not in ignored}
    state += [(r['name'] or r['path'], result(r)) for i, r in runs.items()
              if i not in ignored and (result(r) != 'cancelled' or i == last[r['workflow_id']])]
    failed = sorted({name for name, s in state if s not in GOOD + ('pending',)})
    if failed:
        raise Leave('These checks did not pass: %s.' % ', '.join(failed))
    return sorted({name for name, s in state if s == 'pending'})


def wait(repo, commit, run, needed, look, patience, pause=time.sleep):
    """The pull request as `look` finds it, once every check has passed.  Raise Leave if `look` does, or if one fails."""
    waited, step = 0, 5
    workflow = run and ask('repos/%s/actions/runs/%s' % (repo, run))['workflow_id']  # None outside of a workflow
    while True:
        pull = look()
        waiting = waiting_for(repo, commit, workflow, needed)
        if pull['mergeable'] and not waiting:
            return pull
        if waited >= patience:
            raise Leave('Still waiting for %s after %d seconds.' % (', '.join(waiting) or 'the host to work out if it can merge', waited))
        step = min(step, patience - waited)
        pause(step)
        waited, step = waited + step, min(step * 2, 30)


def way(about, method):
    """How to merge: `method`, or without it the only way that the repository allows."""
    names = {'squash': 'allow_squash_merge', 'merge': 'allow_merge_commit', 'rebase': 'allow_rebase_merge'}
    allowed = [m for m in METHODS if about.get(names[m])]
    if not method and len(allowed) == 1:
        return allowed[0]
    if not method:
        raise Leave('Set `method` to say how to merge: the repository allows %s.' % (', '.join(allowed) or 'ways that the host does not tell'))
    if method not in METHODS:
        raise Leave('The setting `method` is "%s", and it has to be one of %s.' % (method, ', '.join(METHODS)))
    return method


def merge(repo, number, commit, base, run, method, checks, max_lines, by_hand, hold, reverts, days, patience, pause=time.sleep):
    needed = required(checks)
    method = way({} if method else ask('repos/' + repo), method)
    pull = wait(repo, commit, run, needed, lambda: objections(repo, number, commit, base, max_lines, patterns(by_hand), hold), patience, pause)
    if reverts:
        pause_after_reverts(repo, pull, reverts, days)
    try:
        ask('repos/%s/pulls/%d/merge' % (repo, number), 'PUT', sha=commit, merge_method=method)
    except Leave as e:
        raise Refused('%s An agent\'s session can merge it with: land.py finish %d' % (e, number))


def tell(repo, number):
    """Say on the pull request which of the usual files did not wait for a person.  Whoever wrote the setting may not know."""
    names = sorted(held(every('repos/%s/pulls/%d/files' % (repo, number)), BY_HAND))
    if names:
        ask('repos/%s/issues/%d/comments' % (repo, number), 'POST', body=(
            'This merged without a person, although it changes %s%s. The setting `by-hand` names only files of your own, and it takes the place of the '
            'usual ones: those that run checks, pin packages or tell agents how to work. To hold these again, put a line with `default` above yours. '
            'If this is meant, put `none` there, and this note no longer comes.' % (
                ', '.join('`%s`' % ' '.join(name.replace('`', "'").split()) for name in names[:3]), ' and %d more' % (len(names) - 3) if names[3:] else '')))


def lines(name):
    return [line.strip() for line in os.environ[name].splitlines() if line.strip()]


def main():
    with open(os.environ['GITHUB_EVENT_PATH'], encoding='utf-8') as f:
        pull = json.load(f)['pull_request']
    repo, number, commit, base = os.environ['GITHUB_REPOSITORY'], pull['number'], pull['head']['sha'], pull['base']['ref']
    run, checks, hold = os.environ['GITHUB_RUN_ID'], lines('MERGE_CHECKS'), lines('MERGE_HOLD_LABEL')
    patience, only_wait = float(os.environ['MERGE_PATIENCE']), os.environ['MERGE_ONLY_WAIT'] == 'true'
    by_hand, done = lines('MERGE_BY_HAND') or ['default'], True
    unclear = not {'default', 'none'} & {one.lower() for one in by_hand}
    if unclear:
        print('::notice title=by-hand::Only the files that this setting names wait for a person, and not the usual ones. '
              'Add a line with `default` to keep those, or one with `none` if this is meant.')
    try:
        if only_wait:
            wait(repo, commit, run, {name for _, name in named(checks)}, lambda: in_the_way(repo, number, commit, base, hold), patience)
            said = 'Every check has passed.'
        else:
            merge(repo, number, commit, base, run, os.environ['MERGE_METHOD'], checks, int(os.environ['MERGE_MAX_LINES']) or float('inf'),
                  by_hand, hold, int(os.environ['MERGE_REVERTS']), int(os.environ['MERGE_REVERT_DAYS']), patience)
            said = 'Merged.'
            if unclear:
                try:
                    tell(repo, number)
                except Leave as e:  # it is merged all the same
                    print('The note on that could not be posted. %s' % e)
    except Leave as e:
        # land.py goes by these titles: it merges what GitHub refused here, and asks a person about everything else
        done, title = False, 'Not reviewed' if only_wait else 'Not merged' if isinstance(e, Refused) else 'Left open'
        why = ' '.join(str(e).split())  # one line, because for GitHub each line is an entry of its own
        said = '%s. %s' % (title, why)
        print('::%s title=%s::%s' % ('error' if only_wait else 'notice', title, why.replace('%', '%25')))
    print(said)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f:
            f.write(said + '\n')
    return 0 if done or not only_wait else 1


if __name__ == '__main__':
    sys.exit(main())
