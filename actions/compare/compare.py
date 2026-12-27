#!/usr/bin/env python3
"""Have a model review finished changes whose faults are known, and show what it found beside them.  See docs/compare.md.

It gets what the review action would give it, but with the titles and descriptions as they are now.  Nothing is posted.  Run it in a clone of the
repository.  It reads

    CASES               the file with the changes and their known faults, as TOML
    ONLY                the numbers of the pull requests to take from it, or nothing for all
    VENDOR, API_KEY     whom to ask, and the key for that
    MODEL, EFFORT, MAX_TOKENS, SPEC, MORE_RULES, TRUSTED, GENERATED, SHOW_USAGE
                        as in the review action
    PRIVATE_TERMS       words that must not become public: an answer with one is not shown in a public repository
    GITHUB_REPOSITORY, GH_TOKEN

It ends with an error only if there was no answer at all.  One change without an answer is named as such, because that counts too.
"""
import os
import re
import sys
import time
import tomllib

for near in (('..', 'review'), ('..', '..', 'vendors'), ('..', '..', 'hosts')):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), *near))
import asking  # noqa: E402
import hosting  # noqa: E402
import review  # noqa: E402
from review import quiet  # noqa: E402


def cases(path, only):
    """The changes in the file with the numbers in a text, or all of them if it is empty, each with its `pull`, `commit` and `faults`."""
    only = {one.removeprefix('#') for one in re.split(r'[\s,]+', only) if one}
    wrong = sorted(one for one in only if not re.fullmatch('[0-9]+', one))
    if wrong:
        raise ValueError('`only` takes the numbers of pull requests, not: %s' % ', '.join(wrong))
    with open(path, 'rb') as f:
        found = tomllib.load(f).get('case')
    if not found:
        raise ValueError('it has no [[case]]')
    for case in found:
        if set(case) != {'pull', 'commit', 'faults'} or type(case['pull']) is not int or not review.COMMIT.fullmatch(str(case['commit'])) \
                or not isinstance(case['faults'], list) or not all(isinstance(fault, str) for fault in case['faults']):
            raise ValueError('each [[case]] has a `pull`, which is its number, a full `commit` and a list of `faults`, and no more: %s' % case)
    lacking = only - {str(case['pull']) for case in found}
    if lacking:
        raise ValueError('it has nothing for: %s' % ', '.join(sorted(lacking)))
    return [case for case in found if not only or str(case['pull']) in only]


def before(commit, main):
    """Where the work on the commit began.  If a merge has brought the commit itself into `main`, that is before this merge."""
    later = set((review.git('rev-list', '--ancestry-path', '%s..%s' % (commit, main)) or '').split())
    line = [one for one in (review.git('rev-list', '--first-parent', '%s..%s' % (commit, main)) or '').split() if one in later]
    return (review.git('merge-base', line[-1] + '^1' if line else main, commit) or '').strip()


def reviewed(who, case, branch):
    """What the model answers about a change as it was then, and what that took."""
    review.git('fetch', '-q', '--no-tags', 'origin', case['commit'])
    base = before(case['commit'], 'origin/' + branch)
    if not base:
        raise asking.NoAnswer('The commit %s is not there any more, or has nothing to do with `%s`.' % (case['commit'], branch))
    limit = int(os.environ['MAX_TOKENS'])
    asked = review.request(who, review.shown(review.gather(case['pull'], base, case['commit'], base)), limit)
    used = asking.unused(os.environ['VENDOR'], asked)
    return asking.answered(who, asked, limit, used), used


def shown(case, answer, used, seconds, public):
    """What to print about one change: its known faults, and below them what the model says, or without `used` why it says nothing."""
    lines = ['', '## #%d at %s' % (case['pull'], case['commit'][:10]), '', 'Known faults:', '', *('- ' + quiet(fault) for fault in case['faults'] or ['none']), '']
    if used is None:
        return lines + ['No answer after %d seconds: %s' % (seconds, review.cleared(quiet(str(answer)), public, ours=isinstance(answer, str)))]
    lines += ['The model %s answers after %d seconds:' % (quiet(used['model']), seconds), '']
    said = review.comment(answer['verdict'], answer)
    if public and not review.fit(said):
        said = '%d findings. They are not shown, because they were not cleared for the public.' % len(answer['findings'])
    show = os.environ['SHOW_USAGE']
    return lines + [said, *['', review.bill(used)] * (show == 'always' or show == 'private' and not public)]


def main():
    try:
        repo = hosting.ask('repos/' + os.environ['GITHUB_REPOSITORY'])
        who = asking.vendor(os.environ['VENDOR'], repo['private'])
        wanted = cases(os.environ['CASES'], os.environ['ONLY'])
    except (asking.NoAnswer, hosting.Failed, OSError, ValueError) as e:
        print('::error title=Not compared::%s' % ' '.join(quiet(str(e)).split()))
        return 1
    print('# %s, effort %s' % (os.environ['MODEL'] or who.MODEL, os.environ['EFFORT']))
    answers = 0
    for case in wanted:
        begun, used = time.monotonic(), None
        try:
            answer, used = reviewed(who, case, repo['default_branch'])
            answers += 1
        except (Exception, SystemExit) as e:  # whatever it is, the others still get their turn.  An empty change gives a SystemExit
            answer = e.public if isinstance(e, asking.NoAnswer) and not repo['private'] else e if str(e) else type(e).__name__
        print('\n'.join(shown(case, answer, used, time.monotonic() - begun, not repo['private'])), flush=True)
    print('\n%d of %d changes got an answer.' % (answers, len(wanted)))
    return 0 if answers else 1


if __name__ == '__main__':
    sys.exit(main())
