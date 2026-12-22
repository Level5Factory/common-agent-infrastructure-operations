#!/usr/bin/env python3
"""How much of each allowance is used, what the whole period would take at this pace, and where most of it went.

    budget.py [<settings>]     .github/budgets.toml unless named (docs/budget.md)

    GH_TOKEN              reads the organization's billing, for a budget with the source `github-actions`
    OWN_TOKEN             reads the repository that the workflow is in, to see whether it is private
    ANTHROPIC_ADMIN_KEY   reads the cost report of the Claude API, for a budget with the source `claude-api`

It makes one request for each budget, and one for each repository of the organization that ran something.  It ends with 1 if a
budget needs a look or could not be read.  In a workflow of a public repository it refuses to run, because anybody could read
the answer.  Python 3.11 or later and gh.
"""
import calendar
import collections
import datetime
import http.client
import json
import os
import subprocess
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request

API = 'https://api.anthropic.com/v1/organizations/analytics/cost'
UTC = datetime.timezone.utc
TOP = {'warn_at': 80, 'budget': []}
NEEDED = {'name': str, 'source': str, 'limit': (int, float)}
SOURCES = {'github-actions': {'owner': str}, 'claude-api': {'renews_on': int, 'workspaces': list}}


class Failed(Exception):
    pass


def settings(path):
    try:
        with open(path, 'rb') as f:
            got = {**TOP, **tomllib.load(f)}
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise Failed('%s: %s' % (path, e))
    if set(got) != set(TOP) or not got['budget'] or not isinstance(got['budget'], list) or not isinstance(got['warn_at'], (int, float)):
        raise Failed('%s needs at least one [[budget]], and takes nothing else but warn_at.' % path)
    for b in got['budget']:
        known = {**NEEDED, **SOURCES.get(b.get('source'), {})}
        wrong = [k for k in NEEDED if k not in b] + [k for k, v in b.items() if not isinstance(v, known.get(k, ()))]
        if b.get('source') not in SOURCES:
            wrong.append('source')
        elif b['source'] == 'github-actions' and 'owner' not in b:
            wrong.append('owner')
        if wrong or not 1 <= b.get('renews_on', 1) <= 31 or b['limit'] <= 0:
            raise Failed('%s: the budget %r lacks or misuses %s.' % (path, b.get('name'), ', '.join(wrong) or 'renews_on or limit'))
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
    done = subprocess.run(['gh', 'api', path], capture_output=True, text=True, env={**os.environ, **env})
    if done.returncode:
        raise Failed(done.stderr.strip() or 'gh gave no reason')
    return json.loads(done.stdout)


def github_actions(budget, start):
    """Dollars of Actions minutes by repository, at list price.  Public repositories are left out, because they use up nothing."""
    owner = budget['owner']
    used = collections.Counter()
    for item in github('organizations/%s/settings/billing/usage?year=%d&month=%d' % (owner, start.year, start.month)).get('usageItems', []):
        if item['product'].lower() == 'actions' and item['unitType'].lower() == 'minutes':
            used[(item.get('repositoryName') or '').split('/')[-1]] += item['grossAmount']
    for name in list(filter(None, used)):
        try:
            if not github('repos/%s/%s' % (owner, name))['private']:
                del used[name]
        except Failed:
            pass  # one that the token cannot see, or that is gone, counts: too much is safer than too little
    return used, None


def claude_api(budget, start):
    """Dollars by model, before any credit is applied, and when the report was last brought up to date."""
    key = os.environ.get('ANTHROPIC_ADMIN_KEY', '').strip()
    if len(key.split()) != 1:  # a header with a line break in it fails with an error that shows the key
        raise Failed('ANTHROPIC_ADMIN_KEY is not set, or has a space or a line break in it')
    query = [('starting_at', start.strftime('%Y-%m-%dT%H:%M:%SZ')), ('group_by[]', 'model'), ('limit', '1000'),
             *(('workspace_ids[]', w) for w in budget.get('workspaces', []))]
    request = urllib.request.Request('%s?%s' % (API, urllib.parse.urlencode(query)), headers={
        'anthropic-version': '2026-10-21', 'anthropic-beta': 'analytics-usage-cost-2026-08-24', 'x-api-key': key})
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:  # nosec B310 - the address is always API, which is https
            got = json.load(answer)
    except urllib.error.HTTPError as e:
        raise Failed('the Claude API answered %d %s' % (e.code, e.reason))
    except (OSError, http.client.HTTPException) as e:
        raise Failed('the Claude API could not be read: %s' % e)
    if not got['data_refreshed_at']:
        raise Failed('the cost report holds nothing for this period yet')
    if got['has_more']:
        raise Failed('the cost report has more than one page, so its sum would be too low')
    used = collections.Counter()
    for row in got['data']:
        used[row['group']['model'] or 'other'] += float(row['cost']['amount']) / 100  # it comes in cents
    return used, datetime.datetime.fromisoformat(got['data_refreshed_at'])


def line(budget, warn_at, now):
    """The row of the table for one budget, and whether it needs a look."""
    start, end = period(now, budget.get('renews_on', 1))
    read = {'github-actions': github_actions, 'claude-api': claude_api}[budget['source']]
    try:
        parts, upto = read(budget, start)
    except Failed as e:
        return [budget['name'], 'not read: %s' % e, '', '', '', ''], True
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return [budget['name'], 'not read: the answer has another form than expected (%s)' % type(e).__name__, '', '', '', ''], True
    used, limit = sum(parts.values()), budget['limit']
    days = max(((upto or now) - start).total_seconds() / 86400, 1)  # what is not in the report yet must not slow the pace
    pace = used / days * max((end - start).total_seconds() / 86400, days)
    state = 'used up' if used >= limit else 'slow down' if used >= limit * warn_at / 100 or pace > limit else 'fine'
    most = ', '.join('%s $%.2f' % (name or 'other', dollars) for name, dollars in parts.most_common(3) if dollars >= 0.005)
    return [budget['name'], '$%.2f of $%.2f (%d%%)' % (used, limit, 100 * used / limit), '$%.2f' % pace, end.strftime('%Y-%m-%d'),
            state, most + (upto.strftime(' (as of %Y-%m-%d %H:%M UTC)') if upto else '')], state != 'fine'


def public():
    """Whether this is a workflow whose log anybody can read.  One that cannot find out counts as public."""
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        return False
    try:
        return github('repos/' + os.environ['GITHUB_REPOSITORY'], GH_TOKEN=os.environ.get('OWN_TOKEN', ''))['private'] is not True
    except (Failed, KeyError, ValueError):
        return True


def main(argv=None, now=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) > 1 or argv[:1] in (['-h'], ['--help']):
        print(__doc__)
        return 2
    try:
        if public():
            raise Failed('This repository is public, and so is all that its workflows print. Run this in a private one.')
        got = settings(argv[0] if argv else '.github/budgets.toml')
    except Failed as e:
        print(e, file=sys.stderr)
        return 1
    rows = [line(b, got['warn_at'], now or datetime.datetime.now(UTC)) for b in got['budget']]
    table = [['Budget', 'Used', 'Whole period at this pace', 'Renews', 'State', 'Most of it'], ['---'] * 6, *(row for row, _ in rows)]
    text = '\n'.join('| %s |' % ' | '.join(' '.join(cell.split()).replace('|', '/') for cell in row) for row in table)
    print(text)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f:
            f.write(text + '\n')
    return int(any(look for _, look in rows))


if __name__ == '__main__':
    sys.exit(main())
