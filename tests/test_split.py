"""actions/split/split.py: a long run cut into slots of 50 minutes or less, each on its own machine, checked at the end."""
import json
import os
import sys

import pytest
import yaml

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
    assert [b['slot'] for b in split.plan(s)['slots']] == [b['slot'] for b in moved['slots']] == ['a', 'b']
    assert [b['slot'] for b in split.plan(s, only=['b'])['slots']] == ['b']
    for typo in (['02'], ['c'], ['b:2']):                      # a part, or a piece, the plan has not: refused
        with pytest.raises(split.SplitError, match='--only names what the plan has not'):
            split.plan(s, only=typo)
    with pytest.raises(split.SplitError, match='machines does not list'):
        split.plan(s, avoid=['hostd'])
    with pytest.raises(split.SplitError, match='no machine'):
        split.plan(settings(dict(name='a', minutes=1, machines=['hosted'])), avoid=['hosted'])


def test_a_part_run_again_on_another_processor_must_give_the_same_digest(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = split.plan(settings(dict(name='exact', minutes=10, cross=['arm'])))
    assert [(b['machine'], b.get('cross', False)) for b in p['slots']] == [('fast', False), ('arm', True)]
    for b, value, cpu in zip(p['slots'], ['abc', 'abc'], ['x86_64', 'aarch64']):
        b['parts'][0]['command'] = 'echo %s > "$SPLIT_DIGEST"' % value
        monkeypatch.setattr(split.platform, 'machine', lambda cpu=cpu: cpu)     # as the two runners report
        assert split.run(p, b['slot'], 'out') == 0
    assert split.check(p, 'out') == []
    p['slots'][1]['parts'][0]['command'] = 'echo abd > "$SPLIT_DIGEST"'
    split.run(p, p['slots'][1]['slot'], 'out')
    assert any('different results' in w for w in split.check(p, 'out'))


def test_a_comparison_that_cannot_be_made_is_refused_or_fails(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    s = settings(dict(name='exact', minutes=10, cross=['arm']))
    with pytest.raises(split.SplitError, match='avoided: the comparison cannot be made'):
        split.plan(s, avoid=['arm'])
    with pytest.raises(split.SplitError, match='one processor'):
        split.plan(s, avoid=['fast', 'hosted'])              # the part itself moved onto the cross machine
    with pytest.raises(split.SplitError, match='one processor'):
        split.plan(settings(dict(name='exact', minutes=10, cross=['hosted'])))      # x64 beside x64
    with pytest.raises(split.SplitError, match='one or the other'):
        split.plan(settings(dict(name='long', minutes=80, resume=True, cross=['arm'])))
    p = split.plan(s)                                       # no digest written: nothing was compared, and that fails
    for b in p['slots']:
        assert split.run(p, b['slot'], 'out') == 0
    assert split.check(p, 'out') == ['exact gave no digest ($SPLIT_DIGEST), and its result must be compared',
                                     'exact on arm gave no digest ($SPLIT_DIGEST), and its result must be compared']


def test_only_the_last_piece_of_a_part_that_resumes_is_compared_and_each_piece_finds_its_state(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = split.plan(settings(dict(name='fuzz', minutes=120, resume=True)))
    assert [b['slot'] for b in p['slots']] == ['fuzz-1of3', 'fuzz-2of3', 'fuzz-3of3']
    assert [n['digest'] for n in p['needs']] == [False, False, False]
    for b in p['slots']:                                    # each piece adds a line to what the piece before saved
        b['parts'][0]['command'] = 'echo "$SPLIT_PIECE" >> "$SPLIT_STATE/done"'
        assert split.run(p, b['slot'], 'out') == 0
    assert open('split-state/fuzz/done').read() == '1\n2\n3\n'
    assert split.check(p, 'out') == []


def test_the_check_fails_a_slot_that_is_missing_or_failed_and_takes_a_passed_rerun(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    s = settings(dict(name='a', minutes=40), dict(name='b', minutes=40))
    monkeypatch.setenv('GITHUB_RUN_ID', '1')
    p = split.plan(s)
    p['slots'][1]['parts'][0]['command'] = 'echo "$SPLIT_PIECE/$SPLIT_PIECES" > piece; exit 3'
    assert split.run(p, 'a', 'run1/a') == 0 and split.run(p, 'b', 'run1/b') == 1
    assert open('piece').read() == '1/1\n'
    assert split.check(p, 'run1') == ['b failed']
    assert split.check(p, 'run1/a') == ['b did not report: it was cancelled, never started or lost']
    monkeypatch.setenv('GITHUB_RUN_ID', '2')
    again = split.plan(s, only=['b'])                       # a run of b alone: it holds the whole run's needs
    assert again['partial'] and [b['slot'] for b in again['slots']] == ['b'] and again['needs'] == p['needs']
    again['slots'][0]['parts'][0]['command'] = 'true'
    assert split.run(again, 'b', 'run2') == 0
    assert split.check(again, 'run2') == ['a did not report: it was cancelled, never started or lost']
    assert split.check(again, '.') == []                    # with the earlier run's results gathered beside it
    assert split.check({'slots': [], 'needs': []}, '.') == ['the plan holds nothing to check']


def test_the_command_line_plans_runs_and_checks(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 's.json').write_text(json.dumps(settings(dict(name='a', minutes=5))))
    assert split.main(['plan', 's.json']) == 0
    (tmp_path / 'p.json').write_text(capsys.readouterr().out)
    assert split.main(['run', 'p.json', 'a', '--out', 'o']) == 0
    assert split.main(['check', 'p.json', 'o']) == 0 and 'every part of the run reported and passed' in capsys.readouterr().out
    assert split.main(['plan', 'p.json']) == 2 and 'machines names none' in capsys.readouterr().err


def test_the_example_workflow_checks_every_slot_even_when_one_fails():
    s = open(ROOT + '/examples/split.yml').read()
    assert 'workflow_dispatch:' in s and '\n  push:' not in s
    check = s[s.index('\n  check:'):]
    assert 'if: always()' in check and 'do: check' in check
    assert 'runs-on: ${{ matrix.runs_on }}' in s and 'fail-fast: false' in s and "waves: '2'" in s
    assert 'timeout-minutes: ${{ matrix.timeout }}' in s and 'overwrite: true' in s
    assert s.count('split-state-') >= 3 and 'run-id: ${{ inputs.earlier }}' in s and 'SPLIT_CONTROL' in s
    assert s.count('include-hidden-files: true') == 2 and 'gathered-${{ github.run_id }}-${{ github.run_attempt }}' in check
    assert 'pattern: split-*\n' not in s and 'pattern: split-slot-*' in check


def test_the_action_plans_writes_the_waves_and_refuses_more_waves_than_the_workflow_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 's.json').write_text(json.dumps(settings(dict(name='a', minutes=5), dict(name='b', minutes=5, after=['a']))))
    env = {'SPLIT_IN_DO': 'plan', 'SPLIT_IN_SETTINGS': 's.json', 'SPLIT_IN_PLAN': 'p.json', 'GITHUB_OUTPUT': str(tmp_path / 'out'), 'SPLIT_IN_WAVES': '2'}
    assert split.action(env) == 0
    out = dict(line.split('=', 1) for line in (tmp_path / 'out').read_text().splitlines())
    assert [json.loads(out['wave%d' % w])['include'][0]['slot'] for w in range(3)] == ['a', 'b', 'none']
    assert json.loads(out['wave0'])['include'][0]['timeout'] == 19            # 5 minutes, 4 of setup, 10 to spare
    assert split.action(dict(env, SPLIT_IN_DO='run', SPLIT_IN_SLOT='a')) == 0 and split.action(dict(env, SPLIT_IN_DO='run', SPLIT_IN_SLOT='b')) == 0
    assert split.action(dict(env, SPLIT_IN_DO='check', SPLIT_IN_GATHERED='split-out')) == 0
    with pytest.raises(split.SplitError, match='add a job'):
        split.action(dict(env, SPLIT_IN_WAVES='1'))
    with pytest.raises(split.SplitError, match='at most 3 waves'):
        split.action(dict(env, SPLIT_IN_WAVES='4'))
    with pytest.raises(split.SplitError, match='plan, run or check'):
        split.action(dict(env, SPLIT_IN_DO='build'))


def test_settings_that_do_not_hold_are_refused_in_words():
    for part, words in ((dict(minutes=5, command='true'), 'needs a name'), (dict(name='a/b', minutes=5, command='true'),
                        'needs a name'), (dict(name='a', minutes=5), 'no command'),
                        (dict(name='a', minutes=5, command='true', machines=['fst']), 'machines does not list')):
        with pytest.raises(split.SplitError, match=words):
            split.plan(dict(MACHINES, part=[part]))
    with pytest.raises(split.SplitError, match='above 0'):
        split.plan(settings(dict(name='a', minutes=5, resume=True), slot_minutes=0))


def test_the_guide_s_settings_plan_within_the_example_s_two_waves():
    import re
    import tomllib
    text = open(ROOT + '/docs/split.md').read()
    toml = re.search(r'```toml\n(.*?)```', text, re.S).group(1)
    p = split.plan(tomllib.loads(toml))
    assert p['waves'] <= 2 and [b['slot'] for b in p['slots'] if b['piece']] == ['long-fuzz-1of2', 'long-fuzz-2of2']
    assert [b['restore'] for b in p['slots'] if b['piece']] == ['', 'long-fuzz-1of2']


def test_a_long_slot_name_is_kept_short_and_a_later_piece_is_not_run_alone():
    p = split.plan(settings(*[dict(name='part-number-%02d' % i, minutes=1) for i in range(40)]))
    assert len(p['slots']) == 1 and len(p['slots'][0]['slot']) <= 60
    assert p['slots'][0]['slot'].startswith('part-number-')
    s = settings(dict(name='fuzz', minutes=90, resume=True))
    assert [b['slot'] for b in split.plan(s, only=['fuzz'])['slots']] == ['fuzz-1of2', 'fuzz-2of2']
    for piece in ('fuzz:1', 'fuzz:2'):
        with pytest.raises(split.SplitError, match='run the part again whole'):
            split.plan(s, only=[piece])


def test_results_of_another_commit_do_not_count_and_this_run_s_result_comes_first(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    s = settings(dict(name='a', minutes=40), dict(name='b', minutes=40))
    monkeypatch.setenv('GITHUB_SHA', 'aaa111')
    monkeypatch.setenv('GITHUB_RUN_ID', '1')
    first = split.plan(s)
    assert split.run(first, 'a', 'gathered/one') == 0 and split.run(first, 'b', 'gathered/one') == 0
    monkeypatch.setenv('GITHUB_RUN_ID', '2')
    again = split.plan(s, only=['a'])
    again['slots'][0]['parts'][0]['command'] = 'exit 1'
    assert split.run(again, 'a', 'gathered/two') == 1
    assert split.check(again, 'gathered') == ['a failed']                  # the older pass does not hide it
    monkeypatch.setenv('GITHUB_SHA', 'bbb222')
    other = split.plan(s)
    assert split.check(other, 'gathered/one')[0].startswith('slot a of run 1 is of another commit (aaa111)')


def test_a_result_of_another_cut_does_not_count_and_a_digest_left_from_before_is_not_read(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    two = split.plan(settings(dict(name='fuzz', minutes=90, resume=True)))
    for b in two['slots']:
        assert split.run(two, b['slot'], 'out') == 0
    three = split.plan(settings(dict(name='fuzz', minutes=140, resume=True)))
    assert split.check(three, 'out')[0] == 'fuzz piece 1 of 3 did not report: it was ' \
        'cancelled, never started or lost'
    p = split.plan(settings(dict(name='exact', minutes=10, cross=['arm'])))
    p['slots'][0]['parts'][0]['command'] = 'echo abc > "$SPLIT_DIGEST"'
    assert split.run(p, p['slots'][0]['slot'], 'o') == 0
    p['slots'][0]['parts'][0]['command'] = 'true'
    assert split.run(p, p['slots'][0]['slot'], 'o') == 0
    assert 'exact gave no digest ($SPLIT_DIGEST), and its result must be compared' in split.check(p, 'o')


def test_more_settings_that_do_not_hold_are_refused_in_words():
    cases = ((dict(name='none', minutes=5, command='true'), 'may not be named none'),
             (dict(name='a', minutes='5', command='true'), 'not as a number'),
             (dict(name='a', minutes=5, command='true', after='build'), 'not as a list'))
    for part, words in cases:
        with pytest.raises(split.SplitError, match=words):
            split.plan(dict(MACHINES, part=[part]))
    bare = {'machines': ['x', 'y'], 'part': [dict(name='a', minutes=5, command='true', cross=['y'])]}
    with pytest.raises(split.SplitError, match='give both x and y their arch'):
        split.plan(bare)
    with pytest.raises(split.SplitError, match='cannot run again alone'):
        split.plan(settings(dict(name='a', minutes=5, together='g', cross=['arm']), dict(name='b', minutes=5, together='g')))


def test_a_failure_wins_a_tie_and_a_together_group_keeps_its_order(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = split.plan(settings(dict(name='a', minutes=5)))
    assert split.run(p, 'a', 'z-old') == 0                  # sorts after the failure, and a tie of ranks
    p['slots'][0]['parts'][0]['command'] = 'exit 1'
    assert split.run(p, 'a', 'a-new') == 1
    assert split.check(p, '.') == ['a failed']
    with pytest.raises(split.SplitError, match='comes later in its together group'):
        split.plan(settings(dict(name='x', minutes=5, together='g', after=['y']), dict(name='y', minutes=5, together='g')))


def test_a_run_again_needs_a_machine_off_avoid_only_for_the_parts_it_runs():
    s = settings(dict(name='a', minutes=10, machines=['hosted']), dict(name='b', minutes=10),
                 dict(name='c', minutes=10, cross=['arm']))
    s['machines'] = ['hosted', 'service', 'arm']
    s['machine'] = {'hosted': {'arch': 'x64'}, 'service': {'arch': 'x64'}, 'arm': {'arch': 'arm64'}}
    with pytest.raises(split.SplitError):
        split.plan(s, avoid=['hosted'])                     # a, run again, would have no machine
    p = split.plan(s, avoid=['hosted', 'arm'], only=['b'])  # a and c are not run again
    assert [b['machine'] for b in p['slots']] == ['service']
    assert {(n['part'], n['on']) for n in p['needs']} == {('a', ''), ('b', ''), ('c', ''), ('c', 'arm')}


def test_an_earlier_runs_latest_attempt_counts_and_the_commands_do_not_see_the_actions_inputs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('SPLIT_IN_PLAN', 'mine')
    p = split.plan(settings(dict(name='a', minutes=5)))
    p['slots'][0]['parts'][0]['command'] = 'test -z "${SPLIT_IN_PLAN:-}"'
    assert split.run(p, 'a', 'out') == 0
    os.makedirs('g')
    for attempt, status in ((1, 'passed'), (2, 'failed')):
        with open('g/slot-a-%d.json' % attempt, 'w') as f:
            json.dump({'slot': 'a', 'run': 'old', 'attempt': attempt, 'status': status, 'sha': p['sha'],
                       'parts': {'a': {'status': status, 'piece': 1, 'pieces': 1, 'on': ''}}}, f)
    p['run'] = 'new'
    assert split.check(p, 'g') == ['a failed']                # the earlier run's latest attempt counts
    os.remove('g/slot-a-2.json')
    assert split.check(p, 'g') == []                          # an older attempt fills in for a missing result


def test_a_run_again_packs_the_parts_named_alone_and_the_command_line_refuses_what_it_does_not_know(capsys):
    s = settings(dict(name='a', minutes=30), dict(name='b', minutes=20))
    assert len(split.plan(s)['slots']) == 1                   # a and b share a slot
    p = split.plan(s, only=['b'])
    assert [[x['name'] for x in b['parts']] for b in p['slots']] == [['b']]
    assert {n['part'] for n in p['needs']} == {'a', 'b'}
    assert split.main(['plan', 'x.toml', '--only']) == 2 and split.main(['plan', 'x.toml', '--onyl', 'b']) == 2
    assert 'plan takes --avoid MACHINE and --only PART' in capsys.readouterr().err


def test_a_comparison_on_one_processor_fails_whatever_the_system_calls_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    s = settings(dict(name='a', minutes=5, cross=['arm']))
    s['machines'] = ['fast', 'arm']
    s['machine'] = {'fast': {'arch': 'x64'}, 'arm': {'arch': 'arm64'}}
    p = split.plan(s)
    for pair, family in ((('x86_64', 'AMD64'), 'x86_64'), (('aarch64', 'arm64'), 'aarch64')):   # Linux, Windows, macOS
        for b, cpu in zip(p['slots'], pair):
            b['parts'][0]['command'] = 'echo same > "$SPLIT_DIGEST"'
            monkeypatch.setattr(split.platform, 'machine', lambda cpu=cpu: cpu)
            assert split.run(p, b['slot'], 'out') == 0
        assert split.check(p, 'out') == ['part a was compared on one processor (%s) only: give each machine its true '
                                         'arch' % family]


def test_a_link_in_the_state_is_kept_and_run_refuses_what_it_does_not_know(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    q = split.plan(settings(dict(name='f', minutes=90, resume=True)))
    q['slots'][0]['parts'][0]['command'] = 'ln -s /nowhere "$SPLIT_STATE/link"'
    assert split.run(q, q['slots'][0]['slot'], 'out') == 0
    assert os.path.islink('split-state-out/f/link')
    assert split.main(['run', 'p.json', 'a', '--out']) == 2 and split.main(['run', 'p.json', 'a', '--to', 'x']) == 2


def test_every_wave_job_of_the_example_clears_what_an_earlier_job_left_before_it_fetches_anything():
    flow = yaml.safe_load(open(os.path.join(ROOT, 'examples', 'split.yml'), encoding='utf-8'))
    waves = [j for name, j in flow['jobs'].items() if name.startswith('wave')]
    assert len(waves) >= 2
    for job in waves:
        steps = job['steps']
        clear = next(i for i, st in enumerate(steps) if 'rm -rf' in st.get('run', ''))
        assert set(steps[clear]['run'].split()[2:]) == {'split-out', 'split-state', 'split-state-out'}
        assert steps[clear].get('shell') == 'bash'
        assert all(i > clear for i, st in enumerate(steps) if st.get('uses', '').startswith('actions/'))
