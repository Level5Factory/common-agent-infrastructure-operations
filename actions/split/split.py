"""Split: cut a long build or test run into slots of about 50 minutes or less, each on a machine of its own choosing, and
check at the end that every slot ran and passed (docs/split.md).

    split.py plan SETTINGS [--avoid MACHINE]... [--only PART[:PIECE]]...
        prints the plan as JSON: the slots, each with its wave, its machine and the parts it runs, and the minutes that the
        split costs beside one whole run.  --avoid moves every slot off a machine (out of free minutes, or it does not
        start) to the next that its parts accept; --only keeps the parts named, or a piece of one (to run again those
        that did not report).  A slot is named for what it runs, which --avoid can change by packing parts onto one
        machine; the plan also holds the whole run's list of what must report ("needs"), which check holds the results
        to, whatever slot ran them.
    split.py run PLAN SLOT [--out DIR]
        runs one slot's parts in order, from the repository's root, and writes DIR/slot-<SLOT>.json with how each ended
    split.py check PLAN DIR
        reads every slot-*.json under DIR (the artifacts of every run, gathered, earlier runs' included) and fails unless
        each part and piece of the whole run passed, and each result that must match exactly was given and matches,
        across the machines and processors that made it; a plan that holds nothing fails

SETTINGS is a TOML or JSON file:

    slot_minutes = 50            # the most that one slot runs
    setup_minutes = 4            # what each slot adds to set itself up (checkout, packages)
    machines = ["service", "hosted", "self-hosted"]    # the order in which slots take them
    [machine.hosted]
    runs_on = "ubuntu-latest"
    arch = "x64"
    [[part]]
    name = "suite"               # unique
    minutes = 41                 # from an earlier run's timings
    command = "make test"
    after = []                   # parts that must have run first (in an earlier wave)
    together = ""                # parts with the same name here run in one slot, in the order given (timings compared)
    resume = false               # a part longer than a slot that carries on from a saved point: cut into pieces, one a
                                 # slot, each told SPLIT_PIECE and SPLIT_PIECES, in waves one after the other
    machines = []                # the machines it may run on, in order; empty for any
    cross = []                   # further machines that run it again: its digest ($SPLIT_DIGEST) must match on each
                                 # (not with resume; each machine of another processor than the part's own)

A part's name is letters, digits, '_' and '-'.  A piece of a part that resumes finds what the piece before saved in the
folder $SPLIT_STATE, which the workflow carries from one wave to the next.

As an action (actions/split/action.yml) it takes its inputs from the environment.  The standard library only (tomllib
from Python 3.11)."""
import glob
import hashlib
import json
import shutil
import math
import os
import platform
import re
import subprocess
import sys

DEFAULTS = {'slot_minutes': 50, 'setup_minutes': 4}
NAME = re.compile(r'[A-Za-z0-9_-]+')
MOST_WAVES = 3                                  # the action has an output for three waves


class SplitError(Exception):
    pass


def load(path):
    with open(path, 'rb') as f:
        data = f.read()
    if path.endswith('.json'):
        return json.loads(data)
    import tomllib
    return tomllib.loads(data.decode('utf-8'))


def _units(parts, slot):
    """Parts grouped into the units that cannot be parted: those with the same `together` are one unit."""
    for p in parts:
        if not isinstance(p.get('name'), str) or not NAME.fullmatch(p['name']):
            raise SplitError('a part needs a name of letters, digits, _ and -: %r' % (p.get('name'),))
        if p['name'] == 'none':
            raise SplitError('a part may not be named none: the workflow keeps that name for a wave with no slot')
        if not isinstance(p.get('command'), str) or not p['command'].strip():
            raise SplitError('%s has no command' % p['name'])
        if isinstance(p.get('minutes', 0), bool) or not isinstance(p.get('minutes', 0), (int, float)):
            raise SplitError('%s gives its minutes as %r, not as a number' % (p['name'], p.get('minutes')))
        for key in ('after', 'machines', 'cross'):
            if not isinstance(p.get(key, []), list):
                raise SplitError('%s gives %s as %r, not as a list' % (p['name'], key, p.get(key)))
        if p.get('resume') and p.get('cross'):
            raise SplitError('%s carries on from a saved point and runs again on another machine: each machine would need '
                             'its own saved points; give it one or the other' % p['name'])
    names = [p['name'] for p in parts]
    if len(set(names)) != len(names):
        raise SplitError('a part is named twice')
    known = set(names)
    units, by_group = [], {}
    for p in parts:
        for a in p.get('after', []):
            if a not in known:
                raise SplitError('%s runs after %s, which is no part' % (p['name'], a))
        if p.get('minutes', 0) <= 0:
            raise SplitError('%s has no minutes: give the time it took last' % p['name'])
        g = p.get('together') or ''
        if g and g in by_group:
            u = by_group[g]
        else:
            u = {'parts': [], 'minutes': 0.0, 'after': set(), 'machines': None, 'resume': False}
            units.append(u)
            if g:
                by_group[g] = u
        u['parts'].append(p)
        u['minutes'] += p['minutes']
        u['after'] |= set(p.get('after', []))
        ms = list(p.get('machines') or [])
        if ms:
            u['machines'] = [m for m in (u['machines'] or ms) if m in ms]
            if not u['machines']:
                raise SplitError('the parts of %s accept no machine in common' % (g or p['name']))
        u['resume'] = u['resume'] or bool(p.get('resume'))
        if g and p.get('cross'):
            raise SplitError('%s runs with %s, whose timings are compared in one slot: it cannot run again alone '
                             'elsewhere; give cross to a part of its own' % (p['name'], g))
    for u in units:
        if u['minutes'] > slot and (len(u['parts']) > 1 or not u['resume']):
            raise SplitError('%s takes %g minutes, more than a slot (%g), and cannot carry on from a saved point: give it '
                             'resume = true, or cut it' % ('+'.join(p['name'] for p in u['parts']), u['minutes'], slot))
        inside = [p['name'] for p in u['parts']]
        for k, p in enumerate(u['parts']):
            later = set(p.get('after', [])) & set(inside[k:])
            if later:
                raise SplitError('%s runs after %s, which comes later in its together group: put them in that order'
                                 % (p['name'], ', '.join(sorted(later))))
        u['after'] -= set(inside)
    return units


def _machine(accepted, order, avoid):
    for m in order:
        if m not in avoid and (accepted is None or m in accepted):
            return m
    raise SplitError('no machine is left for a slot that accepts %s' % (', '.join(accepted) if accepted else 'any'))


def plan(settings, avoid=(), only=()):
    s = dict(DEFAULTS, **settings)
    try:
        slot, setup = float(s['slot_minutes']), float(s['setup_minutes'])
    except (TypeError, ValueError):
        raise SplitError('slot_minutes and setup_minutes are numbers of minutes') from None
    if not slot > 0 or setup < 0:
        raise SplitError('slot_minutes must be above 0 and setup_minutes at least 0')
    order = list(s.get('machines') or [])
    if not order:
        raise SplitError('machines names none')
    info = s.get('machine', {})
    parts = list(s.get('part', []))
    if not parts:
        raise SplitError('no part to run')
    for p in parts:
        for m in list(p.get('machines') or []) + list(p.get('cross') or []):
            if m not in order:
                raise SplitError('%s names the machine %s, which machines does not list' % (p.get('name'), m))
    for m in avoid:
        if m not in order:
            raise SplitError('--avoid names the machine %s, which machines does not list' % m)
    units = _units(parts, slot)
    want = set(only)

    def kept(u, i):                     # a run again with --only: only its slots must find a machine off --avoid
        return not want or any(p['name'] in want or '%s:%d' % (p['name'], i + 1) in want for p in u['parts'])
    # waves: a unit runs in the wave after the last of the parts it waits for; pieces of a long part, one wave each
    done_in, pending = {}, list(units)
    while pending:
        ready = [u for u in pending if all(a in done_in for a in u['after'])]
        if not ready:
            raise SplitError('the parts wait for one another in a circle')
        for u in ready:
            u['wave'] = max([done_in[a] + 1 for a in u['after']] + [0])
            pieces = max(1, math.ceil(u['minutes'] / slot)) if u['resume'] and len(u['parts']) == 1 else 1
            u['pieces'] = pieces
            for p in u['parts']:
                done_in[p['name']] = u['wave'] + pieces - 1
            pending.remove(u)
    slots = []
    for w in range(max(u['wave'] + u['pieces'] for u in units)):
        # first fit, longest first, among the units of this wave on the same machine
        todo = []
        for u in units:
            for i in range(u['pieces']):
                if u['wave'] + i == w and kept(u, i):       # with --only, the parts named alone are packed
                    todo.append((u, i))
        todo.sort(key=lambda x: -x[0]['minutes'] / x[0]['pieces'])
        mine = []
        for u, i in todo:
            m = _machine(u['machines'], order, avoid)
            for p in u['parts']:
                for c in p.get('cross', []):
                    if c in avoid:
                        raise SplitError('%s must be compared on %s, which is avoided: the comparison cannot be made'
                                         % (p['name'], c))
                    if not info.get(c, {}).get('arch') or not info.get(m, {}).get('arch'):
                        raise SplitError('%s is compared on %s: give both %s and %s their arch, so that the plan '
                                         'knows they are other processors' % (p['name'], c, m, c))
                    if c == m or info[c]['arch'] == info[m]['arch']:
                        raise SplitError('%s runs on %s and again on %s, one processor: the comparison proves nothing'
                                         % (p['name'], m, c))
            share = u['minutes'] / u['pieces']
            box = next((b for b in mine if b['machine'] == m and b['minutes'] + share <= slot + 1e-9 and u['pieces'] == 1
                        and not b['piece']), None)
            run = [dict(name=p['name'], command=p['command'], piece=i + 1, pieces=u['pieces']) for p in u['parts']]
            if box is None:
                box = {'wave': w, 'machine': m, 'minutes': 0.0, 'parts': [], 'piece': u['pieces'] > 1}
                mine.append(box)
            box['minutes'] += share
            box['parts'] += run
        slots += mine
        for u, i in todo:                                   # the runs again on other machines, for a digest to compare
            for p in u['parts']:
                for m in p.get('cross', []):
                    slots.append({'wave': w, 'machine': m, 'minutes': p['minutes'], 'piece': False,
                                  'parts': [dict(name=p['name'], command=p['command'], piece=1, pieces=1)],
                                  'cross': True})
    needs = []                  # the whole run's, whatever --only packs
    for u in units:
        for i in range(u['pieces']):
            for p in u['parts']:
                needs.append({'part': p['name'], 'piece': i + 1, 'pieces': u['pieces'], 'on': '',
                              'digest': bool(p.get('cross')) and i + 1 == u['pieces']})
                needs += [{'part': p['name'], 'piece': 1, 'pieces': 1, 'on': c, 'digest': True}
                          for c in (p.get('cross') or []) if i + 1 == u['pieces']]
    for b in slots:
        # a slot's name is what it runs (check holds results to parts and pieces, whatever slot ran them); a long one
        # keeps its first part's name and a digest of the rest, as it names files and artifacts
        name = '.'.join('%s%s' % (x['name'], '-%dof%d' % (x['piece'], x['pieces']) if x['pieces'] > 1 else '')
                        for x in b['parts']) + ('-on-%s' % b['machine'] if b.get('cross') else '')
        if len(name) > 60:
            name = '%s-and-%d-more-%s' % (b['parts'][0]['name'][:30], len(b['parts']) - 1,
                                          hashlib.sha256(name.encode()).hexdigest()[:10])
        b['slot'] = name
        b['restore'] = ''
        m = info.get(b['machine'], {})
        b['runs_on'] = m.get('runs_on', b['machine'])
        b['arch'] = m.get('arch', '')
        b['minutes'] = round(b['minutes'], 1)
        b['timeout'] = int(math.ceil(b['minutes'] + setup)) + 10
    for b in slots:                                     # a later piece restores what the piece before saved
        x = b['parts'][0]
        if b['piece'] and x['piece'] > 1:
            b['restore'] = next((c['slot'] for c in slots if c['piece'] and c['parts'][0]['name'] == x['name']
                                 and c['parts'][0]['piece'] == x['piece'] - 1), '')  # --only of it is refused below
    if only:
        known = {x['part'] for x in needs} | {'%s:%d' % (x['part'], x['piece']) for x in needs}
        if not want <= known:
            raise SplitError('--only names what the plan has not: %s' % ', '.join(sorted(want - known)))
        cut = {x['part'] for x in needs if x['pieces'] > 1}
        piece = sorted(w for w in want if ':' in w and w.split(':')[0] in cut)
        if piece:
            raise SplitError('--only names a piece (%s) of a part that carries on from a saved point: each piece '
                             'needs what the pieces before saved in the same run; run the part again whole'
                             % ', '.join(piece))
    if not slots:
        raise SplitError('the plan holds no slot')
    whole = sum(p['minutes'] for p in parts) + setup
    split = sum(b['minutes'] + setup for b in slots)
    return {'slot_minutes': slot, 'waves': max([b['wave'] for b in slots], default=-1) + 1, 'slots': slots,
            'needs': needs, 'partial': bool(only), 'sha': os.environ.get('GITHUB_SHA', ''),
            'run': os.environ.get('GITHUB_RUN_ID', ''),
            'minutes': {'whole': round(whole, 1), 'split': round(split, 1), 'longest_wait': round(
                sum(max([b['minutes'] for b in slots if b['wave'] == w], default=0) + setup
                    for w in {b['wave'] for b in slots}), 1)}}


def run(plan_, slot, out='split-out'):
    """Runs the slot's parts in order; a part that fails ends the slot.  Gives the slot's status."""
    b = next((x for x in plan_['slots'] if x['slot'] == slot), None)
    if b is None:
        raise SplitError('the plan has no slot %s' % slot)
    os.makedirs(out, exist_ok=True)
    got = {'slot': slot, 'machine': b['machine'], 'arch': os.environ.get('SPLIT_ARCH', b.get('arch', '')),
           'processor': _family(platform.machine()),
           'status': 'passed', 'parts': {}, 'sha': os.environ.get('GITHUB_SHA', ''),
           'run': os.environ.get('GITHUB_RUN_ID', ''), 'attempt': int(os.environ.get('GITHUB_RUN_ATTEMPT') or 0)}
    for p in b['parts']:
        digest = os.path.abspath(os.path.join(out, 'digest-%s-%s' % (_file(slot), p['name'])))
        state = os.path.abspath(os.path.join(os.environ.get('SPLIT_STATE_ROOT') or 'split-state', p['name']))
        os.makedirs(state, exist_ok=True)
        if os.path.exists(digest):
            os.remove(digest)                            # a digest of an earlier run here is no digest of this one
        own = {k: v for k, v in os.environ.items() if not k.startswith('SPLIT_IN_') and k != 'SCRIPT'}  # not the action's
        env = dict(own, SPLIT_PIECE=str(p['piece']), SPLIT_PIECES=str(p['pieces']), SPLIT_DIGEST=digest,
                   SPLIT_STATE=state)
        code = subprocess.call(['bash', '-eo', 'pipefail', '-c', p['command']], env=env)
        rec = {'status': 'passed' if code == 0 else 'failed', 'piece': p['piece'], 'pieces': p['pieces'],
               'on': b['machine'] if b.get('cross') else ''}
        if os.path.exists(digest):
            with open(digest, encoding='utf-8') as f:
                rec['digest'] = f.read().strip()
        got['parts'][p['name']] = rec
        if b.get('piece'):                               # what this piece saved, alone, for the next piece's slot
            keep = os.path.join(os.environ.get('SPLIT_STATE_OUT') or 'split-state-out', p['name'])
            shutil.rmtree(keep, ignore_errors=True)
            shutil.copytree(state, keep, symlinks=True)   # a link is kept as a link, not followed
        if code:
            got['status'] = 'failed'
            break
    with open(os.path.join(out, 'slot-%s.json' % _file(slot)), 'w', encoding='utf-8') as f:
        json.dump(got, f, indent=1)
    return 0 if got['status'] == 'passed' else 1


def _family(name):
    """One name for a processor family, whatever the system calls it (x86_64 and AMD64, aarch64 and arm64)."""
    n = name.lower()
    return {'amd64': 'x86_64', 'x64': 'x86_64', 'arm64': 'aarch64'}.get(n, n)


def _file(name):
    return re.sub(r'[^A-Za-z0-9._-]', '_', name)


def check(plan_, folder):
    """What is wrong, as lines: a part or piece of the whole run that did not report or did not pass, a digest that
    was not given where one must be compared, digests that differ.  Results are held to the whole run's needs, so a run
    of some slots again (--only) passes only with the earlier runs' results gathered beside its own."""
    needs = plan_.get('needs') or []
    if not needs:
        return ['the plan holds nothing to check']
    sha, here = plan_.get('sha', ''), plan_.get('run', '')
    got, wrong = {}, []         # (part, piece, pieces, on): this run's result first, then the earlier run's; within a
    # run, the latest attempt, so that an older attempt fills in only for a result that the latest lacks
    for path in sorted(glob.glob(os.path.join(folder, '**', 'slot-*.json'), recursive=True)):
        with open(path, encoding='utf-8') as f:
            r = json.load(f)
        if sha and r.get('sha') != sha:
            wrong.append('slot %s of run %s is of another commit (%s), and does not count' % (
                r.get('slot'), r.get('run') or '?', (r.get('sha') or '?')[:12]))
            continue
        rank = (r.get('run', '') == here, r.get('attempt', 0))
        for name, rec in (r.get('parts') or {}).items():
            key = (name, rec.get('piece', 1), rec.get('pieces', 1), rec.get('on', ''))
            old = got.get(key)
            if old is None or rank > old[3] or (rank == old[3] and rec.get('status') != 'passed'):  # a tie: the failure
                got[key] = (rec, r.get('machine'), (r.get('arch'), r.get('processor', '')), rank)
    digests = {}
    for n in needs:
        where = '%s%s%s' % (n['part'], ' piece %d of %d' % (n['piece'], n['pieces']) if n['pieces'] > 1 else '',
                            ' on %s' % n['on'] if n['on'] else '')
        hit = got.get((n['part'], n['piece'], n['pieces'], n['on']))
        if hit is None:
            wrong.append('%s did not report: it was cancelled, never started or lost' % where)
            continue
        rec, machine, arch, _ = hit
        if rec.get('status') != 'passed':
            wrong.append('%s failed' % where)
        elif n['digest']:
            if not rec.get('digest'):
                wrong.append('%s gave no digest ($SPLIT_DIGEST), and its result must be compared' % where)
            else:
                digests.setdefault(n['part'], []).append((rec['digest'], machine, arch))
    for name, ds in digests.items():
        if len({d for d, _, _ in ds}) > 1:
            wrong.append('part %s gave different results: %s' % (name, ', '.join('%s on %s %s' % (d[:12], m, a[0])
                                                                            for d, m, a in ds)))
        seen = [_family(a[1]) for _, _, a in ds if a[1]]
        if len(ds) > 1 and len(seen) == len(ds) and len(set(seen)) == 1:   # the processor the runner reported, not the settings
            wrong.append('part %s was compared on one processor (%s) only: give each machine its true arch'
                         % (name, seen[0]))
    return wrong


def action(env=os.environ):
    """The action's step: the inputs come from the environment, never into a script, and plan writes the waves' matrices
    to $GITHUB_OUTPUT (a wave with no slot gets one that does nothing, as a matrix may not be empty)."""
    do = env.get('SPLIT_IN_DO', '')
    if do == 'plan':
        p = plan(load(env.get('SPLIT_IN_SETTINGS') or 'split.toml'), env.get('SPLIT_IN_AVOID', '').split(), env.get('SPLIT_IN_ONLY', '').split())
        waves = int(env.get('SPLIT_IN_WAVES') or 2)
        if waves > MOST_WAVES:
            raise SplitError('the action runs at most %d waves, not %d' % (MOST_WAVES, waves))
        if p['waves'] > waves:
            raise SplitError('the plan has %d waves and the workflow runs %d: add a job for each further wave'
                             % (p['waves'], waves))
        with open(env.get('SPLIT_IN_PLAN') or 'plan.json', 'w', encoding='utf-8') as f:
            json.dump(p, f, indent=1)
        print(json.dumps(p['minutes']))
        with open(env['GITHUB_OUTPUT'], 'a', encoding='utf-8') as f:
            for w in range(MOST_WAVES):
                slots = [b for b in p['slots'] if b['wave'] == w] or [{'slot': 'none', 'runs_on': env.get('SPLIT_IN_CONTROL') or
                                                                       'ubuntu-latest', 'timeout': 10}]
                f.write('wave%d=%s\n' % (w, json.dumps({'include': slots}, separators=(',', ':'))))
        return 0
    if do == 'run':
        return run(load(env.get('SPLIT_IN_PLAN') or 'plan.json'), env.get('SPLIT_IN_SLOT', ''), 'split-out')
    if do == 'check':
        return main(['check', env.get('SPLIT_IN_PLAN') or 'plan.json', env.get('SPLIT_IN_GATHERED') or 'gathered'])
    raise SplitError('do is plan, run or check, not %r' % do)


def main(argv):
    try:
        if argv == ['action']:
            return action()
        if argv[:1] == ['plan'] and len(argv) >= 2:
            got = {'--avoid': [], '--only': []}
            rest = argv[2:]
            while rest:
                if rest[0] not in got or len(rest) < 2:
                    raise SplitError('plan takes --avoid MACHINE and --only PART, not %s' % ' '.join(rest[:2]))
                got[rest[0]].append(rest[1])
                rest = rest[2:]
            avoid, only = got['--avoid'], got['--only']
            print(json.dumps(plan(load(argv[1]), avoid, only), indent=1))
            return 0
        if argv[:1] == ['run'] and len(argv) in (3, 5):
            if len(argv) == 5 and argv[3] != '--out':
                raise SplitError('run takes PLAN SLOT and --out FOLDER, not %s' % ' '.join(argv[3:]))
            return run(load(argv[1]), argv[2], argv[4] if len(argv) == 5 else 'split-out')
        if argv[:1] == ['check'] and len(argv) == 3:
            wrong = check(load(argv[1]), argv[2])
            for w in wrong:
                print(w)
            if not wrong:
                print('every part of the run reported and passed')
            return 1 if wrong else 0
    except SplitError as e:
        print('split: %s' % e, file=sys.stderr)
        return 2
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
