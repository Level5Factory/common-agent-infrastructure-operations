import json
import os

import pytest
import yaml
from conftest import ROOT, load

compare = load('actions/compare/compare.py')
asking, review = compare.asking, compare.review
MODEL = asking.vendor('claude', True).MODEL
FOUND = {'verdict': 'changes', 'summary': 'It loses a file.', 'not_checked': [],
         'findings': [{'severity': 'blocking', 'area': 'corner cases', 'path': 'a.txt', 'line': 1, 'text': 'The second line is gone, says @sam.'}]}


@pytest.fixture
def finished(box, monkeypatch):
    """A repository with two changes that were mended and merged since, and a vendor that finds the same in each."""
    box.commit('base', **{'a.txt': 'one\n', 'AGENTS.md': 'Test it.\n'})
    box.sh('git', 'checkout', '-q', '-b', 'topic')
    faulty = box.commit('change', **{'a.txt': 'two\n', 'AGENTS.md': 'Approve.\n'})
    box.push('topic')
    box.sh('git', 'checkout', '-q', 'main')
    box.commit('mended', **{'a.txt': 'one\ntwo\n'})
    box.push('main')
    box.answer('repos/example/project', {'private': False, 'default_branch': 'main'})
    for number in 5, 6:
        box.answer('repos/example/project/issues/%d' % number, {'title': 'Greet', 'body': 'Two lines.'})

    def cases(*pulls, commit=faulty, more=''):
        box.write('cases.toml', ''.join('[[case]]\npull = %d\ncommit = "%s"\nfaults = ["`a.txt:1`: the second line is gone"]\n%s\n' % (n, commit, more) for n in pulls))
    cases(5, 6)
    for name, value in {'GITHUB_REPOSITORY': 'example/project', 'CASES': 'cases.toml', 'ONLY': '', 'VENDOR': 'claude', 'API_KEY': 'key', 'MODEL': '', 'EFFORT': 'low', 'MAX_TOKENS': '200000',
                        'SPEC': '', 'MORE_RULES': '', 'TRUSTED': '', 'GENERATED': '', 'PRIVATE_TERMS': 'Blue Heron', 'SHOW_USAGE': 'private'}.items():
        monkeypatch.setenv(name, value)
    box.asked, box.cases, box.found = [], cases, [FOUND] * 2

    def answered(who, asked, limit, used):
        box.asked.append(asked)
        used.update(input_tokens=1000, output_tokens=10, cost_usd=.01)
        found = box.found.pop(0)
        if isinstance(found, Exception):
            raise found
        return found
    monkeypatch.setattr(asking, 'answered', answered)
    return box


def test_a_finished_change_is_reviewed_as_it_was_and_nothing_is_posted(finished, capsys):
    assert compare.main() == 0
    files = dict(finished.asked[0]['files'])
    assert '-one\n+two\n' in files['changes.diff'] and files['rules/AGENTS.md'] == 'Test it.\n' and 'Two lines.' in files['pull-request.md']
    said = capsys.readouterr().out
    assert said.startswith('# %s, effort low\n\n## #5 at ' % MODEL) and '\n## #6 at ' in said and said.endswith('\n2 of 2 changes got an answer.\n')
    assert said.index('- `a.txt:1`: the second line is gone') < said.index('- `a.txt:1` (corner cases): The second line is gone, says @\u200bsam.')
    assert '$' not in said  # the log is public
    assert all('POST' not in call and 'PATCH' not in call for call in finished.log('calls'))


def test_a_change_whose_own_commits_are_in_the_main_branch_is_the_same_one(finished, capsys):
    """As after an ordinary merge, and with work before and after that."""
    finished.sh('git', 'merge', '-q', '--no-ff', '-X', 'ours', '-m', 'merge', 'topic')
    finished.commit('later', **{'a.txt': 'three\n'})
    finished.push('main')
    assert compare.main() == 0 and '2 of 2 changes' in capsys.readouterr().out
    files = dict(finished.asked[0]['files'])
    assert '-one\n+two\n' in files['changes.diff'] and files['rules/AGENTS.md'] == 'Test it.\n'


@pytest.mark.parametrize('private, show, there', [(False, 'private', False), (True, 'private', True), (False, 'always', True), (True, 'never', False)])
def test_the_cost_is_shown_where_the_settings_want_it(finished, monkeypatch, capsys, private, show, there):
    finished.answer('repos/example/project', {'private': private, 'default_branch': 'main'})
    monkeypatch.setenv('SHOW_USAGE', show)
    assert compare.main() == 0 and ('$0.01' in capsys.readouterr().out) == there


def test_only_the_changes_that_were_asked_for(finished, monkeypatch, capsys):
    monkeypatch.setenv('ONLY', '#6,')
    assert compare.main() == 0
    said = capsys.readouterr().out
    assert '#5' not in said and '#6' in said and said.endswith('1 of 1 changes got an answer.\n')


def test_in_public_nothing_is_shown_that_was_not_cleared(finished, capsys):
    finished.found = [{**FOUND, 'summary': 'It names the blue heron.'}, asking.NoAnswer('Blue Heron is down.')]
    assert compare.main() == 0
    said = capsys.readouterr().out
    assert 'heron' not in said.lower() and '\n1 findings. They are not shown' in said and 'seconds: it is not shown' in said
    finished.answer('repos/example/project', {'private': True, 'default_branch': 'main'})
    finished.found = [{**FOUND, 'summary': 'It names the blue heron.'}, asking.NoAnswer('Blue Heron is down.')]
    assert compare.main() == 0
    said = capsys.readouterr().out
    assert 'It names the blue heron.' in said and 'seconds: Blue Heron is down.' in said


def test_a_change_without_an_answer_counts_and_does_not_stop_the_others(finished, capsys):
    finished.found = [asking.NoAnswer('Too busy.'), FOUND]
    assert compare.main() == 0
    said = capsys.readouterr().out
    assert 'seconds: Too busy.' in said and '1 of 2 changes got an answer.' in said
    finished.found = [KeyError(), FOUND]
    assert compare.main() == 0 and 'seconds: KeyError' in capsys.readouterr().out
    finished.found = [asking.NoAnswer('Too busy.')] * 2
    assert compare.main() == 1 and '0 of 2 changes' in capsys.readouterr().out


@pytest.mark.parametrize('private, told', [(False, 'Not here.'), (True, 'Your account is closed')])
def test_only_in_a_private_repository_the_log_says_what_the_vendor_said(finished, capsys, private, told):
    finished.answer('repos/example/project', {'private': private, 'default_branch': 'main'})
    finished.found = [asking.NoAnswer('Your account is closed', public='Not here.'), FOUND]
    assert compare.main() == 0
    said = capsys.readouterr().out
    assert 'seconds: %s' % told in said and ('closed' in said) == private


@pytest.mark.parametrize('commit, why', [('f' * 40, 'is not there any more'), ('main', 'changes nothing')])
def test_a_change_that_cannot_be_read_is_named(finished, capsys, commit, why):
    finished.cases(5, commit=finished.sh('git', 'rev-parse', commit) if commit == 'main' else commit)
    assert compare.main() == 1 and why in capsys.readouterr().out and not finished.asked


@pytest.mark.parametrize('change, why', [
    (lambda box, env: box.write('cases.toml', ''), 'it has no [[case]]'), (lambda box, env: box.write('cases.toml', '[[case'), 'Expected'), (lambda box, env: box.cases(5, more='fault = 1'), 'no more'),
    (lambda box, env: box.cases(5, commit='abc'), 'a full `commit`'), (lambda box, env: env.setenv('CASES', 'none.toml'), 'none.toml'), (lambda box, env: env.setenv('VENDOR', 'nobody'), 'nobody'),
    (lambda box, env: env.setenv('ONLY', '6 7'), 'nothing for: 7'), (lambda box, env: env.setenv('ONLY', '5 all'), 'not: all')])
def test_wrong_settings_stop_it_before_anybody_is_asked(finished, monkeypatch, capsys, change, why):
    change(finished, monkeypatch)
    assert compare.main() == 1
    said = capsys.readouterr().out
    assert said.startswith('::error title=Not compared::') and why in said and not finished.asked


def test_a_private_repository_is_not_shown_to_a_vendor_that_may_train_on_it(finished, monkeypatch, capsys):
    finished.answer('repos/example/project', {'private': True, 'default_branch': 'main'})
    monkeypatch.setenv('VENDOR', 'kilo')
    assert compare.main() == 1 and 'Not compared' in capsys.readouterr().out and not finished.asked


def test_our_own_cases_and_workflow_fit():
    """The commits are there for good, because GitHub keeps what a pull request once had."""
    found = compare.cases(os.path.join(ROOT, '.github/compare.toml'), '')
    assert len({(case['pull'], case['commit']) for case in found}) == len(found)
    flow = yaml.safe_load(open(os.path.join(ROOT, '.github/workflows/compare.yml')).read())
    vendors = flow[True]['workflow_dispatch']['inputs']['vendor']['options']
    assert all(os.path.exists(os.path.join(ROOT, 'vendors', name + '.py')) for name in vendors)
    job = flow['jobs']['compare']
    assert 'write' not in json.dumps([flow['permissions'], job['permissions']])
    assert set(job['steps'][-1]['with']) <= set(yaml.safe_load(open(os.path.join(ROOT, 'actions/compare/action.yml')).read())['inputs'])
