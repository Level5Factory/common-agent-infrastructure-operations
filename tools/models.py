#!/usr/bin/env python3
"""Say which model and effort a step of the work needs, from how hard the step and its issues are.

    models.py STEP [ISSUE ...] [--role ROLE] [--after WHAT] [--failed PART] [--decides] [--vendor NAME]
    models.py --agents [--check] [--vendor NAME]

An ISSUE is its two levels, such as `high,low` for hard to work out and easy to do, or its name in the file under [issues].
The answer is a line of JSON: the conversations to start, one or two, and why; or none, and what to do instead.
`--agents` writes a file for each level, from which an agent with its model starts.  `--check` only names those that are out of date.
It asks no model and no network, and the same question always gets the same answer.  Run it at the top of your repository.
The settings are in models.toml, or where --settings says.
Ends with 0 for an answer, with 1 if files are out of date, and with 2 if the question or a file is wrong: it never guesses.
Python 3.11 or later, and PyYAML if a file is YAML.  See docs/models.md.
"""
import argparse
import functools
import glob
import json
import os
import re
import sys
import tomllib

COUNT = ('replace', 'raise_by_both', 'raise')
KNOWN = {  # all settings, `*` for a name of your own, and None where anything may stand
    'parts': None, 'levels': None, 'decide_at_least': None, 'without_model': None,
    'models': {'*': {'*': dict.fromkeys(('model', 'effort', 'vendor', 'above'))}},
    'steps': {'*': dict.fromkeys(('levels', 'roles', 'decide'))},
    'issues': {'*': {'levels': None}},
    'issues_at': dict.fromkeys(COUNT),
    'after': {'*': dict.fromkeys(('raise', 'otherwise', 'decide'))},
    'notes': {'every': None, 'keys': {'id': None, 'text': None}},
    'agents': {'*': dict.fromkeys(('files', 'template'))}}
MARK = 'Written by models.py for the models of %s. Change its settings or the template instead.'


class Wrong(Exception):
    """What is wrong with the question or with a file."""


class Nothing(Exception):
    """Why nothing is to be started."""


@functools.lru_cache(None)
def read(path):
    with open(path, encoding='utf-8') as f:
        text = f.read()
    try:
        if path.endswith('.toml'):
            return tomllib.loads(text)
        if path.endswith('.json'):
            return json.loads(text)
        try:
            import yaml
        except ImportError:
            try:
                return json.loads(text)
            except ValueError as e:
                raise ValueError('without PyYAML it has to be JSON, and it is not: %s' % e) from e
        try:
            return yaml.load(text, getattr(yaml, 'CSafeLoader', yaml.SafeLoader))  # nosec B506 - both are safe, and the one in C is faster
        except yaml.YAMLError as e:
            raise ValueError(e) from e
    except ValueError as e:
        raise Wrong('%s: %s' % (path, e)) from e


def unknown(value, known):
    """The settings here that have no meaning.  What comes from other files may have more than we read."""
    if known is None or not isinstance(value, dict):
        return []
    inner = {'from': None, 'keys': {'id': None, **known.get('*', known)}, **known}
    return [name for key, one in value.items() for name in (unknown(one, inner.get(key, inner.get('*'))) if key in inner or '*' in inner else [key])]


def fetched(place):
    """What stands in another file, at FILE#KEY.KEY."""
    path, _, at = place.partition('#')
    found = read(path)
    for key in filter(None, at.split('.')):
        if not isinstance(found, dict) or key not in found:
            raise Wrong('%s has no `%s`' % (path, at))
        found = found[key]
    return found


def below(found, key, place):
    """Each entry that has this key, however deep it lies, also inside another one."""
    parts = list(found.values()) if isinstance(found, dict) else found if isinstance(found, list) else []
    each = [below(part, key, place) for part in parts]
    if parts is found and any(isinstance(part, dict) and key in part for part in parts) and not all(each):
        raise Wrong('%s: here `%s` is missing, and what stands beside it has one: %s' % (place, key, json.dumps(parts[each.index([])], default=str)[:80]))
    return ([found] if isinstance(found, dict) and key in found else []) + sum(each, [])


def listed(table):
    """The name of each entry in another file, and the entry with its keys as they are called here."""
    place, keys = table['from'], {'id': 'id', **table['keys']}
    found = fetched(place)
    for part in found if isinstance(found, list) else [found] if found else []:
        if not below(part, keys['id'], place):
            raise Wrong('%s holds something without `%s`' % (place, keys['id']))
    for one in below(found, keys['id'], place):
        if isinstance(one[keys['id']], float):
            raise Wrong('%s: put `%s: %s` into quotes, because as a number 2.10 is the same as 2.1' % (place, keys['id'], one[keys['id']]))
    return [(str(one[keys['id']]), {**one, **{ours: one.get(theirs) for ours, theirs in keys.items()}}) for one in below(found, keys['id'], place)]


def merged(one, other):
    if isinstance(one, dict) and isinstance(other, dict):
        return {**one, **{key: merged(one.get(key), value) for key, value in other.items()}}
    return other


def linked(value):
    """A setting with what it takes `from` another file.  What stands beside that is added to it, or takes its place."""
    if not isinstance(value, dict):
        return value
    own = {key: linked(one) for key, one in value.items() if key not in ('from', 'keys')}
    if 'from' not in value:
        return own
    found = listed(value) if 'keys' in value else fetched(value['from'])
    if 'keys' in value and len(dict(found)) < len(found):
        raise Wrong('%s has two entries with the same name' % value['from'])
    return merged(dict(found) if 'keys' in value else found, own) if own or 'keys' in value else found


def names(value):
    return [value] if isinstance(value, str) else list(value or ())


class Work:
    """The settings, and what follows from them for the models of one vendor."""

    def __init__(self, path, vendor):
        self.path, self.raw = path, read(path)
        for name in [*(name for name in self.raw if name not in KNOWN), *unknown(self.raw, KNOWN)]:
            raise Wrong('%s: there is no setting `%s`' % (path, name))
        self.at = {how: names(steps) for how, steps in self.get('issues_at', {}).items()}
        self.parts, self.after = self.get('parts', ['think', 'do']), self.get('after', {})
        maps, files = self.get('models', {}), self.get('agents', {})
        self.vendor = vendor or next(iter(maps), None)
        for name in [self.vendor, *files]:
            if name not in maps:
                raise Wrong('%s has no models of %s. Put a model for each level under [models.VENDOR]' % (path, name or 'any vendor'))
        self.models, self.files, self.filed = maps[self.vendor], files.get(self.vendor), list(files)
        base, self.least = list(self.get('levels')), self.get('decide_at_least', None)
        added = [name for name in self.models if name not in base]
        self.levels = [name for level in base for name in [level, *(one for one in added if self.models[one].get('above') == level)]]
        if len(self.levels) < len(base) + len(added) or len({self.models[one]['above'] for one in added}) < len(added):
            raise Wrong('%s: each level besides %s names one of these under `above`, and no two the same: %s' % (path, ', '.join(base), ', '.join(added)))
        if self.least not in [None, *self.levels]:
            raise Wrong('%s: `decide_at_least` is none of %s' % (path, ', '.join(self.levels)))

    def get(self, key, *default):
        if key not in self.raw and not default:
            raise Wrong('%s has no setting `%s`' % (self.path, key))
        return linked(self.raw.get(key, *default))

    def upto(self, level):
        return self.levels[self.levels.index(level):]

    def highest(self, levels):
        return max(levels, key=self.levels.index)

    def does(self, level):
        """What does the work of a level.  If the level has no model, the next higher one's does it."""
        source = next((one for one in self.upto(level) if one in self.models), None)
        if not source:
            raise Wrong('%s has no model of %s for level %s or a higher one' % (self.path, self.vendor, level))
        has = {'vendor': self.vendor, 'model': None, 'effort': None, **self.models[source]}
        for key, kinds in ('vendor', str), ('model', str), ('effort', (str, int, float, type(None))):
            if not isinstance(has[key], kinds) or isinstance(has[key], bool) or not re.fullmatch(r'[^\s"\\][^"\\\x00-\x1f]*', str(has[key])):
                raise Wrong('%s: the level %s of %s has no `%s` that can be used' % (self.path, source, self.vendor, key))
        return {**{key: has[key] for key in ('vendor', 'model', 'effort')}, 'agent': self.files and self.agent(source)[1]}

    def same(self, one, other):
        return {**self.does(one), 'agent': None} == {**self.does(other), 'agent': None}

    def pair(self, name, given):
        """The two levels of a step or an issue."""
        two = [one.strip() for one in given.split(',')] if isinstance(given, str) else [given.get(part) for part in self.parts] if isinstance(given, dict) else []
        if len(two) != 2 or not all(level in self.levels for level in two):
            raise Wrong('%s needs two levels, %s and %s, each one of %s' % (name, *self.parts, ', '.join(self.levels)))
        return two

    def issue(self, given):
        if ',' in given:
            return self.pair(given, given)
        known = self.get('issues', {})
        if given not in known:
            raise Wrong('There is no `%s` under [issues]. Give its two levels, such as %s,%s' % (given, self.levels[-1], self.levels[0]))
        return self.pair(given, known[given].get('levels'))

    def hard(self, step, own, issues):
        """The two levels of a step with these issues, and where they come from."""
        two = self.pair(step, own.get('levels'))
        why = '%s has %s %s and %s %s' % (step, self.parts[0], two[0], self.parts[1], two[1])
        how = next((how for how in COUNT if step in self.at.get(how, ())), None)
        if not how or not issues:
            return two, why + (', and issues do not count here' if issues else ', and a harder issue could raise that' if how else '')
        most = [self.highest(levels) for levels in zip(*map(self.issue, issues))]
        if how == 'replace':
            return most, 'these are the levels of the issue'
        first = self.highest([two[0], *most[:1 if how == 'raise' else 2]])
        return [first, two[1]], why + ('' if first == two[0] else ', but what it works on takes %s' % first)

    def answer(self, step, issues, role, after, failed, decides):
        """The level of each conversation to start, by what it is for, and why."""
        steps, rule = self.get('steps'), self.after.get(after, {})
        for one in [step, *sum(self.at.values(), [])]:
            if one not in steps:
                raise Wrong('There is no step %s' % one)
        if role in names(self.get('without_model', [])):
            raise Nothing('%s needs no model' % role)
        roles = {name: [who for kind in (one.get('roles') or {}).values() for who in names(kind)] + names(one.get('decide')) for name, one in steps.items()}
        if not role and roles[step]:
            raise Wrong('Say with --role who does it: %s' % ', '.join(dict.fromkeys(roles[step])))
        for who in sorted({*names(role), *(who for one in self.after.values() for who in names(one.get('decide')))}.difference(*roles.values())):
            raise Wrong('No step has the role %s' % who)
        decides = decides or role in names(steps[step].get('decide')) + names(rule.get('decide'))
        if role and role not in roles[step] and not decides:
            if after not in self.after:
                raise Wrong('%s takes no part in %s. If it decides something there, add --decides' % (role, step))
            decides = True  # it is there because of what went wrong

        two, *why = self.hard(step, steps[step], issues)
        if after and after not in self.after:
            why.append('nothing is set for %s, so it changes nothing' % after)
        top, both = self.highest(two), ' and '.join(self.parts)
        jobs = {both: self.highest([top, self.least or top]) if decides else top}
        if jobs[both] != top:
            why.append('whoever decides something gets at least %s' % self.least)
        leads = not role or role in names((steps[step].get('roles') or {}).get('lead'))
        rises = rule.get('raise') and (leads or not decides)
        if rule.get('raise') and not rises:
            why.append('%s decides on what others did, so nothing is raised' % role)
        if step in self.at.get('replace', ()) and leads and not decides and top != two[1]:
            if self.same(*two):
                why.append('both parts have the same model and effort')
            elif rises and not failed:
                raise Wrong('Say with --failed what was wrong: %s or %s' % tuple(self.parts))
            else:
                jobs = {self.parts[1]: two[1]} if failed == self.parts[1] else dict(zip(self.parts, two))
                why.append('the plan stands' if len(jobs) == 1 else 'a plan first, and then a new conversation that carries it out')
        if rises:
            what = failed if failed in jobs else both
            jobs[what] = next((one for one in self.upto(jobs[what]) if one in self.models and not self.same(one, jobs[what])), None)
            if not jobs[what]:
                raise Nothing(': '.join(['no model is above the one that failed', *names(rule.get('otherwise'))]))
            why.append('%s raises %s' % (after, what))
        return jobs, '; '.join(why)

    def notes(self, step):
        """What the project decided in words, where that can touch this step.  A program cannot apply it, so it is only shown."""
        table = self.raw.get('notes')
        if table and not {'from', 'keys'} <= set(table):
            raise Wrong('%s: [notes] needs both `from` and `keys`' % self.path)
        for about, one in listed(table) if table else ():
            if any((a + '.').startswith(b + '.') for a, b in [(step, about), (about, step), *((about, every) for every in names(table.get('every')))]):
                yield 'not taken into account, %s: %s' % (about, one.get('text'))

    def agent(self, level):
        """The file of the agent for a level, and its name."""
        path = self.files['files'].replace('{level}', level.lower())
        return path, os.path.splitext(os.path.basename(path))[0]

    def agents(self, check):
        """Bring the files of the agents up to date, or only name those that are not.  What somebody else wrote stays."""
        if not self.files:
            raise Wrong('%s has no [agents.%s]' % (self.path, self.vendor))
        with open(self.files['template'], encoding='utf-8') as f:
            template = f.read()
        if '{mark}' not in template:
            raise Wrong('%s has no {mark}, by which the files are known again' % self.files['template'])
        wanted, held, mark = {}, {}, MARK % self.vendor
        for level in filter(self.models.get, self.levels):
            has = {**self.does(level), 'level': level, 'mark': mark}
            path = self.agent(level)[0]
            if path in wanted:
                raise Wrong('Two levels have the file %s' % path)
            lines = [line for line in template.splitlines(True) if has['effort'] is not None or '{effort}' not in line]
            wanted[path] = re.sub(r'\{(vendor|model|effort|agent|level|mark)\}', lambda m: str(has[m[1]]), ''.join(lines))
        there = glob.glob('*'.join(map(glob.escape, self.files['files'].split('{level}'))))
        for path in sorted({*wanted, *(path.replace(os.sep, '/') for path in there)}):
            if os.path.exists(path):
                with open(path, encoding='utf-8', errors='replace') as f:
                    held[path] = f.read()
        foreign = [path for path in wanted if mark not in held.get(path, mark)]
        if foreign:
            raise Wrong('Somebody else wrote %s. Move it first' % ', '.join(foreign))
        old = [path for path in wanted if held.get(path) != wanted[path]]
        left = [path for path in held if path not in wanted and mark in held[path]]
        for path in [] if check else old:
            os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
            with open(path, 'w', encoding='utf-8', newline='\n') as f:
                f.write(wanted[path])
        print(''.join(['%s: %s\n' % (path, 'out of date' if check else 'written') for path in old]
                      + ['%s: its level has no model any more, so delete it\n' % path for path in left]), end='')
        return int(check and bool(old or left))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, usage=argparse.SUPPRESS)
    parser.add_argument('step', nargs='?')
    parser.add_argument('issues', nargs='*')
    parser.add_argument('--role')
    parser.add_argument('--after', default='', help='what went wrong before, by its name under [after]')
    parser.add_argument('--failed', default='', help='which part of the work that was')
    parser.add_argument('--decides', action='store_true', help='the role decides something here that the settings do not say')
    parser.add_argument('--vendor', help='whose models; unless set, the first one under [models], and with --agents all under [agents]')
    parser.add_argument('--agents', action='store_true')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--settings', default='models.toml')
    args = parser.parse_intermixed_args(argv)
    if bool(args.step) == args.agents:
        parser.error('name a step, or --agents')
    try:
        work = Work(args.settings, args.vendor)
        if args.agents:
            return max(Work(args.settings, one).agents(args.check) for one in ([args.vendor] if args.vendor else work.filed or [None]))
        if args.failed not in ('', *work.parts):
            raise Wrong('--failed is %s or %s' % tuple(work.parts))
        try:
            jobs, why = work.answer(args.step, args.issues, args.role, args.after, args.failed, args.decides)
        except Nothing as e:
            jobs, why = {}, str(e)
        print(json.dumps({'conversations': [{'for': what, 'level': level, **work.does(level)} for what, level in jobs.items()],
                          'why': '; '.join([why, *work.notes(args.step)])}))
        return 0
    except (Wrong, OSError) as e:
        print('models.py: %s' % e, file=sys.stderr)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as e:
        print('models.py: a file is not laid out as docs/models.md says: %r' % e, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
