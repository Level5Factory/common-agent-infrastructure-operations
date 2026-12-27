#!/usr/bin/env python3
"""Keep an issue for each package of a plan, written from the plan.

    plan_issues.py PLAN              say which issues it would open or change, and do nothing
    plan_issues.py PLAN --texts      print what the plan writes into them, to be read before it goes out
    plan_issues.py PLAN --write      open and change them

An issue belongs to a package by a mark in its text.  Only what stands between the marks, and the title, comes from the plan:
the rest of an issue, and an issue that is closed, stay as they are.  Nothing is ever closed.
Ends with 0 if every open issue is as the plan says, with 1 if not, and with 2 if it could not find out or could not write.
Python 3.11 or later, git and gh, and PyYAML if the plan is YAML.  See docs/plan-issues.md.
"""
import argparse
import functools
import os
import re
import sys
import time
import urllib.parse

for near in ('../hosts', '.'):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), near))
import hosting  # noqa: E402
import leaks  # noqa: E402
import models  # noqa: E402

DEFAULTS = {
    'name': '',                      # of the plan.  It stands in the marks, so that two plans never share an issue.  It has to be given
    'label': 'plan',                 # each issue gets it, and only issues that have it are found again.  Strangers cannot set one
    'title': '{id}: {title}',        # with any field of a package that is a text or a whole number
    'sections': {'what': 'What', 'done': 'Done when', 'needs': 'Needs'},  # which fields are written, in this order, and their headings
    'overview': '',                  # the title of one more issue that lists all packages
    'intro': '',                     # the text above that list
}
OVERVIEW = 'overview'
START, END = '<!-- plan: %s/%s -->', '<!-- plan ends -->'
MARKED = re.compile(r'<!-- plan: ([\w.-]+)/([\w.-]+) -->')
NAME, FIELD = r'\w[\w.-]*', re.compile(r'\{([^{}]*)\}')
MEND = ('Put the marks back, `%s` before the part that comes from the plan and `%s` after it, with `%s` as the id for the overview. Or take that part out, and '
        'name the issue in the plan as the `issue` of its package. If it has nothing to do with this plan, take the label off.' % (START % ('NAME', 'ID'), END, OVERVIEW))


class Wrong(Exception):
    """What is wrong with the plan, or with an issue that it should change."""


def load(path):
    """The packages in the order of the plan, as {id: package}, and the settings."""
    plan = models.read(path)
    if not isinstance(plan, dict) or not isinstance(plan.get('packages'), list) or not plan['packages']:
        raise Wrong('%s: it has no list `packages`' % path)
    given = plan.get('issues') or {}
    if not isinstance(given, dict) or set(given) - set(DEFAULTS):
        raise Wrong('%s: `issues` may only have %s' % (path, ', '.join(DEFAULTS)))
    settings = {**DEFAULTS, **given}
    for key, value in DEFAULTS.items():
        if not isinstance(settings[key], type(value)):
            raise Wrong('%s: `issues.%s` is not a %s' % (path, key, 'table' if key == 'sections' else 'text'))
    if not re.fullmatch(NAME, settings['name']):
        raise Wrong('%s: give the plan a name of letters, digits and `.-_` under `issues.name`, and keep it' % path)
    if not settings['label'] or ',' in settings['label']:  # with a comma, GitHub would look for two labels
        raise Wrong('%s: `issues.label` is empty or has a comma in it' % path)
    settings['overview'] = ' '.join(settings['overview'].split())  # as the title of an issue is one line
    if not all(isinstance(x, str) and x.strip() for x in settings['sections'].values()):
        raise Wrong('%s: a heading in `issues.sections` is not a text. Put a word such as yes, or a number, in quotes.' % path)
    packages: dict[str, dict] = {}
    for one in plan['packages']:
        name = one.get('id') if isinstance(one, dict) else None
        if not isinstance(name, str) or not re.fullmatch(NAME, name) or name == OVERVIEW or name in packages:
            raise Wrong('%s: each package needs an `id` of its own, of letters, digits and `.-_`, and other than `%s`. Put a number in quotes: %s' % (path, OVERVIEW, name))
        packages[name] = one
    for name, one in packages.items():
        needs = one.get('needs', [])
        if not isinstance(needs, list) or not all(isinstance(x, str) and x in packages for x in needs):
            raise Wrong('%s: `needs` of %s is not a list of packages in this plan. Put a number in quotes.' % (path, name))
        if type(one.get('issue', 1)) is not int or one.get('issue', 1) < 1:
            raise Wrong('%s: `issue` of %s is not the number of an issue' % (path, name))
        for field in settings['sections']:
            value = one.get(field, [])
            if not all(isinstance(x, str) and x.strip() for x in (value if isinstance(value, list) else [value])):
                raise Wrong('%s: `%s` of %s is neither a text nor a list of texts. Put a word such as yes, or a number, in quotes.' % (path, field, name))
        for field in FIELD.findall(settings['title']):
            if type(one.get(field)) not in (str, int) or not str(one[field]).strip():
                raise Wrong('%s: `%s` of %s, which its title needs, is missing, or it is neither a text nor a whole number. Put a word such as yes, or a number '
                            'such as 1.5, in quotes.' % (path, field, name))
    return packages, settings


def in_order(packages):
    """The packages, each after those that it needs, because its issue names theirs by number."""
    out: dict[str, None] = {}  # it keeps the order, and finds a name at once
    while len(out) < len(packages):
        free = [name for name, one in packages.items() if name not in out and set(one.get('needs', [])) <= out.keys()]
        if not free:
            raise Wrong('These packages need each other in a circle, or need one that does: %s' % ', '.join(n for n in packages if n not in out))
        out.update(dict.fromkeys(free))
    return list(out)


def title(package, pattern):
    return ' '.join(FIELD.sub(lambda m: str(package[m[1]]), pattern).split())


def text(package, packages, settings, numbers):
    """The part of an issue that comes from the plan."""
    out = []
    for field, heading in settings['sections'].items():
        value = package.get(field)
        if field == 'needs':
            value = [named(name, packages, settings, numbers) for name in value or []] or 'Nothing: this can start now.'
        if value:
            out.append('## %s\n\n%s' % (heading, '\n'.join('- ' + lines(x).strip().replace('\n', '\n  ') for x in value) if isinstance(value, list) else value.strip()))
    return '\n\n'.join(out)


def named(name, packages, settings, numbers):
    """A package as another issue names it.  A `#7` in its title loses the sign there, or this would seem to wait for #7 as well."""
    return '%s %s' % ('#%d' % numbers[name] if name in numbers else '(no issue yet)', re.sub(r'#(?=\d)', '', title(packages[name], settings['title'])))


def overview(packages, settings, numbers, closed):
    rows = ['- [%s] %s' % ('x' if name in closed else ' ', named(name, packages, settings, numbers)) for name in packages]
    return (settings['intro'].strip() + '\n\n' + '\n'.join(rows)).strip()


def placed(body, name, new, settings):
    """The text of an issue with the plan's part in it, at its old place or at the end."""
    if '<!-- plan' in new:
        raise Wrong('%s: its text in the plan has a mark of this tool in it' % name)
    body, new, start = lines(body), lines(new), START % (settings['name'], name)
    before, found, rest = body.partition(start)
    if not found:
        before, rest = body.rstrip() + '\n\n' if body.strip() else '', END
    _, ends, after = rest.partition(END)
    if not ends or start in after:
        raise Wrong('%s: the marks in its issue are damaged. %s' % (name, MEND))
    return '%s%s\n%s\n%s%s' % (before, start, new, END, after)


def lines(body):
    """A text with all its lines ended in the same way."""
    return re.sub('\r\n?', '\n', body or '')


def marks(issue):
    """The (plan, package) pairs that an issue is marked with."""
    found = MARKED.findall(issue['body'] or '')
    if len(found) != (issue['body'] or '').count(END):
        raise Wrong('Issue #%d: a mark in it is missing or damaged. %s' % (issue['number'], MEND))
    return found


def existing(packages, settings):
    """The issue of each package that has one, those of packages that the plan has no more, and the numbers of open ones without a mark.
    Last the names of other plans with this label, if none of its issues has the name of this one."""
    found: dict[str, dict] = {}
    unmarked, others = [], set()
    titles = {settings['overview'], *(title(one, settings['title']) for one in packages.values() if not one.get('issue'))}
    for issue in hosting.every('repos/{owner}/{repo}/issues?state=all&labels=%s' % urllib.parse.quote(settings['label'], safe='')):
        if issue.get('pull_request'):
            continue
        pairs = marks(issue)
        if not pairs and issue['title'] in titles:
            raise Wrong('Issue #%d has the label `%s` and the title of a package or of the overview, but no mark. %s' % (issue['number'], settings['label'], MEND))
        if not pairs and issue['state'] != 'closed':
            unmarked.append(issue['number'])
        for plan, name in pairs:
            if plan != settings['name']:
                others.add(plan)
                continue
            if name in found:
                raise Wrong('Issues #%d and #%d are both marked as %s. Take the mark out of one.' % (issue['number'], found[name]['number'], name))
            found[name] = issue
    if found:
        others = set()
    for name, one in packages.items():  # made by hand, and named in the plan
        number = one.get('issue')
        if number and name in found and found[name]['number'] != number:
            raise Wrong('%s: the plan names #%d as its issue, but #%d has its mark. Take the mark out, or mend the plan.' % (name, number, found[name]['number']))
        if number and name not in found:
            found[name] = hosting.ask('repos/{owner}/{repo}/issues/%d' % number)
            if found[name].get('pull_request'):
                raise Wrong('%s: #%d is a pull request, and no issue' % (name, number))
            if found[name]['number'] != number:  # the answer comes from there, and a change would go to another issue here
                raise Wrong('%s: #%d is in another repository now' % (name, number))
            if set(marks(found[name])) - {(settings['name'], name)}:  # a stranger may have written it, too
                raise Wrong('%s: #%d is marked already, for another plan or package' % (name, number))
    numbers = [issue['number'] for issue in found.values()]
    for name, issue in found.items():
        if numbers.count(issue['number']) > 1:
            raise Wrong('Issue #%d belongs to several packages, among them %s. Give each its own.' % (issue['number'], name))
    wanted = {*packages, OVERVIEW} if settings['overview'] else set(packages)
    taken = {issue['number'] for issue in found.values()}
    return {n: i for n, i in found.items() if n in wanted}, {n: i for n, i in found.items() if n not in wanted}, [n for n in unmarked if n not in taken], sorted(others)


@functools.lru_cache(None)
def private():
    return hosting.ask('repos/{owner}/{repo}').get('private') is True


def check(name, *texts):
    """Nothing private goes into a public repository's issues."""
    if private():
        return
    try:
        known = leaks.lists([], needed=False)
        if not known:
            hosting.say('No list of private terms is set up here, so the texts are only searched for keys and tokens. See docs/leaks.md.')
        bad = leaks.unfit('\n'.join(texts), known)
    except Exception as e:  # whatever it is, nothing goes out unchecked
        raise Wrong('%s: its text could not be checked: %s' % (name, e)) from e
    if bad:
        raise Wrong('%s: the leak guard stops its text: %s' % (name, '; '.join(bad)))


def labelled(answer, settings):
    return settings['label'].lower() in [one['name'].lower() for one in answer]


def work(packages, settings, order, have, numbers):
    """What differs from the plan, as (name, its issue or None, title, the plan's part, text).  `numbers` gets each new issue on the way."""
    for name in order + [OVERVIEW] * bool(settings['overview']):
        closed = {name for name, issue in have.items() if issue['state'] == 'closed'}  # one may be closed on the way
        if name in closed:
            continue
        if name == OVERVIEW:
            heading, new = settings['overview'], overview(packages, settings, numbers, closed)
        else:
            heading, new = title(packages[name], settings['title']), text(packages[name], packages, settings, numbers)
        issue = have.get(name)
        body = placed(issue['body'] if issue else '', name, new, settings)
        long = len(heading), len(body), len(body.encode())
        if any(one > most for one, most in zip(long, hosting.host().LONGEST)):
            raise Wrong('%s: its title or its text is too long: %d and %d signs, or %d bytes, and %d, %d and %d are possible' % (name, *long, *hosting.host().LONGEST))
        if not issue or (issue['title'], lines(issue['body'])) != (heading, body) or not labelled(issue['labels'], settings):
            yield name, issue, heading, new, body


def run(path, write=False, texts=False):
    packages, settings = load(path)
    order = in_order(packages)
    have, gone, unmarked, others = existing(packages, settings)
    numbers = {name: issue['number'] for name, issue in have.items()}
    todo = list(work(packages, settings, order, have, dict(numbers)))
    for name, _, heading, new, _ in todo:  # all of them before the first one is written.  What people wrote there is out already
        check(name, START % (settings['name'], name), settings['label'], heading, new)
    done = [0, 0]  # opened and changed
    for name, issue, heading, new, body in work(packages, settings, order, have, numbers) if write else todo:
        if texts:
            done[bool(issue)] += 1
            print('=== %s\n%s\n' % (heading, placed('', name, new, settings)))  # what others wrote around it does not go out from here
            continue
        if write:
            if issue:  # read again, because somebody may have written in it since
                path = 'repos/{owner}/{repo}/issues/%d' % issue['number']
                now = hosting.ask(path)
                if now['state'] == 'closed':
                    issue['state'] = 'closed'
                    print('closed %s #%d while this ran, so it stays as it is' % (name, issue['number']))
                    continue
                marks(now)
                hosting.ask(path, 'PATCH', title=heading, body=placed(now['body'], name, new, settings))
                made = {**issue, 'labels': now['labels'] if labelled(now['labels'], settings) else hosting.ask(path + '/labels', labels=[settings['label']])}
            else:
                made = hosting.ask('repos/{owner}/{repo}/issues', title=heading, body=body, labels=[settings['label']])
            if not labelled(made['labels'], settings):
                raise Wrong('Issue #%d for %s did not get the label `%s`, perhaps because your account may not set one. Set it before you run this again, '
                            'or the issue is opened a second time.' % (made['number'], name, settings['label']))
            numbers[name] = made['number']
            time.sleep(hosting.host().APART)
        done[bool(issue)] += 1
        print('%s %s%s' % (('changed' if issue else 'opened') if write else 'change' if issue else 'open', name, ' #%d' % numbers[name] if name in numbers else ''))
    left = [(name, issue['number']) for name, issue in gone.items() if issue['state'] != 'closed']
    for name, number in left:
        print('left %s #%d: the plan has it no more' % (name, number))
    if unmarked:
        print('without a mark, but with the label `%s`: %s' % (settings['label'], ', '.join('#%d' % number for number in unmarked)))
    if others and not write:
        print('No issue has the name `%s` yet, but there are issues of: %s. If you gave this plan another name, take the old one again, '
              'or all of its issues are opened a second time.' % (settings['name'], ', '.join(others)))
    print('packages: %d, %s: %d, %s: %d, left: %d' % (
        len(packages), 'opened' if write else 'to open', done[0], 'changed' if write else 'to change', done[1], len(left)))
    return 1 if left or todo and not write else 0


def shown(wrong):
    """What is wrong, unless a private term is in it, such as the id of a package: a public repository's workflows have public logs."""
    try:
        bad = leaks.unfit(wrong, leaks.lists([], needed=False))
        return 'What is wrong holds a private term, so it is not shown: %s' % '; '.join(bad) if bad and not private() else wrong
    except Exception as e:  # whatever it is
        return 'What is wrong is not shown, because it could not be searched for private terms: %s' % e


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('plan', metavar='PLAN')
    one = parser.add_mutually_exclusive_group()
    one.add_argument('--texts', action='store_true')
    one.add_argument('--write', action='store_true')
    a = parser.parse_args(argv)
    try:
        return run(a.plan, a.write, a.texts)
    except (Wrong, models.Wrong, hosting.Failed, OSError, ValueError) as e:  # ValueError: a plan that is no UTF-8
        print(shown(str(e)), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
