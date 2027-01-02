#!/usr/bin/env python3
"""Share the work of one repository between agents, and people, who cannot talk to each other.

    agent_claims.py claim <issue> [--hours H] [--note TEXT]       take an issue, for H hours (8)
    agent_claims.py renew <issue> [--hours H] [--note TEXT]       keep it for longer
    agent_claims.py handover <issue> --to AGENT [--note TEXT]     pass it to another agent
    agent_claims.py release <issue> [--note TEXT]                 give it back
    agent_claims.py status [<issue>] [--json]                     who holds what, or the whole history of one issue
    agent_claims.py reserve <kind> <id> [--note TEXT]             take a number or a name that nobody else may use
    agent_claims.py ready [--json]                                the open issues that can be started now

Say who you are with --as NAME or CLAIMS_AGENT.

How it works: a claim is a branch, `held/issue-<n>`, on the shared remote.  Each step is a commit on that branch, with an
empty tree and the state in its message, pushed so that it is refused if anyone else took a step first.  So of two agents
who claim an issue at once, exactly one succeeds, with no server but git.  A claim whose time has run out can be taken over
by anybody.  A reservation is a branch, `used/<kind>/<id>`, which can be made only once.

CLAIMS_REMOTE names the remote or the address that holds the branches ("origin" unless set).  A public project whose
coordination should stay private points it at a private repository.  CLAIMS_PREFIX goes in front of the branch names, so that
several projects can share that repository.  Three more settings fit it to a project's own habits:

    CLAIMS_ISSUE_BRANCH     the branch of a claim             (held/issue-{number})
    CLAIMS_RESERVE_BRANCH   the branch of a reservation       (used/{kind}/{id})
    CLAIMS_WAITS            what `ready` looks for in an issue, apart by commas  (needs, depends on, blocked by)

Exit status: 0 done, 1 an error, 2 wrong usage, 3 refused because somebody else holds it.
Python 3.9 or later and git; `ready` also needs gh.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

NAME_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}')
FIELDS = ('state', 'agent', 'until', 'note')


class Failed(Exception):
    pass


class Taken(Exception):
    pass


def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def stamp(t):
    return t.strftime('%Y-%m-%dT%H:%M:%SZ')


def moment(text):
    return datetime.datetime.strptime(text, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc)


def git(*args, check=True, stdin=None, env=None):
    r = subprocess.run(['git', *args], capture_output=True, text=True, input=stdin, env={**os.environ, **(env or {})})
    if check and r.returncode != 0:
        raise Failed('git %s: %s' % (args[0], r.stderr.strip()))
    return r


def fill(form, **parts):
    return re.sub(r'\{(\w+)\}', lambda m: parts.get(m[1], m[0]), form)


class Shared:
    """The branches that everybody sees."""

    def __init__(self):
        self.remote = os.environ.get('CLAIMS_REMOTE') or 'origin'
        self.prefix = os.environ.get('CLAIMS_PREFIX') or ''
        if self.prefix and not re.fullmatch(r'([A-Za-z0-9][A-Za-z0-9._-]*/)+', self.prefix):
            raise Failed('CLAIMS_PREFIX must be words that each end in /, such as "website/"')
        self.issue_branch = self.form('CLAIMS_ISSUE_BRANCH', 'held/issue-{number}', number='1')
        self.reserve_branch = self.form('CLAIMS_RESERVE_BRANCH', 'used/{kind}/{id}', kind='a', id='1')

    def form(self, name, default, **example):
        """The form of a branch name from the settings, refused unless it holds each part once and makes a branch."""
        form = os.environ.get(name) or default
        if any(form.count('{%s}' % k) != 1 for k in example) or git(
                'check-ref-format', 'refs/heads/' + fill(form, **example), check=False).returncode != 0 or '*' in form:
            raise Failed('%s must be a branch name that holds %s, such as %s' % (name, ' and '.join('{%s}' % k for k in example), default))
        return form

    def claim(self, issue):
        return fill(self.issue_branch, number=str(issue))

    def tips(self, pattern):
        """{branch without the prefix: commit}, read from the remote and fetched."""
        full = 'refs/heads/%s%s' % (self.prefix, pattern)
        out = {}
        for s in git('ls-remote', self.remote, full).stdout.splitlines():
            sha, ref = s.split('\t')
            out[ref[len('refs/heads/' + self.prefix):]] = sha
        if out:
            git('fetch', '--quiet', '--no-tags', '--no-write-fetch-head', self.remote, *sorted(set(out.values())))
        return out

    def add(self, branch, parent, message, agent):
        """Put a commit on the branch, on top of `parent` (None: the branch must not exist).  Taken if somebody was first."""
        who = {'GIT_%s_%s' % (role, k): v for role in ('AUTHOR', 'COMMITTER') for k, v in
               (('NAME', agent), ('EMAIL', 'coordination@localhost'), ('DATE', stamp(now())))}
        tree = git('mktree', stdin='').stdout.strip()
        sha = git('commit-tree', tree, *(['-p', parent] if parent else []), stdin=message, env=who).stdout.strip()
        ref = 'refs/heads/%s%s' % (self.prefix, branch)
        r = git('push', '--porcelain', '--force-with-lease=%s:%s' % (ref, parent or ''), self.remote, '%s:%s' % (sha, ref),
                check=False)
        if r.returncode != 0:
            if re.search(r'stale info|fetch first|already exists|non-fast-forward|cannot lock ref|failed to update ref',
                         r.stdout + r.stderr):
                raise Taken('somebody else took a step on %s first' % branch)
            raise Failed('the push of %s failed: %s' % (branch, (r.stderr or r.stdout).strip()[-400:]))
        return sha


# ---- claims -----------------------------------------------------------------------------------------------------------
def compose(issue, state, agent, until=None, note=None):
    values = dict(state=state, agent=agent, until=stamp(until) if until else None, note=' '.join((note or '').split()))
    return 'issue %d %s\n\n%s\n' % (issue, {'held': 'held', 'released': 'given back'}[state],
                                   '\n'.join('%s: %s' % (k, values[k]) for k in FIELDS if values[k]))


def understand(message):
    """The state in a commit's message.  A message that is not ours reads as held by nobody known, never as free."""
    found = dict(re.findall(r'^(%s): (.*)$' % '|'.join(FIELDS), message, re.M))
    if found.get('state') not in ('held', 'released') or not found.get('agent'):
        return dict(state='unreadable', agent='?')
    if found['state'] == 'held':
        try:
            moment(found.get('until', ''))
        except ValueError:
            return dict(state='unreadable', agent=found['agent'])
    return found


def message_of(sha):
    return git('log', '-1', '--format=%B', sha).stdout


def current(shared, issue):
    """(the claim's tip or None, its state)"""
    sha = shared.tips(shared.claim(issue)).get(shared.claim(issue))
    return sha, understand(message_of(sha)) if sha else dict(state='free')


def expired(claim):
    return claim['state'] == 'held' and moment(claim['until']) <= now()


def described(claim):
    if claim['state'] == 'held':
        return '%s by %s until %s' % ('EXPIRED, held' if expired(claim) else 'held', claim['agent'], claim['until'])
    return '%s by %s' % (claim['state'], claim['agent']) if claim.get('agent') else claim['state']


def mine(shared, issue, agent):
    sha, claim = current(shared, issue)
    if claim['state'] != 'held' or claim['agent'] != agent:
        raise Taken('#%d is not yours: %s' % (issue, described(claim)))
    return sha, claim


def claim(shared, a):
    sha, was = current(shared, a.issue)
    if was['state'] == 'unreadable' or (was['state'] == 'held' and not expired(was)):
        raise Taken('#%d is %s' % (a.issue, described(was)))
    until = now() + datetime.timedelta(hours=a.hours)
    shared.add(shared.claim(a.issue), sha, compose(a.issue, 'held', a.agent, until, a.note), a.agent)
    print('claimed #%d for %s until %s%s' % (a.issue, a.agent, stamp(until),
                                            ' (taken over from %s)' % was['agent'] if was['state'] == 'held' else ''))


def renew(shared, a):
    sha, was = mine(shared, a.issue, a.agent)
    until = now() + datetime.timedelta(hours=a.hours)
    shared.add(shared.claim(a.issue), sha, compose(a.issue, 'held', a.agent, until, a.note or was.get('note')), a.agent)
    print('renewed #%d for %s until %s' % (a.issue, a.agent, stamp(until)))


def handover(shared, a):
    sha, _ = mine(shared, a.issue, a.agent)
    until = now() + datetime.timedelta(hours=a.hours)
    shared.add(shared.claim(a.issue), sha, compose(a.issue, 'held', a.to, until, a.note), a.agent)
    print('handed #%d from %s to %s until %s' % (a.issue, a.agent, a.to, stamp(until)))


def release(shared, a):
    sha, _ = mine(shared, a.issue, a.agent)
    shared.add(shared.claim(a.issue), sha, compose(a.issue, 'released', a.agent, None, a.note), a.agent)
    print('released #%d' % a.issue)


def claims(shared):
    """{issue: its state} for every claim there is."""
    out = {}
    before, after = shared.issue_branch.split('{number}')
    for b, sha in shared.tips(shared.claim('*')).items():
        m = re.fullmatch(re.escape(before) + r'(\d+)' + re.escape(after), b)
        if m:
            out[int(m[1])] = understand(message_of(sha))
    return out


def status(shared, a):
    if a.issue is None:
        rows = sorted((n, c) for n, c in claims(shared).items() if c['state'] != 'released'
                      and (not a.of or c['state'] == 'unreadable' or c['agent'] == a.of))
        if a.json:
            print(json.dumps([dict(c, issue=n, expired=expired(c)) for n, c in rows], indent=1))
        else:
            print('\n'.join('#%-6d %s%s' % (n, described(c), ': ' + c['note'] if c.get('note') else '') for n, c in rows)
                  or ('%s holds nothing' % a.of if a.of else 'nothing is claimed'))
        return
    sha, _ = current(shared, a.issue)
    steps = []
    for s in git('log', '--format=%H%x09%cI', sha).stdout.splitlines() if sha else []:
        one, at = s.split('\t')
        steps.append(dict(understand(message_of(one)), at=at))
    if a.json:
        print(json.dumps(steps, indent=1))
    else:
        print('\n'.join('%s  %s%s' % (c['at'], described(c) if i == 0 else '%s by %s' % (c['state'], c['agent']),
                                      ': ' + c['note'] if c.get('note') else '') for i, c in enumerate(steps))
              or '#%d was never claimed' % a.issue)


def reserve(shared, a):
    for s in (a.kind, a.id):
        if not NAME_RE.fullmatch(s) or s.endswith('.lock') or '..' in s:
            raise Failed('%r cannot be reserved: use letters, digits, ".", "_" and "-"' % s)
    branch = fill(shared.reserve_branch, kind=a.kind, id=a.id)
    message = 'reserve %s %s\n\nagent: %s\n%s' % (a.kind, a.id, a.agent, 'note: %s\n' % ' '.join(a.note.split()) if a.note
                                                 else '')
    try:
        shared.add(branch, None, message, a.agent)
    except Taken:
        raise Taken('%s %s is reserved already' % (a.kind, a.id))
    print('reserved %s %s for %s' % (a.kind, a.id, a.agent))


# ---- what can start ---------------------------------------------------------------------------------------------------
def needs(body):
    """The issues that an issue waits for: every #n on a line that begins with one of the words of CLAIMS_WAITS, and in the
    section under such a heading."""
    words = [w.strip() for w in (os.environ.get('CLAIMS_WAITS') or 'needs, depends on, blocked by').split(',')]
    waits = re.compile(r'^\W*(?:%s)(?!\w)(.*)$' % '|'.join(re.escape(w) for w in words if w), re.I)
    out, inside = set(), False
    for line in (body or '').splitlines():
        m = waits.match(line)
        if line.lstrip().startswith('#') and re.match(r'\s*#+\s', line):
            inside = bool(m)
        if m or inside:
            out |= {int(n) for n in re.findall(r'(?<![\w/])#(\d+)\b', m.group(1) if m else line)}
    return out


def ready(shared, a):
    r = subprocess.run(['gh', 'api', '--paginate', 'repos/{owner}/{repo}/issues?state=open&per_page=100', '--jq',
                        '.[] | select(.pull_request == null) | {number, title, body} | @json'], capture_output=True, text=True)
    if r.returncode != 0:
        raise Failed('GitHub could not be asked for the open issues: %s' % r.stderr.strip()[:200])
    issues = {i['number']: i for i in map(json.loads, filter(None, r.stdout.splitlines()))}
    held = {n for n, c in claims(shared).items() if c['state'] == 'unreadable' or (c['state'] == 'held' and not expired(c))}
    rows = [i for n, i in sorted(issues.items()) if n not in held and not (needs(i['body']) - {n}) & set(issues)]
    if a.json:
        print(json.dumps([dict(issue=i['number'], title=i['title']) for i in rows], indent=1))
    else:
        print('\n'.join('#%-6d %s' % (i['number'], i['title']) for i in rows) or 'nothing can start now')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--as', dest='agent', default=os.environ.get('CLAIMS_AGENT'), metavar='NAME', help='who you are')
    sub = ap.add_subparsers(dest='what', required=True)
    for f in (claim, renew, handover, release):
        p = sub.add_parser(f.__name__)
        p.set_defaults(run=f)
        p.add_argument('issue', type=int)
        p.add_argument('--note')
        if f is not release:
            p.add_argument('--hours', type=float, default=8)
        if f is handover:
            p.add_argument('--to', required=True)
    p = sub.add_parser('status')
    p.set_defaults(run=status)
    p.add_argument('issue', type=int, nargs='?')
    p.add_argument('--of', metavar='NAME', help='only what this agent holds')
    p.add_argument('--json', action='store_true')
    p = sub.add_parser('reserve')
    p.set_defaults(run=reserve)
    p.add_argument('kind')
    p.add_argument('id')
    p.add_argument('--note')
    p = sub.add_parser('ready')
    p.set_defaults(run=ready)
    p.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    if getattr(a, 'of', None) is not None and (not a.of or a.issue is not None):
        ap.error('--of needs a name, and no issue beside it')
    if a.run not in (status, ready):
        for name in filter(None, (a.agent, getattr(a, 'to', None))):
            if not NAME_RE.fullmatch(name):
                ap.error('%r is not a name: use letters, digits, ".", "_" and "-", at most 64' % name)
        if not a.agent:
            ap.error('say who you are, with --as NAME or CLAIMS_AGENT')
    if not 0 < getattr(a, 'hours', 1) <= 168:
        ap.error('--hours must be more than 0 and at most 168')
    try:
        a.run(Shared(), a)
        return 0
    except Taken as e:
        print('refused: %s' % e, file=sys.stderr)
        return 3
    except Failed as e:
        print('agent_claims: %s' % e, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
