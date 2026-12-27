import glob
import json
import os
import re

import pytest
import yaml
from conftest import ROOT, load
from test_review import BLOCKING, FINE, MINOR, pull, rv, took  # noqa: F401 - pull is a fixture

asking = rv.asking
MODEL = '''
import os
from asking import NoAnswer
MODEL = 'acme-1'
PRIVATE = True
answers, seen = [], []

def answer(asked, limit, used, begun):
    if limit < 50000:
        raise NoAnswer('That is too much for `max-tokens`.')
    seen.append((asked, os.environ['API_KEY']))
    begun()
    used.update(model='acme-1-turbo', input_tokens=used['input_tokens'] + 30000, output_tokens=used['output_tokens'] + 5, cost_usd=None)
    return answers.pop(0)
'''
AGENT = '''
import os
import subprocess
import sys
import tempfile
MODEL = 'helper'
LACKS = ('form', 'effort', 'same')
PROGRAM = """
import json, sys
assert sys.stdin.read().count('JSON Schema') == 1
said = open('changes.diff').read().count('+two')
print('```json')
print(json.dumps({'verdict': 'approve', 'summary': 'It says two %d time.' % said, 'findings': [], 'not_checked': []}, indent=1))
print('```')
"""

def answer(asked, limit, used, begun):
    assert not set(LACKS) & set(asked)
    with tempfile.TemporaryDirectory() as folder:
        for name, text in asked['files']:
            os.makedirs(os.path.dirname(os.path.join(folder, name)), exist_ok=True)
            with open(os.path.join(folder, name), 'w', newline='') as f:
                f.write(text)
        return subprocess.run([sys.executable, '-c', PROGRAM], cwd=folder, input=asked['brief'], capture_output=True, text=True, check=True).stdout
'''


@pytest.fixture
def vendors(pull, monkeypatch):  # noqa: F811
    """Two vendors that nobody knows: a model that is asked directly, and an agent that finds the files in a folder."""
    (pull.tmp / 'vendors').mkdir()
    for name, text in (('acme', MODEL), ('helper', AGENT), ('asking', '')):
        (pull.tmp / 'vendors' / (name + '.py')).write_text(text)
    monkeypatch.setattr(asking, 'HERE', str(pull.tmp / 'vendors'))
    monkeypatch.setattr(asking, '__file__', 'asking.py')
    monkeypatch.setattr(asking.time, 'sleep', lambda seconds: None)
    monkeypatch.setenv('API_KEY', 'key')
    monkeypatch.setenv('MODEL', '')
    monkeypatch.setenv('MAX_TOKENS', '100000')

    def review(name):
        monkeypatch.setenv('VENDOR', name)
        rv.prepare()
        (pull.tmp / 'output').write_text('')
        rv.ask()
        assert not pull.output()  # what goes there, GitHub shows in the log
        return (pull.clone / rv.REVIEW).read_text()

    def private(name):
        """Why this vendor is not asked where the repository is private, or None."""
        event = json.loads((pull.tmp / 'event.json').read_text())
        (pull.tmp / 'event.json').write_text(json.dumps({**event, 'repository': {'private': True}}))
        monkeypatch.setenv('VENDOR', name)
        try:
            rv.reviewer()
        except SystemExit as e:
            return str(e)
    review.private = private
    return review


def test_another_model_can_review(vendors, pull):  # noqa: F811
    acme = asking.vendor('acme', False)
    acme.answers.append(json.dumps(FINE))
    assert vendors('acme') == json.dumps(FINE)
    (asked, key), = acme.seen
    assert dict(asked['files'])['changes.diff'].count('+two') == 1 and asked['model'] == 'acme-1' and asked['form'] == rv.ANSWER and key == 'key'
    assert took(pull) == {'vendor': 'acme', 'model': 'acme-1-turbo', 'paid_by': 'api', 'input_tokens': 30000, 'output_tokens': 5, 'cost_usd': None}


def test_an_agent_can_review_and_the_run_says_what_it_does_without(vendors, capsys):
    assert json.loads(vendors('helper')) == {**FINE, 'summary': 'It says two 1 time.'}
    said = capsys.readouterr().out
    assert all('nothing for `%s`. %s' % one in said for one in asking.WITHOUT.items())


@pytest.mark.parametrize('answer', [
    '', 'Fine!', '[]', json.dumps({'verdict': 'approve'}), json.dumps({**FINE, 'verdict': 'merge'}), json.dumps({**FINE, 'more': 1}),
    json.dumps({**FINE, 'findings': [{'severity': 'blocking'}]}), json.dumps({**FINE, 'not_checked': [True]}), '```json\n%s\n```' % json.dumps(FINE)])
def test_an_answer_of_another_form_never_counts_whoever_gives_it(vendors, pull, answer):  # noqa: F811
    acme = asking.vendor('acme', False)
    acme.answers += [answer, json.dumps(FINE)]
    assert vendors('acme') == json.dumps(FINE) and not acme.answers  # it was asked again
    acme.answers += [answer] * 3
    with pytest.raises(SystemExit):
        vendors('acme')
    assert json.loads((pull.clone / rv.REVIEW).read_text())['failed'].startswith('The answer') and len(acme.answers) == 1  # there were no tokens left for a third time


def test_an_answer_that_finds_something_counts():
    reading = load('actions/read/read.py').ANSWER
    fault = {'path': 'a.py', 'line': 0, 'security': False, 'text': 'It greets nobody.'}
    for form, answer, broken in ((rv.ANSWER, {**FINE, 'findings': [MINOR, BLOCKING]}, {**MINOR, 'line': '3'}), (reading, {'summary': 'One.', 'findings': [fault]}, {**fault, 'line': True})):
        assert asking.wrong(answer, form) is None
        assert asking.wrong({**answer, 'findings': answer['findings'] + [broken]}, form) == 'The answer.findings[%d].line is not of the type integer' % len(answer['findings'])


def test_an_unknown_vendor_stops_it_before_anything_is_asked(pull, monkeypatch):  # noqa: F811
    for name, said in (('nobody', 'The setting `vendor` names `nobody`'), ('../actions/merge/merge', 'The setting'), ('asking', 'The setting'), ('', 'Name whose key')):
        monkeypatch.setenv('VENDOR', name)
        with pytest.raises(SystemExit, match='Not reviewed::%s.*There is a part for: claude' % said):
            rv.prepare()
    assert 'digest=' not in pull.output()


@pytest.mark.parametrize('action', ['review', 'read'])
@pytest.mark.parametrize('given, vendor, key', [
    ({'vendor': 'acme', 'api-key': 'a'}, 'acme', 'a'), ({'anthropic-api-key': 'c'}, 'claude', 'c'), ({'vendor': 'claude', 'anthropic-api-key': 'c'}, 'claude', 'c'),
    ({'vendor': 'acme', 'anthropic-api-key': 'c'}, 'acme', ''),  # no key goes to somebody whose it is not
    ({'api-key': 'a'}, '', 'a'), ({'api-key': 'a', 'anthropic-api-key': 'c'}, '', 'a')])  # then the run stops, as nobody says whose key it is
def test_a_key_only_goes_to_the_vendor_that_it_belongs_to(action, given, vendor, key):
    with open('%s/actions/%s/action.yml' % (ROOT, action), encoding='utf-8') as f:
        steps = [step['env'] for step in yaml.safe_load(f)['runs']['steps'] if 'VENDOR' in step.get('env', {})]
    inputs = {'vendor': '', 'api-key': '', 'anthropic-api-key': '', **given}

    def value(text):
        """What GitHub makes of `a || b == 'c' && d`: the first part that is not empty."""
        for part in re.fullmatch(r'\$\{\{ (.*) \}\}', text)[1].split(' || '):
            *conditions, last = part.split(' && ')
            if all(inputs[name[7:]] == wanted.strip("'") for name, wanted in (one.split(' == ') for one in conditions)):
                found = last.strip("'") if last.startswith("'") else inputs[last[7:]]
                if found:
                    return found
        return ''
    assert steps and all(value(env['VENDOR']) == vendor for env in steps)
    assert [value(env['API_KEY']) for env in steps if 'API_KEY' in env] == [key]


def test_every_vendor_has_what_the_tools_need():
    names = [os.path.basename(path)[:-3] for path in glob.glob(ROOT + '/vendors/*.py')]
    assert asking.known() == sorted(set(names) - {'asking'})
    for who in (asking.vendor(name, False) for name in asking.known()):
        assert who.MODEL and callable(who.answer) and set(getattr(who, 'LACKS', ())) <= set(asking.WITHOUT) and re.search(r'on 20\d\d-\d\d-\d\d', who.__doc__)


def test_only_a_vendor_that_surely_does_not_train_is_asked_about_a_private_repository(vendors, monkeypatch):
    assert vendors.private('acme') is None
    assert 'The vendor `helper` is not asked about a private repository' in vendors.private('helper')
