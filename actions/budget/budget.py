#!/usr/bin/env python3
"""What GitHub Actions and the reviews used, where it went, and whether the pace fits a budget.  It needs no key.

    budget.py [<settings>]     .github/budgets.toml unless named (docs/budget.md)

    GH_TOKEN      reads the runs, the jobs and the pull requests of the repositories.  The token of a workflow can do so for its own
    OWN_TOKEN     reads the repository that the workflow is in, to see whether it is private

The figures are estimates: the times of the jobs at GitHub's list prices, and what the reviews of actions/review say that they took.
It ends with 1 if a budget needs a look or something could not be read.  In a workflow of a public repository it refuses to run,
because anybody could read the answer.  Python 3.11 or later and gh.
"""
import calendar
import collections
import concurrent.futures
import datetime
import json
import math
import os
import re
import subprocess
import sys
import tomllib

UTC = datetime.timezone.utc
TOP = {'warn_at': 80, 'budget': []}
NEEDED = {'name': str, 'source': str}
OPTIONAL = {'repositories': list, 'limit': (int, float)}
SOURCES = {'github-actions': {'sample': int, 'prices': dict}, 'reviews': {'renews_on': int, 'reviewer': str, 'vendor': str},
           'claude-reviews': {'renews_on': int, 'reviewer': str}}  # the older name of the reviews by the vendor `claude`
PRICES = [(r'ubuntu-slim', 0.002), (r'ubuntu-(latest|[\d.]+)', 0.006), (r'ubuntu-[\d.]+-arm', 0.005),  # dollars a minute, December 2026
          (r'windows-(latest|\d+)(-vs\d+)?(-arm)?', 0.010), (r'macos-(latest|\d+)(-intel)?', 0.062)]
FREE = ('dynamic/pages/', 'dynamic/dependabot/')  # GitHub's own workflows that cost nothing
USAGE = re.compile(r'^<!-- (?:claude-)?usage: (\{.*\}) -->$', re.M)
ROWS = 15  # in each table of details
AT_ONCE = 5


class Failed(Exception):
    pass


def settings(path):
    try:
        with open(path, 'rb') as f:
            got = {**TOP, **tomllib.load(f)}
    except (OSError, ValueError) as e:
        raise Failed('%s: %s' % (path, e))
    if (set(got) != set(TOP) or not isinstance(got['warn_at'], (int, float)) or not isinstance(got['budget'], list)
            or not got['budget'] or not all(isinstance(b, dict) for b in got['budget'])):
        raise Failed('%s needs at least one [[budget]], and takes nothing else but warn_at.' % path)
    for b in got['budget']:
        source = b.get('source')
        if not isinstance(source, str) or source not in SOURCES:
            raise Failed('%s: the source of the budget %r must be one of %s.' % (path, b.get('name'), ', '.join(SOURCES)))
        known = {**NEEDED, **OPTIONAL, **SOURCES[source]}
        wrong = [k for k in NEEDED if k not in b] + [k for k, v in b.items() if not isinstance(v, known.get(k, ()))]
        if not wrong:
            wrong = [k for k, bad in (
                ('limit', b.get('limit', 1) <= 0), ('renews_on', not 1 <= b.get('renews_on', 1) <= 31), ('sample', b.get('sample', 1) < 0),
                ('prices', not all(isinstance(p, (int, float)) and p >= 0 for p in b.get('prices', {}).values())),
                ('repositories', not all(isinstance(r, str) and re.fullmatch(r'[\w.-]+/[\w.-]+', r) for r in b.get('repositories', [])))) if bad]
        if wrong:
            raise Failed('%s: the budget %r lacks or misuses %s.' % (path, b.get('name'), ', '.join(wrong)))
    return got


def period(now, day):
    """When the running period began and when it ends, if a new one begins on this day of each month."""
    def begin(year, month):
        return datetime.datetime(year, month, min(day, calendar.monthrange(year, month)[1]), tzinfo=UTC)

    def shift(step):
        year, month = divmod(now.year * 12 + now.month - 1 + step, 12)
        return begin(year, month + 1)

    return (shift(-1), shift(0)) if now < shift(0) else (shift(0), shift(1))


def github(path, **env):
    try:
        done = subprocess.run(['gh', 'api', path], capture_output=True, text=True, env={**os.environ, **env})
    except OSError as e:
        raise Failed('gh cannot be started: %s' % e)
    if done.returncode:
        raise Failed(done.stderr.strip() or 'gh gave no reason')
    return json.loads(done.stdout)


def pages(path, key=None):
    """Everything in a list of GitHub, one page after another, so that a caller that has enough stops the reading."""
    page = 1
    while True:
        got = github('%s%sper_page=100&page=%d' % (path, '&' if '?' in path else '?', page))
        part = got[key] if key else got
        yield from part
        if len(part) < 100:
            return
        page += 1


def when(text):
    return datetime.datetime.fromisoformat(text)


def money(dollars):
    return '$%.2f' % dollars


def share(part, whole):
    return '%d%%' % round(100 * part / whole)


def price(labels, own):
    """Dollars a minute for the runner with these labels, or None if that is not known."""
    labels = [label.lower() for label in labels]
    for label in labels:
        if label in own:
            return own[label]
    if 'self-hosted' in labels:
        return 0
    return next((dollars for label in labels for pattern, dollars in PRICES if re.fullmatch(pattern, label)), None)


def each(repositories, read):
    """Let `read` work on each repository.  Returns the notes on those that failed: one of them must not hide the others."""
    failed = []
    for repository in repositories:
        try:
            read(repository)
        except Failed as e:
            failed.append('**%s could not be read in full, so the figures are too low:** %s' % (repository, str(e)[:200]))
    return failed


def github_actions(budget, repositories, start):
    """GitHub bills each job that got a runner, also of a run that was repeated, and rounds each up to a whole minute."""
    own = {label.lower(): dollars for label, dollars in budget.get('prices', {}).items()}
    most = budget.get('sample', 20)
    rows, days, totals = collections.defaultdict(collections.Counter), collections.Counter(), collections.Counter()
    unpriced, notes = set(), []

    def cost(repository, run):
        took = collections.Counter()
        for job in pages('repos/%s/actions/runs/%d/jobs?filter=all' % (repository, run['id']), 'jobs'):
            if not job['runner_name'] or not job['completed_at']:
                continue
            ran = max((when(job['completed_at']) - when(job['started_at'])).total_seconds() / 60, 0)
            minutes, dollars = max(math.ceil(ran), 1), price(job['labels'], own)
            if dollars is None:
                unpriced.add(' + '.join(job['labels']) or 'without a label')
            took.update(jobs=1, minutes=minutes, dollars=minutes * (dollars or 0), rounding=(minutes - ran) * (dollars or 0))
        return took

    def read(repository):
        if not github('repos/' + repository)['private']:
            notes.append('%s is public, so GitHub\'s standard runners cost nothing there.' % repository)
            return
        kinds = collections.defaultdict(dict)  # by number, because a run can move to the next page while the pages are read
        for run in pages('repos/%s/actions/runs' % repository, 'workflow_runs'):
            if when(run['created_at']) < start:
                break
            if run['status'] == 'completed' and run['conclusion'] != 'skipped' and not run['path'].startswith(FREE):
                kinds[run['name'] or run['path'], run['event'], run['conclusion']][run['id']] = run
        for (workflow, event, outcome), runs in kinds.items():
            runs = list(runs.values())
            some = runs if not most or len(runs) <= most else [runs[i * len(runs) // most] for i in range(most)]
            with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
                known = dict(zip([run['id'] for run in some], pool.map(lambda run: cost(repository, run), some)))
            sums = sum(known.values(), collections.Counter())
            average = {k: n / len(some) for k, n in sums.items()}
            for run in runs:
                took = known.get(run['id'], average)
                rows[repository, workflow, event].update({'runs': 1, **took})
                totals.update({'runs': 1, **took})
                days[run['created_at'][:10]] += took.get('dollars', 0)
                if outcome != 'success':
                    totals['lost'] += took.get('dollars', 0)
            totals['read'] += len(some)

    failed = each(repositories, read)
    used = totals['dollars']
    if totals['read'] < totals['runs']:
        notes.append('%d of %d runs were read job by job. The others count as the average of their kind.' % (totals['read'], totals['runs']))
    if used:
        day, dollars = days.most_common(1)[0]
        notes.append('Rounding each job up to a whole minute made %s of the cost, and runs that did not succeed made %s. The day with the most was %s, with %s.' % (
            share(totals['rounding'], used), share(totals['lost'], used), day, money(dollars)))
    if unpriced:
        failed.append('**No price is known for these runners, so the figures are too low:** %s. Add them to `prices`.' % ', '.join(sorted(unpriced)))
    table = [[*names, *('%d' % round(row[k]) for k in ('runs', 'jobs', 'minutes')), row['dollars']]
             for names, row in sorted(rows.items(), key=lambda r: (-r[1]['dollars'], r[0]))]
    return used, ['Repository', 'Workflow', 'Event', 'Runs', 'Jobs', 'Minutes', 'Cost'], table, failed, notes


def spent(line):
    """What a review took, by its line for programs.  One that cannot be read says nothing."""
    try:
        took = {'vendor': 'claude', **json.loads(line)}  # older versions of the action knew only this one, and did not say
        return took['vendor'], took['cost_usd'] is not None and ((took['model'], took['paid_by']), {
            'reviews': 1, 'read': sum(n for k, n in took.items() if k.endswith('input_tokens')), 'written': 0 + took['output_tokens'], 'dollars': 0 + took['cost_usd']})
    except (ValueError, KeyError, TypeError):
        return None, None


def reviews(budget, repositories, start):
    """What the reviews say about themselves, those by one vendor if the budget names it.  One that says nothing counts as the average of those that do: what a subscription paid is $0."""
    reviewer, vendor = budget.get('reviewer', 'github-actions[bot]'), 'claude' if budget['source'] == 'claude-reviews' else budget.get('vendor')
    rows, silent, others = collections.defaultdict(collections.Counter), collections.Counter(), set()

    def look(repository, pull):
        for review in pages('repos/%s/pulls/%d/reviews' % (repository, pull['number'])):
            body = (review['body'] or '').replace('\r', '')
            if (review['user'] or {}).get('login') != reviewer or not review.get('submitted_at') or when(review['submitted_at']) < start:
                continue
            said = USAGE.findall(body)
            who, took = spent(said[-1]) if said else (None, None)
            if who and vendor and who != vendor:
                others.add(who)
                continue
            if took:
                yield took
            elif said or body.startswith('**Review: '):
                yield None, {'reviews': 1}

    def read(repository):
        recent = {}  # by number, as with the runs
        for pull in pages('repos/%s/pulls?state=all&sort=updated&direction=desc' % repository):
            if when(pull['updated_at']) < start:
                break
            recent[pull['number']] = pull
        with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
            for found in pool.map(lambda pull: list(look(repository, pull)), recent.values()):
                for who, took in found:
                    if who:
                        rows[(repository, *who)].update(took)
                    else:
                        silent[repository] += 1

    failed = each(repositories, read)
    known = sum(row['reviews'] for row in rows.values())
    used, notes = sum(row['dollars'] for (_, _, payer), row in rows.items() if payer == 'api'), []
    if silent:
        used = used + used / known * silent.total() if known else None
        notes.append('Reviews that do not say what they took: %s. %s' % (', '.join('%s %d' % found for found in sorted(silent.items())),
                                                                         'They count as the average of the others.' if known else 'None does, so the cost is not known.'))
    if others and not known:
        notes.append('No review by the vendor `%s` says what it took. There are some by: %s. Is the name right?' % (vendor, ', '.join('`%s`' % who for who in sorted(others))))
    if any(payer != 'api' for _, _, payer in rows):
        notes.append('What a subscription paid is shown at the prices of the API, and does not count here.')
    table = [[repository, model, payer, *('{:,}'.format(row[k]) for k in ('reviews', 'read', 'written')), row['dollars']]
             for (repository, model, payer), row in sorted(rows.items(), key=lambda r: (-r[1]['dollars'], r[0]))]
    return used, ['Repository', 'Model', 'Paid by', 'Reviews', 'Tokens read', 'Tokens written', 'Cost'], table, failed, notes


def report(budget, warn_at, now):
    """The row for one budget, the lines with its details, and whether it needs a look."""
    start, end = period(now, budget.get('renews_on', 1))
    read = {'github-actions': github_actions}.get(budget['source'], reviews)
    repositories = budget.get('repositories') or [r for r in [os.environ.get('GITHUB_REPOSITORY')] if r]
    try:
        if not repositories:
            raise Failed('outside a workflow, the settings must name its repositories')
        used, head, rows, failed, notes = read(budget, repositories, start)
    except Failed as e:
        return [budget['name'], 'not read: %s' % str(e)[:200], '', '', ''], [], True
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return [budget['name'], 'not read: the answer has another form than expected (%s)' % type(e).__name__, '', '', ''], [], True
    if len(rows) > ROWS:
        notes.append('%d more rows, with %s in all, are left out.' % (len(rows) - ROWS + 1, money(sum(row[-1] for row in rows[ROWS - 1:]))))
        rows = rows[:ROWS - 1]
    rows = [[*row[:-1], money(row[-1])] for row in rows]
    details = ['', '**%s** since %s' % (budget['name'], start.strftime('%Y-%m-%d')), '', *(markdown([head, *rows]) + [''] if rows else []),
               *('- ' + ' '.join(note.split()) for note in failed + notes)]
    limit, days = budget.get('limit'), max((now - start).total_seconds() / 86400, 1)
    if used is None:
        return [budget['name'], 'not known', '', end.strftime('%Y-%m-%d'), 'not known'], details, bool(failed or limit)
    pace = used / days * max((end - start).total_seconds() / 86400, days)
    said, state = money(used), 'no limit set'
    if limit:
        said += ' of %s (%d%%)' % (money(limit), 100 * used / limit)
        state = 'used up' if used >= limit else 'slow down' if used >= limit * warn_at / 100 or pace > limit else 'fine'
    return ([budget['name'], ('at least ' if failed else 'about ') + said, money(pace), end.strftime('%Y-%m-%d'), state], details,
            bool(failed) or state in ('used up', 'slow down'))


def markdown(rows):
    lines = ['| %s |' % ' | '.join(' '.join(cell.split()).replace('|', '/') for cell in row) for row in rows]
    return [lines[0], '|' + ' --- |' * len(rows[0]), *lines[1:]]


def public():
    """Why this may not run here, or None: anybody can read the log of a public repository's workflow."""
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        return None
    try:
        private = github('repos/' + os.environ['GITHUB_REPOSITORY'], GH_TOKEN=os.environ.get('OWN_TOKEN', ''))['private']
    except (Failed, KeyError, ValueError) as e:
        return 'It could not be found out whether this repository is private (%s), and the figures are for a private one only.' % e
    return None if private is True else 'This repository is public, and so is all that its workflows print. Run this in a private one.'


def main(argv=None, now=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) > 1 or argv[:1] in (['-h'], ['--help']):
        print(__doc__)
        return 2
    try:
        why = public()
        if why:
            raise Failed(why)
        got = settings(argv[0] if argv else '.github/budgets.toml')
    except Failed as e:
        print(e, file=sys.stderr)
        return 1
    found = [report(b, got['warn_at'], now or datetime.datetime.now(UTC)) for b in got['budget']]
    text = '\n'.join([*markdown([['Budget', 'Used', 'Whole period at this pace', 'Renews', 'State'], *(row for row, _, _ in found)]),
                      *(line for _, details, _ in found for line in details)])
    print(text)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f:
            f.write(text + '\n')
    return int(any(look for _, _, look in found))


if __name__ == '__main__':
    sys.exit(main())
