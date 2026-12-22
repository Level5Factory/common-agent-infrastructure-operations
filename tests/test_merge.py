import json

import pytest
from conftest import load

mg = load('actions/merge/merge.py')
REPO, SHA, RUN = 'example/project', 'c' * 40, '77'
AT = 'repos/%s/' % REPO
PAGE = '?per_page=100&page=1'
PULL = {'number': 5, 'state': 'open', 'draft': False, 'mergeable': True, 'labels': [], 'base': {'ref': 'main'},
        'head': {'sha': SHA, 'repo': {'full_name': REPO}}}


def check(name, conclusion='success', run='12', id=1, app='github-actions'):
    return {'id': id, 'name': name, 'status': 'completed' if conclusion else 'in_progress', 'conclusion': conclusion,
            'details_url': 'https://github.com/%s/actions/runs/%s/job/1' % (REPO, run), 'app': {'slug': app}}


OWN = check('merge', None, run=RUN, id=50)


@pytest.fixture
def ready(box):
    """A pull request with nothing in its way.  Call it to try the merge; it returns None, or why it was left open."""
    def set_up(pull=PULL, files=('a.py',), reviews=(), checks=(OWN,), statuses=()):
        box.answer(AT + 'pulls/5', pull)
        box.answer(AT + 'pulls/5/files' + PAGE, [f if isinstance(f, dict) else {'filename': f} for f in files])
        box.answer(AT + 'pulls/5/reviews' + PAGE, list(reviews))
        box.answer(AT + 'commits/%s/check-runs' % SHA + PAGE, {'check_runs': list(checks)})
        box.answer(AT + 'commits/%s/status' % SHA, {'statuses': list(statuses)})
        box.answer(AT + 'pulls/5/merge', {'merged': True})

    def attempt(patience=0, pause=lambda s: None):
        try:
            mg.merge(REPO, 5, SHA, RUN, 'squash', ['.github/workflows/*'], 'hold', patience, pause)
        except mg.Leave as e:
            assert not merges()
            return str(e)
        assert len(merges()) == 1

    def merges():
        return [c for c in box.log('calls.jsonl') if AT + 'pulls/5/merge' in c]
    attempt.set_up, attempt.merges, attempt.box = set_up, merges, box
    set_up()
    return attempt


def test_it_merges_the_commit_that_was_reviewed(ready):
    assert ready(patience=0) is None
    (call,) = ready.merges()
    assert 'sha=' + SHA in call and 'merge_method=squash' in call and call[call.index('-X') + 1] == 'PUT'


@pytest.mark.parametrize('change, reason', [
    ({'state': 'closed'}, 'already closed'),
    ({'draft': True}, 'a draft'),
    ({'head': {'sha': 'd' * 40, 'repo': {'full_name': REPO}}}, 'newer commit'),
    ({'head': {'sha': SHA, 'repo': {'full_name': 'stranger/project'}}}, 'fork'),
    ({'head': {'sha': SHA, 'repo': None}}, 'fork'),
    ({'labels': [{'name': 'hold'}]}, 'label "hold"'),
    ({'mergeable': False}, 'conflicts with main'),
    ({'mergeable': None}, 'work out if it can merge'),
])
def test_a_pull_request_that_is_not_ready_is_left(ready, change, reason):
    ready.set_up(pull={**PULL, **change})
    assert reason in ready()


@pytest.mark.parametrize('file', ['.github/workflows/test.yml', {'filename': 'x.yml', 'previous_filename': '.github/workflows/x.yml'}])
def test_a_change_to_the_workflows_is_for_a_person(ready, file):
    ready.set_up(files=['a.py', file])
    assert 'a person merges it' in ready()


def review(state, who='sam'):
    return {'state': state, 'user': {'login': who}}


def test_a_person_who_asked_for_changes_is_heard(ready):
    ready.set_up(reviews=[review('CHANGES_REQUESTED'), review('COMMENTED'), review('APPROVED', 'ann')])
    assert 'asked for changes' in ready()


def test_until_that_person_approves(ready):
    ready.set_up(reviews=[review('CHANGES_REQUESTED'), review('APPROVED')])
    assert ready() is None


@pytest.mark.parametrize('conclusion', ['failure', 'cancelled', 'timed_out', 'action_required'])
def test_a_check_that_did_not_pass_keeps_it_open(ready, conclusion):
    ready.set_up(checks=[OWN, check('test', conclusion)])
    assert 'did not pass: test' in ready()


def test_so_does_a_status_from_elsewhere(ready):
    ready.set_up(statuses=[{'context': 'ci/other', 'state': 'error'}])
    assert 'ci/other' in ready()


def test_only_the_latest_run_of_a_check_counts(ready):
    ready.set_up(checks=[OWN, check('test', 'success', id=9), check('test', 'failure', id=8)])
    assert ready() is None


def test_an_earlier_run_of_this_workflow_does_not_count(ready):
    ready.set_up(checks=[OWN, check('merge', 'cancelled', run='70')])
    assert ready() is None


def test_but_another_app_cannot_hide_behind_its_name(ready):
    ready.set_up(checks=[OWN, check('merge', 'failure', app='other-app')])
    assert 'did not pass: merge' in ready()


def test_it_waits_for_a_check_that_is_running(ready):
    ready.set_up(checks=[OWN, check('test', None)])
    pauses = []

    def pause(seconds):
        pauses.append(seconds)
        if len(pauses) == 3:
            ready.set_up(checks=[OWN, check('test')])
    assert ready(patience=600, pause=pause) is None and pauses == [5, 10, 20]


def test_but_not_for_ever(ready):
    ready.set_up(checks=[OWN, check('test', None)])
    pauses = []
    assert 'Still waiting for test after 60 seconds' in ready(patience=60, pause=pauses.append)
    assert sum(pauses) == 60


@pytest.fixture
def main(ready, monkeypatch, tmp_path, capsys):
    """Run the action as GitHub does, and return what it said."""
    def run(**settings):
        (tmp_path / 'event.json').write_text(json.dumps({'pull_request': PULL}))
        for name, value in {**dict(GITHUB_EVENT_PATH=tmp_path / 'event.json', GITHUB_REPOSITORY=REPO, GITHUB_RUN_ID=RUN, MERGE_METHOD='squash',
                                   MERGE_BY_HAND='', MERGE_HOLD_LABEL='hold', MERGE_PATIENCE='0', GITHUB_STEP_SUMMARY=tmp_path / 'summary'), **settings}.items():
            monkeypatch.setenv(name, str(value))
        mg.main()
        assert (tmp_path / 'summary').read_text().strip() == capsys.readouterr().out.splitlines()[-1]
        return (tmp_path / 'summary').read_text()
    return run


def test_it_says_that_it_merged(main):
    assert main() == 'Merged.\n'


def test_when_github_refuses_the_log_says_why_and_the_job_does_not_fail(ready, main):
    ready.box.answer(AT + 'pulls/5/merge', 'down')
    assert 'Left open. GitHub did not answer' in main()


def test_each_line_is_one_pattern(ready, main):
    ready.set_up(files=['docs/my plan.md'])
    assert 'docs/my plan.md, so a person' in main(MERGE_BY_HAND='secret/*\n\n  docs/my plan.md\n')
