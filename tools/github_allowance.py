#!/usr/bin/env python3
"""What is used of the allowances that GitHub gives an account, in one line that ends with a level: enough, ration or stop.

    github_allowance.py [--settings FILE] [--details]

FILE is `.github/github-allowance.toml` when left out: see examples/github-allowance.toml and docs/github-allowance.md.
`--details` shows each repository first, and also what has no limit in the settings.  Four things are read:

  * Storage: the Actions artifacts that have not expired, in the private repositories, and the Actions caches.
  * LFS: the Git LFS objects named in the branches that the clones on this machine know of their remote.  GitHub also keeps what
    deleted branches held, so this is a lower bound.  What was downloaded cannot be read.
  * Requests: how many this session has used of the hour's.  The requests can be served by more than one account, each with
    a counter of its own, so every answer's counter is looked at, and the one with the least left decides.
  * Actions, if the settings name a file of budgets: the sums of actions/budget.

Each is compared with the thresholds of the settings, and the worst one decides.  A repository that cannot be read is named,
and a figure that is not known, or may be too low, never counts as enough.  Once GitHub refuses a request for a limit, no
other is made and the level is stop.  Exits with 0 for enough, 1 for ration or stop, and 2 when the settings cannot be used.
Nothing is changed.  Python 3.11 or later, git and gh.
"""
import argparse
import contextlib
import datetime as dt
import glob
import json
import os
import re
import subprocess
import sys
import tomllib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), 'actions', 'budget'))
import budget  # noqa: E402

SETTINGS = os.path.join('.github', 'github-allowance.toml')
DEFAULTS = {'repositories': [], 'clones': ['.', '..'], 'budgets': ''}
TABLES = {  # thresholds in percent of the limit.  Full caches only make GitHub drop the oldest, so they stop nobody
    'requests': {'ration_at': 70, 'stop_at': 90},
    'artifacts': {'limit_mb': None, 'ration_at': 75, 'stop_at': 95},
    'caches': {'limit_gb': None, 'ration_at': 90, 'stop_at': None},
    'lfs': {'limit_gib': None, 'ration_at': 75, 'stop_at': 95},
}
LOOKS = 4  # at the counters, which cost no request
STATES = {'fine': 'enough', 'slow down': 'ration', 'used up': 'stop', 'no limit set': 'no limit'}  # as the budgets say it
POINTER = re.compile(rb'version https://(?:git-lfs|hawser)\.github\.com/spec/v1\n(?:ext-[^\n]*\n)*oid sha256:([0-9a-f]{64})\nsize (\d+)\n?')
ODD = ValueError, KeyError, TypeError, AttributeError  # what an answer in another form than expected leads to


class Unread(budget.Failed):
    """A request that GitHub did not answer, or that was not made."""


def settings(path):
    try:
        with open(path, 'rb') as f:
            given = tomllib.load(f)
    except (OSError, ValueError) as e:
        raise budget.Failed('%s: %s' % (path, e)) from e
    wrong = ['%s is not a setting' % k for k in given if k not in DEFAULTS and k not in TABLES]
    got = {k: given.get(k, v) for k, v in DEFAULTS.items()}
    for key, form in (('repositories', r'[\w.-]+/[\w.-]+'), ('clones', r'.+')):
        if not isinstance(got[key], list) or not got[key] or not all(isinstance(x, str) and re.fullmatch(form, x) for x in got[key]):
            wrong.append('%s must be a list of %s' % (key, 'repositories as owner/name' if key == 'repositories' else 'folders'))
    if not isinstance(got['budgets'], str):
        wrong.append('budgets must be the name of a file')
    for name, known in TABLES.items():
        table = given.get(name, {})
        if not isinstance(table, dict):
            wrong.append('%s must be a table' % name)
            continue
        bad = ['%s.%s is not a setting, or not a number above 0' % (name, k) for k, v in table.items()
               if k not in known or not isinstance(v, (int, float)) or isinstance(v, bool) or not 0 < v < float('inf')]
        got[name] = {**known, **table}
        if not bad and got[name]['stop_at'] is not None and got[name]['ration_at'] > got[name]['stop_at']:
            bad = ['%s.ration_at must not be above stop_at' % name]
        wrong += bad
    if wrong:
        raise budget.Failed('%s: %s.' % (path, '; '.join(wrong)))
    got['repositories'] = list({r.lower(): r for r in got['repositories']}.values())
    return got


def limited(text):
    """Whether a refusal is for a limit.  GitHub uses 403 for that and for a closed door alike, so its words decide too."""
    return bool(re.search(r'HTTP 429|rate limit|abuse detection', text, re.I))


def clock(seconds):
    return dt.datetime.fromtimestamp(seconds, dt.timezone.utc).strftime('%H:%M UTC')


class Reader:
    """Asks GitHub, and keeps what the answers say on the side: the counters, a refusal, and what could not be read."""

    def __init__(self):
        self.counters, self.refused, self.not_made, self.unread = {}, None, 0, {}

    def count(self, limit, remaining, reset):
        limit, remaining, reset = int(limit), int(remaining), int(reset)
        if limit > 0:  # a counter is known by the end of its hour, which can differ by a second from one answer to the next
            reset = next((known for known in self.counters if abs(known - reset) < 5), reset)
            self.counters[reset] = max(self.counters.get(reset, (0, limit)), (limit - remaining, limit))

    def get(self, path, **_):
        """The answer as JSON.  budget.py asks through here as well, so that a refusal for a limit stops its requests too."""
        if self.refused:
            self.not_made += 1
            raise Unread('not asked after the refusal')
        try:
            done = subprocess.run(['gh', 'api', '-i', path], capture_output=True, text=True)
        except OSError as e:
            raise Unread('gh does not start: %s' % e) from e
        head, _, body = done.stdout.replace('\r\n', '\n').partition('\n\n')
        said = {k.strip().lower(): v.strip() for k, _, v in (line.partition(':') for line in head.split('\n')[1:])}
        with contextlib.suppress(*ODD):  # an answer can come without a counter
            if said.get('x-ratelimit-resource', 'core') == 'core':
                self.count(*(said['x-ratelimit-' + k] for k in ('limit', 'remaining', 'reset')))
        if done.returncode:
            why = ' '.join(done.stderr.split()) or 'gh gave no reason'
            if limited(why):
                wait, reset = said.get('retry-after', ''), said.get('x-ratelimit-reset', '')
                self.refused = ('before ' + clock(int(reset)) if said.get('x-ratelimit-remaining') == '0' and reset.isdigit()
                                else 'for %s seconds' % wait if wait.isdigit() else 'for a minute at least')
                raise Unread('refused for a limit')
            code = re.search(r'HTTP (\d+)', why)
            raise Unread('HTTP ' + code[1] if code else why[:100])
        try:
            return json.loads(body)
        except ValueError as e:
            raise Unread('the answer is not JSON') from e

    def attempt(self, what, repository, read):
        """What `read` gives, or None when it cannot be read, which is then kept under the repository's name."""
        try:
            return read()
        except budget.Failed as e:
            self.miss(what, repository, str(e))
        except ODD:
            self.miss(what, repository, 'the answer has another form than expected')
        return None

    def miss(self, what, repository, why):
        self.unread.setdefault((repository, why), []).append(what)


def judge(percent, marks, whole):
    """The level of one figure.  One that may be too low can say ration or stop, but never enough."""
    for word in ('stop', 'ration'):
        if marks[word + '_at'] is not None and percent >= marks[word + '_at']:
            return word
    return 'enough' if whole else 'unknown'


def storage(reader, got, wanted):
    """{repository: [whether it is private, bytes of artifacts, bytes of caches]}, None for what was not read."""
    rows = {}
    for r in got['repositories']:
        private = reader.attempt(', '.join(wanted), r, lambda: reader.get('repos/' + r)['private'])
        rows[r] = [private, None, None]
        if private is not None and 'artifacts' in wanted:  # those of a public repository cost nothing
            rows[r][1] = 0 if not private else reader.attempt('artifacts', r, lambda: sum(
                a['size_in_bytes'] for a in budget.pages('repos/%s/actions/artifacts' % r, 'artifacts') if not a['expired']))
        if private is not None and 'caches' in wanted:
            rows[r][2] = reader.attempt('caches', r, lambda: 0 + reader.get('repos/%s/actions/cache/usage' % r)['active_caches_size_in_bytes'])
    return rows


def git(path, *command, text=b''):
    # no lazy fetch: where a clone lacks objects, git says so and does not load them one after another
    done = subprocess.run(['git', '-C', path, *command], input=text, capture_output=True, env={**os.environ, 'GIT_NO_LAZY_FETCH': '1'})
    if done.returncode:
        raise Unread('git: %s' % (' '.join(done.stderr.decode(errors='replace').split())[:100] or 'no reason given'))
    return done.stdout


def clones(folders):
    """{owner/name in lower case: path} of the clones in these folders, known by the address they came from."""
    found = {}
    for folder in folders:
        for dot in sorted([*glob.glob(os.path.join(glob.escape(folder), '.git')), *glob.glob(os.path.join(glob.escape(folder), '*', '.git'))]):
            try:
                address = git(os.path.dirname(dot), 'remote', 'get-url', 'origin').decode().strip()
            except Unread:
                continue  # it came from nowhere
            name = re.search(r'([\w.-]+/[\w.-]+?)(?:\.git)?/?$', address)
            if name:
                found.setdefault(name[1].lower(), os.path.dirname(dot))
    return found


def lfs(path):
    """{object: bytes} of the LFS objects that the remote's branches name, from all their history."""
    if not path:
        raise Unread('no clone here')
    if git(path, 'rev-parse', '--is-shallow-repository').strip() == b'true':
        raise Unread('the clone is shallow')
    if not git(path, 'for-each-ref', '--count=1', 'refs/remotes/origin'):
        raise Unread('the clone knows no branch of its remote')
    if b'refs/heads/*:' not in git(path, 'config', '--get-all', 'remote.origin.fetch'):
        raise Unread('the clone follows only some of the branches')
    names = b''.join(line.split(b' ')[0] + b'\n' for line in git(path, 'rev-list', '--objects', '--remotes=origin').splitlines())
    kinds = [line.split() for line in git(path, 'cat-file', '--batch-check', text=names).splitlines()]
    if any(k[1] == b'missing' for k in kinds):
        raise Unread('the clone lacks some of its history')
    small = b''.join(k[0] + b'\n' for k in kinds if k[1] == b'blob' and int(k[2]) < 1024)  # every pointer is smaller
    text, at, found = git(path, 'cat-file', '--batch', text=small), 0, {}
    while at < len(text):
        end = text.index(b'\n', at)
        size = int(text[at:end].split()[2])
        pointer = POINTER.fullmatch(text, end + 1, end + 1 + size)
        if pointer:
            found[pointer[1]] = int(pointer[2])
        at = end + size + 2
    return found


def actions(reader, got, now):
    """[(name, what was used, level)] for each budget for GitHub Actions, and the lines with their details."""
    budgets, figures, details = budget.settings(got['budgets']), [], []
    for one in budgets['budget']:
        if one['source'] != 'github-actions':
            continue
        row, more, _ = budget.report({'repositories': got['repositories'], **one}, budgets['warn_at'], now)
        level = STATES.get(row[4], 'unknown')
        if level == 'enough' and not row[1].startswith('about '):
            level = 'unknown'  # fine so far, but something is missing in the sum
        if level == 'unknown':
            reader.miss(one['name'], 'the budget', 'not read in full, --details says why')
        figures.append((one['name'], row[1] + (', %s at this pace' % row[2] if row[2] else ''), level))
        details += more or ['', '%s: %s' % (row[0], row[1])]
    return figures, details


def requests(reader, got, probe):
    for path in ['rate_limit'] * LOOKS + ['repos/' + r for r in got['repositories'][:LOOKS] if probe]:
        with contextlib.suppress(budget.Failed, *ODD):  # another look may work
            core = reader.get(path).get('resources', {}).get('core')
            if core:
                reader.count(core['limit'], core['remaining'], core['reset'])
    seen = sorted(reader.counters.items(), key=lambda c: -c[1][0] / c[1][1])  # the one with the least left first
    level = 'stop' if reader.refused else judge(100 * seen[0][1][0] / seen[0][1][1], got['requests'], True) if seen else 'unknown'
    return 'requests', ' and '.join('{:,} of {:,} used until {}'.format(*c, clock(reset)) for reset, c in seen) or 'not known', level


def measure(reader, got, now, details):
    """The figures as (name, text, level), and the lines with the details."""
    figures, lines, rows, held = [], [], {}, {}
    limits = {'artifacts': got['artifacts']['limit_mb'], 'caches': got['caches']['limit_gb'], 'LFS': got['lfs']['limit_gib']}
    wanted = [k for k, v in limits.items() if details or v is not None]

    def figure(name, used, unit, whole, more=''):
        limit = limits[name]
        text = '%s%.2f %s%s' % ('' if whole and name != 'LFS' else 'at least ', used, '' if limit is None else 'of %g ' % limit, unit)
        figures.append((name, text + more, 'no limit' if limit is None else judge(100 * used / limit, got[name.lower()], whole)))

    if 'artifacts' in wanted or 'caches' in wanted:
        rows = storage(reader, got, [k for k in wanted if k != 'LFS'])
    if 'artifacts' in wanted:
        figure('artifacts', sum(row[1] or 0 for row in rows.values()) / 1e6, 'MB', all(row[1] is not None for row in rows.values()))
    if 'caches' in wanted:
        most = max(rows, key=lambda r: rows[r][2] or 0)
        figure('caches', (rows[most][2] or 0) / 1e9, 'GB', all(row[2] is not None for row in rows.values()), ' in the fullest, ' + most)
    if 'LFS' in wanted:
        here = clones(got['clones'])
        for r in got['repositories']:
            held[r] = reader.attempt('LFS', r, lambda: lfs(here.get(r.lower())))
        every = {k: v for objects in held.values() for k, v in (objects or {}).items()}  # each object once
        figure('LFS', sum(every.values()) / 2 ** 30, 'GiB', None not in held.values())
    if details:
        def cell(size, unit=1e6, name='MB'):
            return 'not read' if size is None else '%.1f %s' % (size / unit, name)
        lines += budget.markdown([['Repository', 'Artifacts', 'Caches', 'LFS, at least'], *(
            [r, 'free, as it is public' if private is False else cell(a), cell(c),
             cell(None if held[r] is None else sum(held[r].values()), 2 ** 20, 'MiB')] for r, (private, a, c) in rows.items())])
    if got['budgets']:
        more, text = actions(reader, got, now)
        figures += more
        lines += text if details else []
    figures.append(requests(reader, got, not rows))  # last, so that it counts what the others took
    return figures, lines


def line(reader, figures, now):
    out = 'GitHub allowance at %s: %s.' % (now.strftime('%Y-%m-%d %H:%M UTC'), '; '.join('%s %s' % f[:2] for f in figures))
    if reader.refused:
        out += ' GitHub refused a request for a limit, and %d more were not made: make none %s.' % (reader.not_made, reader.refused)
    if reader.unread:
        out += ' Not read, so the figures are lower bounds: %s.' % '; '.join(
            '%s (%s: %s)' % (r, ', '.join(dict.fromkeys(what)), why) for (r, why), what in reader.unread.items())
    levels = [f[2] for f in figures]
    level = 'stop' if 'stop' in levels else 'ration' if 'ration' in levels or 'unknown' in levels else 'enough'
    return out + ' Each: %s. Level: %s' % (', '.join('%s %s' % (f[0], f[2]) for f in figures), level), level


def main(argv=None, now=None):
    parser = argparse.ArgumentParser(usage=argparse.SUPPRESS, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--settings', default=SETTINGS)
    parser.add_argument('--details', action='store_true')
    args, reader = parser.parse_args(argv), Reader()
    now, own = now or dt.datetime.now(dt.timezone.utc), budget.github
    try:
        why = budget.public()  # anybody could read the answer
        if why:
            raise budget.Failed(why)
        budget.github = reader.get
        figures, details = measure(reader, settings(args.settings), now, args.details)
    except budget.Failed as e:
        print(e, file=sys.stderr)
        return 2
    finally:
        budget.github = own
    text, level = line(reader, figures, now)
    print('\n'.join([*details, *[''] * bool(details), text]))
    return int(level != 'enough')


if __name__ == '__main__':
    sys.exit(main())
