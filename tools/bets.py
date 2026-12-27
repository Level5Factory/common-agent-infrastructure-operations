#!/usr/bin/env python3
"""Keep track of changes that should improve something, until somebody has looked whether they did.

    bets.py [FILE]             what is due today, and what is wrong in the file (bets.toml).  Nothing if there is nothing to do
    bets.py [FILE] --score     how many came out as expected

A bet is written down before the change, with a number that shows how things are, the number that you expect and the day to
look.  After the look it gets the number that was found, and what follows from that.  It has one look, or a second one if the first
was unclear.  --day YYYY-MM-DD takes another day than today.
Ends with 0, with 1 when the file breaks a rule, and with 2 when it can't be read.  Python 3.11 or later.  See docs/improving.md.
"""
import argparse
import datetime
import re
import sys
import tomllib

BEFORE = {'what': str, 'because': str, 'count': str, 'before': str, 'expect': str, 'since': datetime.date, 'look': datetime.date}
AFTER = {'found': str, 'result': ('held', 'failed', 'unclear'), 'then': ('kept', 'changed', 'taken out', 'longer')}
MAY = {'watch': str, 'again': datetime.date}
MOST = 5  # bets that are open at once, unless `most` says otherwise


def fits(value, kind):
    if isinstance(kind, tuple):
        return value in kind
    return type(value) is kind and (kind is not str or bool(value.strip()))


def wanted(kind):
    return {str: 'a text', datetime.date: 'a day, such as 2030-01-07, without quotes'}.get(kind) or 'one of these: ' + ', '.join(kind)


def is_open(bet):
    return 'found' not in bet or bet.get('then') == 'longer'


def wrong(bet):
    """What is wrong with this one."""
    known = {**BEFORE, **AFTER, **MAY}
    out = ['`%s` is missing' % k for k in BEFORE if k not in bet]
    out += ['`%s` is no name that this tool knows' % k for k in bet if k not in known]
    out += ['`%s` must be %s' % (k, wanted(known[k])) for k in bet if k in known and not fits(bet[k], known[k])]
    out += ['`%s` holds no number' % k for k in ('before', 'expect', 'found') if fits(bet.get(k), str) and not re.search('[0-9]', bet[k])]
    if out:
        return out
    days = [bet[k] for k in ('since', 'look', 'again') if k in bet]
    if any(a >= b for a, b in zip(days, days[1:])):
        out.append('its days must follow each other: `since`, `look`, `again`')
    looked = [k for k in AFTER if k in bet]
    if looked and len(looked) < len(AFTER):
        out.append('a look needs all of these: ' + ', '.join('`%s`' % k for k in AFTER))
    elif looked:
        if bet['result'] == 'unclear' and bet['then'] == 'longer' and 'again' not in bet:
            out.append('`then = "longer"` needs `again`, the day of the second look')
        if bet['then'] == 'longer' and bet['result'] != 'unclear':
            out.append('only an unclear result is looked at again')
        if bet['result'] == 'failed' and bet['then'] == 'kept':
            out.append('it failed, so it is changed or taken out, and not kept')
    elif 'again' in bet:
        out.append('`again` is for a second look, after a first one that was unclear')
    return out


def due(bet, day):
    return is_open(bet) and bet['again' if 'found' in bet else 'look'] <= day


def score(bets):
    done = [bet for bet in bets if not is_open(bet)]
    count = {k: sum(bet['result'] == k for bet in done) for k in AFTER['result']}
    gone = sum(bet['then'] == 'taken out' for bet in done)
    return '%d looked at: %d held, %d failed, %d unclear. %d taken out. %d open.' % (len(done), *count.values(), gone, len(bets) - len(done))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('file', nargs='?', default='bets.toml')
    parser.add_argument('--score', action='store_true')
    parser.add_argument('--day', type=datetime.date.fromisoformat, default=datetime.date.today())
    options = parser.parse_args(argv)
    try:
        with open(options.file, 'rb') as f:
            said = tomllib.load(f)
    except (OSError, ValueError) as e:
        print('bets: %s cannot be read: %s' % (options.file, e), file=sys.stderr)
        return 2
    bets, most = said.get('bet', []), said.get('most', MOST)
    if set(said) - {'bet', 'most'} or type(most) is not int or most < 1 or type(bets) is not list or not all(isinstance(bet, dict) for bet in bets):
        print('bets: %s holds [[bet]] entries, and before them perhaps `most`, a number from 1 on' % options.file, file=sys.stderr)
        return 2
    faults = ['bet %d%s: %s' % (i, ', ' + bet['what'] if fits(bet.get('what'), str) else '', fault) for i, bet in enumerate(bets, 1) for fault in wrong(bet)]
    now = sum(map(is_open, bets))
    if now > most:
        faults.append('%d bets are open, and not more than %d may be: look at one or drop it first' % (now, most))
    print('\n'.join(faults), end='\n' * bool(faults))
    if options.score and not faults:
        print(score(bets))
    elif not options.score:
        for i, bet in enumerate(bets, 1):
            if not wrong(bet) and due(bet, options.day):
                last = 'found' in bet
                print('Due: bet %d, %s\n  count: %s\n  before: %s\n  expected: %s%s\n  %s' % (
                    i, bet['what'], bet['count'], bet['before'], bet['expect'], '\n  watch: ' + bet['watch'] if 'watch' in bet else '',
                    'Second and last look, after "%s". Then replace `found`, `result` and `then`.' % bet['found'] if last else 'Then add `found`, `result` and `then`.'))
    return 1 if faults else 0


if __name__ == '__main__':
    sys.exit(main())
