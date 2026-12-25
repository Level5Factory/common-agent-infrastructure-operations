"""tools/split.py: a long run cut into slots of 50 minutes or less, each on its own machine, checked at the end."""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT + '/actions/split')
import split  # noqa: E402

MACHINES = {'machines': ['fast', 'hosted', 'arm'],
            'machine': {'fast': {'runs_on': 'fast-4cpu', 'arch': 'x64'}, 'hosted': {'runs_on': 'ubuntu-latest', 'arch': 'x64'},
                        'arm': {'runs_on': 'ubuntu-24.04-arm', 'arch': 'arm64'}}}


def settings(*parts, **kw):
    return dict(MACHINES, part=[dict(command='true', **p) for p in parts], **kw)


def test_short_parts_share_slots_of_at_most_fifty_minutes_longest_first():
    p = split.plan(settings(dict(name='a', minutes=30), dict(name='b', minutes=25), dict(name='c', minutes=20),
                            dict(name='d', minutes=15)))
    assert [sorted(x['name'] for x in b['parts']) for b in p['slots']] == [['a', 'c'], ['b', 'd']]
    assert all(b['minutes'] <= 50 and b['wave'] == 0 and b['runs_on'] == 'fast-4cpu' for b in p['slots'])
    assert p['minutes'] == {'whole': 94.0, 'split': 98.0, 'longest_wait': 54.0}       # each slot adds its own setup


def test_a_part_that_waits_runs_in_a_later_wave():
    p = split.plan(settings(dict(name='build', minutes=10), dict(name='test', minutes=10, after=['build'])))
    assert [(b['wave'], b['parts'][0]['name']) for b in p['slots']] == [(0, 'build'), (1, 'test')]
    with pytest.raises(split.SplitError, match='circle'):
        split.plan(settings(dict(name='a', minutes=1, after=['b']), dict(name='b', minutes=1, after=['a'])))
    with pytest.raises(split.SplitError, match='no part'):
        split.plan(settings(dict(name='a', minutes=1, after=['nothing'])))


def test_a_long_part_that_resumes_is_cut_into_pieces_one_wave_after_another():
    p = split.plan(settings(dict(name='fuzz', minutes=120, resume=True), dict(name='after', minutes=5, after=['fuzz'])))
    fuzz = [(b['wave'], b['parts'][0]['piece'], b['parts'][0]['pieces']) for b in p['slots'] if b['parts'][0]['name'] == 'fuzz']
    assert fuzz == [(0, 1, 3), (1, 2, 3), (2, 3, 3)]
    assert [b['wave'] for b in p['slots'] if b['parts'][0]['name'] == 'after'] == [3]
    with pytest.raises(split.SplitError, match='cannot carry on'):
        split.plan(settings(dict(name='long', minutes=80)))


def test_timings_compared_stay_in_one_slot_on_one_machine():
    p = split.plan(settings(dict(name='old', minutes=20, together='bench'), dict(name='new', minutes=20, together='bench'),
                            dict(name='x', minutes=45)))
    bench = [b for b in p['slots'] if any(x['name'] == 'old' for x in b['parts'])]
    assert len(bench) == 1 and [x['name'] for x in bench[0]['parts']] == ['old', 'new']
    with pytest.raises(split.SplitError, match='more than a slot'):
        split.plan(settings(dict(name='a', minutes=30, together='g', resume=True), dict(name='b', minutes=30, together='g')))


def test_each_slot_takes_its_own_machine_and_moves_off_one_that_is_avoided():
    s = settings(dict(name='a', minutes=40), dict(name='b', minutes=40, machines=['hosted', 'arm']))
    assert [b['machine'] for b in split.plan(s)['slots']] == ['fast', 'hosted']
    moved = split.plan(s, avoid=['fast', 'hosted'])
    assert [b['machine'] for b in moved['slots']] == ['arm', 'arm'] and moved['slots'][0]['runs_on'] == 'ubuntu-24.04-arm'
    assert [b['slot'] for b in split.plan(s, only=['02'])['slots']] == ['02']
    with pytest.raises(split.SplitError, match='no machine'):
        split.plan(settings(dict(name='a', minutes=1, machines=['hosted'])), avoid=['hosted'])


def test_a_part_run_again_on_another_processor_must_give_the_same_digest(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = split.plan(settings(dict(name='exact', minutes=10, cross=['arm'])))
    assert [(b['machine'], b.get('cross', False)) for b in p['slots']] == [('fast', False), ('arm', True)]
    for b, value in zip(p['slots'], ['abc', 'abc']):
        b['parts'][0]['command'] = 'echo %s > "$SPLIT_DIGEST"' % value
        assert split.run(p, b['slot'], 'out') == 0
    assert split.check(p, 'out') == []
    p['slots'][1]['parts'][0]['command'] = 'echo abd > "$SPLIT_DIGEST"'
    split.run(p, p['slots'][1]['slot'], 'out')
    assert any('different results' in w for w in split.check(p, 'out'))


def test_the_check_fails_a_slot_that_is_missing_or_failed_and_takes_a_passed_rerun(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = split.plan(settings(dict(name='a', minutes=40), dict(name='b', minutes=40)))
    p['slots'][1]['parts'][0]['command'] = 'echo "$SPLIT_PIECE/$SPLIT_PIECES" > piece; exit 3'
    assert split.run(p, '01', 'run1/a') == 0 and split.run(p, '02', 'run1/b') == 1
    assert open('piece').read() == '1/1\n'
    assert split.check(p, 'run1') == ['slot 02 (fast) failed', 'part b did not pass in slot 02']
    assert split.check(p, 'run1/a') == ['slot 02 (fast) did not report: it was cancelled, never started or lost']
    p['slots'][1]['parts'][0]['command'] = 'true'
    assert split.run(p, '02', 'run2') == 0                  # run again on its own, its artifact gathered beside the first
    assert split.check(p, '.') == []


def test_the_command_line_plans_runs_and_checks(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 's.json').write_text(json.dumps(settings(dict(name='a', minutes=5))))
    assert split.main(['plan', 's.json']) == 0
    (tmp_path / 'p.json').write_text(capsys.readouterr().out)
    assert split.main(['run', 'p.json', '01', '--out', 'o']) == 0
    assert split.main(['check', 'p.json', 'o']) == 0 and 'every slot ran and passed' in capsys.readouterr().out
    assert split.main(['plan', 'p.json']) == 2 and 'machines names none' in capsys.readouterr().err


def test_the_example_workflow_checks_every_slot_even_when_one_fails():
    s = open(ROOT + '/examples/split.yml').read()
    assert 'workflow_dispatch:' in s and '\n  push:' not in s
    check = s[s.index('\n  check:'):]
    assert 'if: always()' in check and 'do: check' in check
    assert 'runs-on: ${{ matrix.runs_on }}' in s and 'fail-fast: false' in s and "waves: '2'" in s


def test_the_action_plans_writes_the_waves_and_refuses_more_waves_than_the_workflow_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 's.json').write_text(json.dumps(settings(dict(name='a', minutes=5), dict(name='b', minutes=5, after=['a']))))
    env = {'DO': 'plan', 'SETTINGS': 's.json', 'PLAN': 'p.json', 'GITHUB_OUTPUT': str(tmp_path / 'out'), 'WAVES': '2'}
    assert split.action(env) == 0
    out = dict(line.split('=', 1) for line in (tmp_path / 'out').read_text().splitlines())
    assert [json.loads(out['wave%d' % w])['include'][0]['slot'] for w in range(3)] == ['01', '02', 'none']
    assert split.action(dict(env, DO='run', SLOT='01')) == 0 and split.action(dict(env, DO='run', SLOT='02')) == 0
    assert split.action(dict(env, DO='check', GATHERED='split-out')) == 0
    with pytest.raises(split.SplitError, match='add a job'):
        split.action(dict(env, WAVES='1'))
    with pytest.raises(split.SplitError, match='plan, run or check'):
        split.action(dict(env, DO='build'))
