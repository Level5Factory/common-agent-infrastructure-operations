"""Ask whoever answers, in the same way for all of them.  What only one of them needs to know is in a file of its own here.

A tool says what it wants to know as one dict, in words that name no vendor:

    brief       what the reader is to do
    files       the name and the text of each file to read, in that order
    same        how many of these, from the first one on, come again with the next question, or 0
    question    what comes after the files
    form        what the answer must look like, as a JSON Schema
    model       the model, as its vendor calls it
    effort      how hard it thinks
    most        how many tokens the answer may have

The file of a vendor is called as the vendor is in the settings.  It has MODEL, for who names none, and `answer(asked, limit, used, begun)`, which
asks once and returns the text of the answer.  It reads the key from API_KEY, and

- raises NoAnswer if there is no answer, with what `hushed` says as `public` where the reason is in the vendor's words,
- adds to `used` what that took, also when nothing came of it, and names the model there that did answer,
- asks only if all that there is to read, with a full answer, fits into `limit` tokens,
- calls `begun` when the answer begins: from then on, another question finds in a cache what this one put there.

It can hand the files to a model as they are, or put them into a folder for an agent.  If it cannot count what there is to read, it
takes a guess that is rather too high.  Under LACKS it names what its vendor has nothing for, out of WITHOUT below, and
under EFFORTS the levels that it knows, if not all of those below, from the lowest on.

What it gets can be private.  So its first lines say whether the vendor trains on what it gets, or lets people read it, and where the vendor says
so.  Only if it surely does neither, the file has PRIVATE = True.  All others are only asked about public repositories.  What several vendors have
in common is in `shared/`.
"""
import functools
import importlib.util
import json
import os
import re
import time

HERE = os.path.dirname(os.path.realpath(__file__))
TRIES = 3
WITHOUT = {  # what a vendor may lack, and what happens then. Nothing here may weaken what a tool decides from the answer
    'form': 'It is told in words how to answer, and the answer is checked here as always.',
    'effort': 'It thinks as hard as it usually does.',
    'same': 'It reads all files anew for each question.'}
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
KINDS = {'object': dict, 'array': list, 'string': str, 'integer': int, 'boolean': bool}


class NoAnswer(Exception):
    """Why there is no answer, and in how many seconds to ask again: `wait` is None if that would not help.  `spent` says that the
    credit is used up, which is no fault.  `public` is what a log that everybody can read says instead of the reason."""
    def __init__(self, reason, wait=None, spent=False, public=None):
        super().__init__(reason)
        self.wait, self.spent, self.public = wait, spent, public or reason


def hushed(name, theirs=False):
    """What a log that everybody can read says where a vendor told why it gives no answer: none of its words, because they can be about the
    account.  `theirs` is whether it surely was a fault of its own servers."""
    return name + (' gave no answer, because its own servers failed or had too much to do.' if theirs else
                   ' gave no answer. What it said instead can be about the account, so a public log leaves it out.')


def known():
    return sorted(name[:-3] for name in os.listdir(HERE) if name.endswith('.py') and name != os.path.basename(__file__))


def vendor(name, private):
    """The file of a vendor, for a question about a `private` repository or a public one.  The name comes from the settings, so it must be one of
    those that are there."""
    if name not in known():
        raise NoAnswer('%s There is a part for: %s.' % ('The setting `vendor` names `%s`.' % name if name else 'Name whose key this is under `vendor`.', ', '.join(known())))
    who = load(os.path.join(HERE, name + '.py'))
    if private and not getattr(who, 'PRIVATE', False):
        raise NoAnswer('The vendor `%s` is not asked about a private repository, because it is not sure that it leaves what it gets alone. Its file says why.' % name)
    return who


@functools.lru_cache(None)
def load(path):
    spec = importlib.util.spec_from_file_location('vendor_' + os.path.basename(path)[:-3], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def wrong(value, form, at='The answer'):
    """Where a value does not have the form, or None.  Not every vendor sees to it, and what is posted or merged depends on it."""
    if not isinstance(value, KINDS[form['type']]) or isinstance(value, bool) != (form['type'] == 'boolean'):
        return '%s is not of the type %s' % (at, form['type'])
    if value not in form.get('enum', [value]):
        return '%s is none of the values that it may have' % at
    if form['type'] == 'object' and set(value) != set(form['properties']):
        return '%s lacks a part, or has one too many' % at
    parts = [('%s.%s' % (at, k), value[k], f) for k, f in form['properties'].items()] if form['type'] == 'object' else \
        [('%s[%d]' % (at, i), one, form['items']) for i, one in enumerate(value)] if form['type'] == 'array' else []
    return next(filter(None, (wrong(one, f, where) for where, one, f in parts)), None)


def unused(name, asked):
    """What it takes to begin with, for the vendor with this name."""
    return {'vendor': name, 'model': asked['model'], 'paid_by': 'api', 'input_tokens': 0, 'output_tokens': 0, 'cost_usd': 0}


def fitting(who, asked):
    """What to ask this vendor, without the parts that it has nothing for."""
    lacks = getattr(who, 'LACKS', ())
    for name in lacks:
        print('This vendor has nothing for `%s`. %s' % (name, WITHOUT[name]))
    if 'form' in lacks:
        asked = {**asked, 'brief': '%s\n\nAnswer with nothing but JSON of this form, a JSON Schema:\n%s' % (asked['brief'], json.dumps(asked['form']))}
    levels = getattr(who, 'EFFORTS', None)
    if levels and asked['effort'] in EFFORTS:
        fits = [level for level in EFFORTS[:EFFORTS.index(asked['effort']) + 1] if level in levels] or levels[:1]
        if fits[-1] != asked['effort']:
            print('This vendor has no effort `%s`, so it gets `%s`.' % (asked['effort'], fits[-1]))
        asked = {**asked, 'effort': fits[-1]}
    return {name: one for name, one in asked.items() if name not in lacks}


def answered(who, asked, limit, used, begun=lambda: None):
    """The answer of this vendor, asked again where that can help.  Raise NoAnswer with all reasons if there is none."""
    why, fit = [], fitting(who, asked)
    for left in reversed(range(TRIES)):
        try:
            text = who.answer(fit, limit - sum(n for k, n in used.items() if k.endswith('_tokens')), used, begun)
            try:
                found = json.loads(text if 'form' in fit else re.sub(r'(?s)^\s*```\w*\n(.*)\n```\s*$', r'\1', text or ''))
            except (ValueError, TypeError):
                raise NoAnswer('The answer is not JSON.', 0)
            fault = wrong(found, asked['form'])
            if fault:
                raise NoAnswer(fault + '.', 0)
            return found
        except NoAnswer as e:
            why.append((str(e), e.public))
            if e.wait is None or not left:
                reason, public = (' '.join(dict.fromkeys(one)) for one in zip(*why))
                raise NoAnswer(reason, spent=e.spent, public=public)
            time.sleep(e.wait)  # without a word, because who asked decides what the log may say
