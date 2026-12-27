import pathlib
import re

import pytest
from conftest import ROOT, load

bets = load('tools/bets.py')
BET = {'what': '"Tests in four parts"', 'because': '"waiting takes longest"', 'count': '"minutes to the last check"', 'before': '"18"', 'expect': '"8 or less"',
       'since': '2030-01-07', 'look': '2030-02-04'}
LOOK = {'found': '"17"', 'result': '"failed"', 'then': '"taken out"'}
LONGER = {'found': '"12, in 4 changes"', 'result': '"unclear"', 'then': '"longer"', 'again': '2030-03-04'}


@pytest.fixture
def run(tmp_path, capsys):
    def call(*entries, day='2030-02-04', head='', args=(), ends=0):
        """Write these bets, without what is None, and return what the tool prints about them."""
        file = tmp_path / 'bets.toml'
        file.write_text(head + ''.join('[[bet]]\n' + ''.join('%s = %s\n' % (k, v) for k, v in entry.items() if v is not None) for entry in entries))
        assert bets.main([str(file), '--day', day, *args]) == ends
        said = capsys.readouterr()
        return said.err if ends == 2 else said.out
    return call


def test_it_says_nothing_before_the_day_and_after_the_look(run):
    assert run(BET, day='2030-02-03') == run({**BET, **LOOK}) == run({**BET, **LONGER}, day='2030-03-03') == run() == ''


def test_on_the_day_it_says_what_to_count(run):
    said = run({**BET, 'watch': '"tests that fail once"'}, {**BET, 'look': '2030-02-05'}, day='2030-02-04')
    assert said == ('Due: bet 1, Tests in four parts\n  count: minutes to the last check\n  before: 18\n  expected: 8 or less\n  watch: tests that fail once\n'
                    '  Then add `found`, `result` and `then`.\n')
    assert 'Second and last look, after "12, in 4 changes"' in run({**BET, **LONGER}, day='2030-03-04')


@pytest.mark.parametrize('more, fault', [
    *(({k: None}, '`%s` is missing' % k) for k in BET),
    ({'before': '" "'}, '`before` must be a text'), ({'before': '9'}, '`before` must be a text'),
    ({'expect': '"fewer"'}, '`expect` holds no number'), ({**LOOK, 'found': '"better"'}, '`found` holds no number'),
    ({'look': '"2030-02-04"'}, '`look` must be a day'), ({'look': '2030-02-04T10:00:00'}, '`look` must be a day'),
    ({'expects': '"x"'}, '`expects` is no name'), ({'look': '2030-01-07'}, 'its days must follow each other'),
    ({'found': '"17"'}, 'a look needs all of these: `found`, `result`, `then`'), ({**LOOK, 'found': None}, 'a look needs all of these'),
    ({**LOOK, 'result': '"good"'}, '`result` must be one of these: held, failed, unclear'), ({**LOOK, 'then': '"kept"'}, 'it failed, so'),
    ({**LONGER, 'again': None}, 'needs `again`'), ({**LONGER, 'result': '"held"'}, 'only an unclear result'),
    ({**LONGER, 'again': '2030-02-04'}, 'its days must follow each other'), ({'again': '2030-03-04'}, '`again` is for a second look')])
def test_what_breaks_a_rule_is_named(run, more, fault):
    said = run({**BET, **more}, ends=1)
    assert said.startswith('bet 1') and fault in said and 'Due' not in said


def test_a_fault_in_one_bet_hides_no_other_that_is_due(run):
    assert 'Due: bet 2' in run({**BET, 'look': None}, BET, ends=1)
    assert 'looked at' not in run({**BET, 'look': None}, {**BET, **LOOK}, args=['--score'], ends=1)


def test_not_too_many_are_open_at_once(run):
    assert '6 bets are open, and not more than 5' in run(*[BET] * 6, ends=1)
    assert '3 bets are open, and not more than 2' in run(BET, {**BET, **LONGER}, BET, {**BET, **LOOK}, head='most = 2\n', ends=1)
    assert run(*[BET] * 5, *[{**BET, **LOOK}] * 9, day='2030-01-08') == ''


def test_the_score_counts_what_was_looked_at(run):
    kept = {**LOOK, 'result': '"held"', 'then': '"kept"'}
    assert run({**BET, **LOOK}, {**BET, **kept}, {**BET, **kept}, {**BET, **LONGER}, BET, args=['--score']) == '3 looked at: 2 held, 1 failed, 0 unclear. 1 taken out. 2 open.\n'


@pytest.mark.parametrize('text', ['[[bet]', 'bet = 3\n', 'bets = []\n', 'most = 0\n', 'most = "5"\n', 'bet = [1]\n'])
def test_a_file_that_is_no_list_of_bets_is_not_called_fine(run, text):
    assert 'bets:' in run(head=text, ends=2)


def test_a_missing_file_is_not_called_fine(tmp_path, capsys):
    assert bets.main([str(tmp_path / 'none.toml')]) == 2


def test_the_example_in_the_guide_is_right(run):
    first, look = re.findall('```toml\n(.*?)```', pathlib.Path(ROOT, 'docs/improving.md').read_text(), re.S)
    assert 'Due: bet 1' in run(head=first) and run(head=first + look) == ''
