import datetime
import json
import subprocess
import sys

import pytest
from conftest import ROOT, load

claims = load('coordination/agent_claims.py')


@pytest.fixture
def team(box, monkeypatch, capsys):
    box.commit('first', readme='hello')
    box.push('main')

    def do(*args, who='ann', expect=0):
        assert claims.main(['--as', who, *map(str, args)]) == expect
        got = capsys.readouterr()
        return got.out + got.err

    def later(hours):
        real = datetime.datetime.now(datetime.timezone.utc)
        monkeypatch.setattr(claims, 'now', lambda: (real + datetime.timedelta(hours=hours)).replace(microsecond=0))

    box.do, box.later = do, later
    return box


def test_only_one_holds_an_issue(team):
    assert 'claimed #7 for ann' in team.do('claim', 7)
    assert '#7 is held by ann' in team.do('claim', 7, who='bob', expect=3)
    assert team.remote_branches() == {'main', 'held/issue-7'}


def test_release_and_claim_again(team):
    team.do('claim', 7)
    team.do('release', 7, '--note', 'half done,\nsee the branch')
    assert 'nothing is claimed' in team.do('status')
    assert team.sh('git', 'log', '--format=%s', 'held/issue-7', cwd=team.remote).splitlines() == ['issue 7 given back', 'issue 7 held']
    team.do('claim', 7, who='bob')
    history = team.do('status', 7)
    assert len(history.splitlines()) == 3 and 'half done, see the branch' in history


def test_an_expired_claim_can_be_taken_over(team):
    team.do('claim', 7, '--hours', 2)
    team.later(3)
    assert 'EXPIRED' in team.do('status')
    assert 'taken over from ann' in team.do('claim', 7, who='bob')
    assert 'not yours' in team.do('renew', 7, expect=3)


def test_renew_keeps_the_note(team):
    team.do('claim', 7, '--hours', 1, '--note', 'the parser')
    team.do('renew', 7, '--hours', 5)
    team.later(3)
    assert 'held by ann' in team.do('status') and 'the parser' in team.do('status')


def test_what_one_agent_holds(team):
    team.do('claim', 7)
    team.do('claim', 8, who='bob')
    assert '#8' not in team.do('status', '--of', 'ann') and '#7' in team.do('status', '--of', 'ann')
    assert 'eve holds nothing' in team.do('status', '--of', 'eve')
    for wrong in (['--of', ''], [7, '--of', 'ann']):  # an unset variable would list everybody's
        with pytest.raises(SystemExit):
            team.do('status', *wrong)


def test_handover(team):
    team.do('claim', 7)
    team.do('handover', 7, '--to', 'bob', '--note', 'tests are missing')
    assert 'not yours' in team.do('release', 7, expect=3)
    team.do('release', 7, who='bob')


def test_what_is_not_yours_stays(team):
    for step in (['renew', 7], ['release', 7], ['handover', 7, '--to', 'bob']):
        assert '#7 is not yours: free' in team.do(*step, expect=3)


def test_the_slower_of_two_is_refused(team, monkeypatch):
    """Both saw the issue free, then both pushed."""
    seen = claims.current(claims.Shared(), 7)
    team.do('claim', 7, who='bob')
    monkeypatch.setattr(claims, 'current', lambda shared, issue: seen)
    assert 'somebody else took a step' in team.do('claim', 7, expect=3)
    monkeypatch.undo()


def test_two_who_take_over_at_once(team, monkeypatch):
    team.do('claim', 7, '--hours', 1)
    team.later(2)
    seen = claims.current(claims.Shared(), 7)
    team.do('claim', 7, who='bob')
    monkeypatch.setattr(claims, 'current', lambda shared, issue: seen)
    assert 'somebody else took a step' in team.do('claim', 7, who='cat', expect=3)


def test_many_at_once(team):
    ps = [subprocess.Popen([sys.executable, ROOT + '/coordination/agent_claims.py', '--as', 'a%d' % i, 'claim', '9'],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(6)]
    out = [(p.wait(), p.stderr.read()) for p in ps]
    assert sorted(code for code, _ in out) == [0, 3, 3, 3, 3, 3], out


def test_a_foreign_branch_is_never_taken_for_free(team):
    team.sh('git', 'push', '-q', 'origin', 'main:refs/heads/held/issue-7')
    assert 'unreadable' in team.do('claim', 7, expect=3)


def test_a_number_is_given_out_once(team):
    team.do('reserve', 'migration', '0042')
    assert 'reserved already' in team.do('reserve', 'migration', '0042', who='bob', expect=3)
    for bad in (('migration', 'a/b'), ('migration', '..'), ('-x', '1'), ('migration', 'x.lock')):
        assert team.do('reserve', '--', *bad, expect=1)


def test_a_private_place_for_a_public_project(team, tmp_path, monkeypatch):
    team.sh('git', 'init', '-q', '--bare', str(tmp_path / 'private.git'), cwd=tmp_path)
    monkeypatch.setenv('CLAIMS_REMOTE', str(tmp_path / 'private.git'))
    monkeypatch.setenv('CLAIMS_PREFIX', 'website/')
    team.do('claim', 7)
    assert '#7' in team.do('status') and team.remote_branches() == {'main'}
    assert team.sh('git', 'for-each-ref', '--format=%(refname)', cwd=tmp_path / 'private.git') == 'refs/heads/website/held/issue-7'
    monkeypatch.setenv('CLAIMS_PREFIX', 'website')
    assert 'end in /' in team.do('status', expect=1)


def test_nothing_personal_is_recorded(team):
    team.do('claim', 7)
    who = team.sh('git', 'log', '-1', '--format=%an %ae %cn %ce %ai', 'held/issue-7', cwd=team.remote)
    assert who.startswith('ann coordination@localhost ann coordination@localhost') and who.endswith('+0000')


def test_an_unreachable_remote_is_an_error_not_a_refusal(team, monkeypatch, tmp_path):
    monkeypatch.setenv('CLAIMS_REMOTE', str(tmp_path / 'nowhere.git'))
    team.do('claim', 7, expect=1)


@pytest.mark.parametrize('args', [['claim', '7'], ['--as', 'two words', 'claim', '7'], ['--as', 'ann', 'claim', '7', '--hours', '0'],
                                  ['--as', 'ann', 'handover', '7', '--to', 'x\ny']])
def test_wrong_usage(team, args):
    with pytest.raises(SystemExit) as e:
        claims.main(args)
    assert e.value.code == 2


def test_what_can_start(team):
    team.answer('repos/{owner}/{repo}/issues?state=open&per_page=100', [
        {'number': 1, 'title': 'One', 'body': None},
        {'number': 2, 'title': 'Two', 'body': 'Depends on #1.'},
        {'number': 3, 'title': 'Three', 'body': '## Needs\n\n- #99, which is closed\n\n## Notes\n\nLike #1.'},
        {'number': 4, 'title': 'Four', 'body': '## Needs\n\n- #1\n- #99'},
        {'number': 5, 'title': 'Five', 'body': 'Needs: nothing. See other/project#1'},
        {'number': 6, 'title': 'Six', 'body': '#1 is related'}])
    team.do('claim', 5)
    assert [i['issue'] for i in json.loads(team.do('ready', '--json'))] == [1, 3, 6]
    team.later(9)
    assert '#5' in team.do('ready')


def test_a_project_can_name_its_branches_and_its_waiting_words(team, monkeypatch):
    monkeypatch.setenv('CLAIMS_ISSUE_BRANCH', 'lock/{number}/issue')
    monkeypatch.setenv('CLAIMS_RESERVE_BRANCH', 'taken/{id}-{kind}')
    team.do('claim', 7)
    assert '#7 is held by ann' in team.do('claim', 7, who='bob', expect=3)
    team.do('reserve', 'number', 5)
    team.do('reserve', 'number', 5, who='bob', expect=3)
    assert team.remote_branches() == {'main', 'lock/7/issue', 'taken/5-number'}
    team.do('handover', 7, '--to', 'bob')
    assert '#7' in team.do('status') and 'bob' in team.do('status')
    team.do('release', 7, who='bob')
    assert 'nothing is claimed' in team.do('status')
    monkeypatch.setenv('CLAIMS_WAITS', 'braucht, wartet auf')
    assert claims.needs('Braucht #3\nWartet auf: #4\nNeeds #5\nbrauchten #6') == {3, 4}


@pytest.mark.parametrize('name, form', [('CLAIMS_ISSUE_BRANCH', 'held/issue'), ('CLAIMS_ISSUE_BRANCH', 'held/{number}/{number}'),
                                        ('CLAIMS_ISSUE_BRANCH', 'a b{number}'), ('CLAIMS_ISSUE_BRANCH', 'h*/{number}'),
                                        ('CLAIMS_RESERVE_BRANCH', 'used/{id}')])
def test_a_wrong_branch_form_is_refused(team, monkeypatch, name, form):
    monkeypatch.setenv(name, form)
    assert name in team.do('claim', 7, expect=1)
