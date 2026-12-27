import json

import pytest
from conftest import load

mg = load('actions/main-guard/main_guard.py')
OLD, NEW = 'a' * 40, 'b' * 40
PULLS = 'repos/example/project/commits/%s/pulls' % NEW
MERGED = {'number': 4, 'merged_at': '2026-01-01T00:00:00Z', 'base': {'ref': 'main'}}


def push(**more):
    return {'ref': 'refs/heads/main', 'before': OLD, 'after': NEW, 'forced': False, 'pusher': {'name': 'sam'},
            'commits': [{'message': 'first'}, {'message': 'quick `fix` @all\n\nmore'}], 'repository': {'default_branch': 'main'}, **more}


@pytest.fixture
def guard(box, monkeypatch):
    monkeypatch.setenv('GITHUB_REPOSITORY', 'example/project')
    monkeypatch.setenv('GUARD_PATIENCE', '0')
    box.answer('repos/example/project/issues', {'number': 1})

    def run(event, pulls=()):
        box.answer(PULLS, pulls if pulls == 'down' else list(pulls))
        (box.tmp / 'event.json').write_text(json.dumps(event))
        monkeypatch.setenv('GITHUB_EVENT_PATH', str(box.tmp / 'event.json'))
        mg.main()
        return [dict(a.split('=', 1) for a in c if a.startswith(('title=', 'body=')))
                for c in box.log('calls.jsonl') if 'repos/example/project/issues' in c]
    run.box = box
    return run


def test_a_direct_push_is_reported(guard, monkeypatch):
    monkeypatch.setenv('GUARD_NOTE', 'See CONTRIBUTING.md.')
    (issue,) = guard(push())
    assert issue['title'] == 'Unexpected push to main: no pull request'
    for part in ("`quick 'fix' @all`", '2 commit(s)', '`sam`', 'See CONTRIBUTING.md.', NEW):
        assert part in issue['body']


def test_a_merge_is_not_reported(guard):
    assert guard(push(), [MERGED]) == []


@pytest.mark.parametrize('pull', [{**MERGED, 'base': {'ref': 'next'}}, {**MERGED, 'merged_at': None}])
def test_another_pull_request_does_not_account_for_it(guard, pull):
    assert len(guard(push(), [pull])) == 1


def test_a_replaced_history_is_reported_whatever_github_says(guard, capsys):
    (issue,) = guard(push(forced=True), 'down')
    assert issue['title'] == 'Unexpected push to main: history replaced'
    assert 'is not known' in capsys.readouterr().out


def test_both_at_once(guard):
    (issue,) = guard(push(forced=True))
    assert issue['title'].endswith('history replaced and no pull request')


def test_nothing_is_guessed_when_github_is_down(guard):
    assert guard(push(), 'down') == []


def test_an_issue_that_cannot_be_opened_fails_nothing(guard, capsys):
    guard.box.answer('repos/example/project/issues', 'down')
    guard(push())
    out = capsys.readouterr().out
    assert 'could not be opened' in out and 'No merged pull request' in out


@pytest.mark.parametrize('more', [{'before': '0' * 40}, {'after': '0' * 40}, {'ref': 'refs/heads/topic'}, {'ref': 'refs/tags/main'}])
def test_what_is_allowed(guard, more):
    assert guard(push(**more)) == []


def test_another_default_branch(guard):
    assert len(guard(push(ref='refs/heads/trunk', repository={'default_branch': 'trunk'}))) == 1


@pytest.mark.parametrize('answers_after, patience, found, pauses', [(0, 60, 4, []), (2, 60, 4, [5, 10]), (99, 60, None, [5, 10, 20, 25]),
                                                                    (99, 3, None, [3]), (99, 0, None, [])])
def test_github_gets_time_to_connect_a_commit(monkeypatch, answers_after, patience, found, pauses):
    asked, waits = [], []
    monkeypatch.setattr(mg.hosting, 'ask', lambda path: asked.append(path) or ([MERGED] if len(asked) > answers_after else []))
    assert mg.pull_request_for('example/project', 'main', NEW, patience, waits.append) == found
    assert waits == pauses
