import datetime
import json
import sys

import pytest
from conftest import load

mg = load('actions/merge/merge.py')
REPO, SHA, RUN = 'example/project', 'c' * 40, '77'
AT = 'repos/%s/' % REPO
PAGE = '?per_page=100&page=1'
PULL = {'number': 5, 'state': 'open', 'draft': False, 'mergeable': True, 'labels': [], 'base': {'ref': 'main'},
        'title': 'Greet', 'body': 'Closes #30', 'additions': 200, 'deletions': 100,
        'head': {'sha': SHA, 'repo': {'full_name': REPO}}}


def check(name, conclusion='success', run='12', id=1, app='github-actions', suite=1):
    return {'id': id, 'name': name, 'status': 'completed' if conclusion else 'in_progress', 'conclusion': conclusion,
            'details_url': 'https://github.com/%s/actions/runs/%s/job/1' % (REPO, run), 'app': {'slug': app}, 'check_suite': {'id': suite}}


def flow(id, conclusion='success', workflow=1, name='CI', event='pull_request', repo=REPO):
    """One run of a workflow."""
    return {'id': int(id), 'workflow_id': workflow, 'event': event, 'name': name, 'head_repository': {'full_name': repo}, 'path': '.github/workflows/a.yml',
            'status': 'completed' if conclusion else 'in_progress', 'conclusion': conclusion}


OWN, OWN_RUN = check('merge', None, run=RUN, id=50), flow(RUN, None, workflow=2, name='review and merge')
ALL = ['build: all', 'types: all', 'tests: all', 'lint: all', 'secrets: scan', 'security: scan']
PASSED = [check('all', id=60), check('scan', id=61)]


@pytest.fixture
def ready(box):
    """A pull request with nothing in its way.  Call it to try the merge; it returns None, or why it was left open."""
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=90)).strftime('%Y-%m-%dT00:00:00Z')

    def set_up(pull=PULL, files=('a.py',), reviews=(), checks=(OWN,), statuses=(), needed=PASSED, commits=(), runs=(OWN_RUN, flow(12))):
        box.answer(AT + 'pulls/5', pull)
        box.answer(AT + 'pulls/5/files' + PAGE, [f if isinstance(f, dict) else {'filename': f} for f in files])
        box.answer(AT + 'pulls/5/reviews' + PAGE, list(reviews))
        box.answer(AT + 'commits/%s/check-runs' % SHA + PAGE, {'check_runs': [*checks, *needed]})
        box.answer(AT + 'commits/%s/status' % SHA + PAGE, {'statuses': list(statuses)})
        box.answer(AT + 'commits?sha=main&since=%s&per_page=100&page=1' % since, [{'commit': {'message': m}} for m in commits])
        box.answer(AT + 'actions/runs/' + RUN, OWN_RUN)
        box.answer(AT + 'actions/runs?head_sha=%s&per_page=100&page=1' % SHA, {'workflow_runs': list(runs)})
        box.answer(AT + 'pulls/5/merge', {'merged': True})

    def attempt(patience=0, pause=lambda s: None):
        try:
            mg.merge(REPO, 5, SHA, 'main', RUN, 'squash', ALL, 300, ['default', 'policy/*'], ['hold', 'needs: owner'], 2, 90, patience, pause)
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
    ({'labels': [{'name': 'bug'}, {'name': 'needs: owner'}]}, 'label "needs: owner"'),
    ({'mergeable': False}, 'conflicts with main'),
    ({'mergeable': None}, 'work out if it can merge'),
    ({'additions': 201}, '301 lines'),
    ({'base': {'ref': 'release'}}, 'reviewed for main and now goes into release'),
])
def test_a_pull_request_that_is_not_ready_is_left(ready, change, reason):
    ready.set_up(pull={**PULL, **change})
    assert reason in ready()


@pytest.mark.parametrize('file', [
    '.github/workflows/test.yml', {'filename': 'x.yml', 'previous_filename': '.github/workflows/x.yml'}, 'app/package-lock.json', 'uv.lock',
    'go.sum', 'requirements-dev.txt', 'AGENTS.md', 'lib/agents.md', '.claude/settings.json', 'app/.claude/skills/a/run.py', '.gitleaks.toml', '.github/land.toml', '.github/release-lines.toml', 'app/pytest.ini', 'policy/a.toml',
    'prompteng.toml', 'prompts/guide/branches.md', 'cognition.toml', 'agent-policy.toml', 'app/memory.toml'])
def test_a_change_to_workflows_lockfiles_or_agent_policy_is_for_a_person(ready, file):
    ready.set_up(files=['a.py', file])
    assert 'a person merges it' in ready()


def test_more_files_than_github_lists_are_for_a_person(ready, monkeypatch):
    every = mg.every
    monkeypatch.setattr(mg, 'every', lambda path, key=None: [{'filename': 'a.py'}] * 3000 if path.endswith('/files') else every(path, key))
    assert 'not all are listed' in ready()


def review(state, who='sam'):
    return {'state': state, 'user': {'login': who}}


def test_a_person_who_asked_for_changes_is_heard(ready):
    ready.set_up(reviews=[review('CHANGES_REQUESTED'), review('COMMENTED'), review('APPROVED', 'ann')])
    assert 'asked for changes' in ready()


def test_until_that_person_approves(ready):
    ready.set_up(reviews=[review('CHANGES_REQUESTED'), review('APPROVED')])
    assert ready() is None


@pytest.mark.parametrize('conclusion', ['skipped', 'neutral', 'failure'])
def test_a_needed_check_must_have_run_and_passed(ready, conclusion):
    ready.set_up(needed=[check('all'), check('scan', conclusion)])
    assert 'did not pass: scan' in ready()


def test_a_needed_check_that_is_missing_keeps_it_open(ready):
    ready.set_up(needed=[check('all')], statuses=[{'context': 'scan', 'state': 'success'}])
    assert 'Still waiting for scan' in ready()


@pytest.mark.parametrize('state, reason', [('success', None), ('pending', 'Still waiting for status:scan'), ('failure', 'did not pass: status:scan'), (None, 'Still waiting for status:scan')])
def test_a_commit_status_counts_where_the_settings_ask_for_one(ready, monkeypatch, state, reason):
    monkeypatch.setattr(sys.modules[__name__], 'ALL', [line.replace('scan', 'status:scan') for line in ALL])
    ready.set_up(needed=[check('all')], statuses=[{'context': 'scan', 'state': state}] if state else [])
    said = ready()
    assert said is None if reason is None else reason in said


def test_a_check_cannot_stand_in_for_that_status(ready, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], 'ALL', [line.replace('scan', 'status:scan') for line in ALL])
    ready.set_up(needed=[check('all'), check('scan')])
    assert 'Still waiting for status:scan' in ready()


def test_a_failure_in_another_workflow_is_not_hidden_by_a_check_of_the_same_name(ready):
    ready.set_up(checks=[OWN, check('test', 'failure', id=8, suite=1), check('test', id=9, suite=2)])
    assert 'did not pass: test' in ready()


def test_unless_it_was_only_cancelled_for_a_newer_run(ready):
    ready.set_up(checks=[OWN, check('test', 'cancelled', id=8, suite=1), check('test', id=9, suite=2)])
    assert ready() is None


BACK = 'Revert "Greet (#12)" (#13)\n\nThis reverts commit abcdef1.'


@pytest.mark.parametrize('pull, commits, reason', [
    ({}, [BACK, 'Revert "Greet again (#14)" (#15)'], '2 changes to do with example/project#30 were reverted'),
    ({}, [BACK, 'Tidy up'], None),
    ({}, [BACK, 'Revert "Revert "Greet (#12)" (#13)" (#16)', 'Reapply "Greet (#12)"'], None),
    ({}, [BACK, 'Revert "Other (#17)" (#18)'], None),
    ({'body': 'Closes #31'}, [BACK, BACK], None),
    ({'body': None}, [BACK, 'Revert "Other (#17)" (#18)'], 'names no issue'),
])
def test_it_pauses_after_two_reverts_for_the_same_issue(ready, pull, commits, reason):
    ready.set_up(pull={**PULL, **pull}, commits=commits)
    ready.box.answer(AT + 'commits/abcdef1/pulls', [{'title': 'Greet', 'body': 'Closes #30'}])
    ready.box.answer(AT + 'issues/12', {'title': 'Greet', 'body': 'Closes #30'})
    ready.box.answer(AT + 'issues/14', {'title': 'Greet again', 'body': 'For https://github.com/example/project/issues/30'})
    ready.box.answer(AT + 'issues/17', {'title': 'Other', 'body': 'Closes #99, unlike other/project#30'})
    said = ready()
    assert said is None if reason is None else reason in said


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
    ready.set_up(checks=[OWN, check('merge', 'cancelled', run='70')], runs=[OWN_RUN, flow(12), flow(70, 'cancelled', workflow=2)])
    assert ready() is None


def test_but_a_job_of_the_same_name_in_another_workflow_does(ready):
    ready.set_up(checks=[OWN, check('merge', 'failure')])
    assert 'did not pass: merge' in ready()


def test_a_cancelled_check_is_not_replaced_by_one_of_another_workflow(ready):
    ready.set_up(checks=[OWN, check('test', 'cancelled', id=8, suite=1), check('test', id=9, run='13', suite=2)],
                 runs=[OWN_RUN, flow(12), flow(13, workflow=3)])
    assert 'did not pass: test' in ready()


@pytest.mark.parametrize('conclusion, reason', [(None, 'waiting for CI'), ('startup_failure', 'did not pass: CI')])
def test_a_workflow_with_jobs_that_have_not_started_is_not_done(ready, conclusion, reason):
    ready.set_up(runs=[OWN_RUN, flow(11), flow(12, conclusion)])
    assert reason in ready()


def test_a_newer_run_takes_the_place_of_a_cancelled_one_only(ready):
    ready.set_up(runs=[OWN_RUN, flow(12), flow(11, 'startup_failure')])
    assert 'did not pass: CI' in ready()
    ready.set_up(runs=[OWN_RUN, flow(12), flow(11, None)])
    assert 'waiting for CI' in ready()
    ready.set_up(runs=[OWN_RUN, flow(12), flow(11, 'cancelled', event='push')])
    assert ready() is None


def test_a_run_for_a_fork_with_the_same_commit_does_not_count(ready):
    theirs = flow(13, 'action_required', repo='stranger/project')
    ready.set_up(needed=[check('all'), check('scan', run='13', suite=2)], runs=[OWN_RUN, flow(12), theirs])
    assert 'waiting for scan' in ready()
    ready.set_up(checks=[OWN, check('test', 'failure', run='13', suite=2)], runs=[OWN_RUN, flow(12), theirs])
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


def test_a_check_with_a_result_has_ended_even_if_github_calls_it_running(ready):
    ready.set_up(checks=[OWN, {**check('test', 'failure'), 'status': 'in_progress'}])
    assert 'did not pass: test' in ready()
    ready.set_up(checks=[OWN, {**check('test'), 'status': 'in_progress'}])
    assert ready() is None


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
        settings = {**dict(GITHUB_EVENT_PATH=tmp_path / 'event.json', GITHUB_REPOSITORY=REPO, GITHUB_RUN_ID=RUN, MERGE_METHOD='squash',
                           MERGE_CHECKS='\n'.join(ALL), MERGE_MAX_LINES='300', MERGE_BY_HAND='', MERGE_HOLD_LABEL='hold', MERGE_PATIENCE='0',
                           MERGE_REVERTS='2', MERGE_REVERT_DAYS='90', MERGE_ONLY_WAIT='false', GITHUB_STEP_SUMMARY=tmp_path / 'summary'), **settings}
        for name, value in settings.items():
            monkeypatch.setenv(name, str(value))
        run.status = mg.main()
        run.log = capsys.readouterr().out
        assert (tmp_path / 'summary').read_text().strip() == run.log.splitlines()[-1]
        return (tmp_path / 'summary').read_text()
    return run


def test_it_says_that_it_merged(main):
    assert main() == 'Merged.\n'


def test_each_line_names_a_label_that_holds_it(ready, main):
    ready.set_up(pull={**PULL, 'labels': [{'name': 'needs: owner'}]})
    assert 'label "needs: owner"' in main(MERGE_HOLD_LABEL='hold\n  needs: owner\n')


@pytest.mark.parametrize('state, said, status', [
    ({}, 'Every check has passed.', 0),
    ({'files': ['AGENTS.md'], 'pull': {**PULL, 'additions': 999}}, 'Every check has passed.', 0),  # a person merges it, and reads the review
    ({'checks': [OWN, check('test', 'failure')]}, 'Not reviewed. These checks did not pass: test.', 1),
    ({'needed': [check('all')]}, 'Not reviewed. Still waiting for scan', 1),
    ({'pull': {**PULL, 'mergeable': False}}, 'Not reviewed. It conflicts with main.', 1),
    ({'reviews': [review('CHANGES_REQUESTED')]}, 'Not reviewed. A reviewer asked for changes.', 1),
])
def test_it_can_wait_for_the_checks_alone_so_that_no_review_is_wasted(ready, main, state, said, status):
    ready.set_up(**state)
    assert said in main(MERGE_ONLY_WAIT='true', MERGE_CHECKS='\n'.join(ALL[3:]))  # not every kind has to be named for a review
    assert main.status == status and not ready.merges()


def test_the_method_can_be_set(ready, main):
    assert main(MERGE_METHOD='rebase') == 'Merged.\n' and 'merge_method=rebase' in ready.merges()[0]


@pytest.mark.parametrize('allowed, said', [(['rebase_merge'], 'Merged.'), (['rebase_merge', 'merge_commit'], 'Set `method` to say how to merge: the repository allows merge, rebase.')])
def test_without_a_method_it_takes_the_only_one_that_the_repository_allows(ready, main, allowed, said):
    ready.box.answer('repos/' + REPO, {'allow_' + name: name in allowed for name in ('squash_merge', 'merge_commit', 'rebase_merge')})
    assert said in main(MERGE_METHOD='')
    assert ['merge_method=rebase' in m for m in ready.merges()] == [True] * (said == 'Merged.')


def test_the_size_and_the_reverts_can_be_left_out(ready, main):
    ready.set_up(pull={**PULL, 'additions': 99999, 'body': ''}, commits=[BACK, BACK])
    assert main(MERGE_MAX_LINES='0', MERGE_REVERTS='0') == 'Merged.\n'


@pytest.mark.parametrize('setting, said', [({}, 'more than 300 are for a person'), ({'MERGE_MAX_LINES': '0'}, '2 changes (it names no issue')])
def test_the_size_and_the_reverts_count_as_they_are_set(ready, main, setting, said):
    ready.set_up(pull={**PULL, 'additions': 99999, 'body': ''}, commits=[BACK, BACK])
    assert said in main(**setting)


@pytest.mark.parametrize('setting, merges', [('', False), ('default', False), ('policy/*', True), ('none', True), ('default\npolicy/*', False), ('NONE', True), ('Default\npolicy/*', False)])
def test_the_files_for_a_person_are_the_usual_ones_unless_others_are_named(ready, main, setting, merges):
    ready.set_up(files=['.github/workflows/ci.yml'])
    assert ('Merged.' in main(MERGE_BY_HAND=setting)) == merges


@pytest.mark.parametrize('setting, said', [('policy/*', True), ('none\npolicy/*', False), ('default\npolicy/*', False), ('', False)])
def test_it_says_so_when_other_files_take_the_place_of_the_usual_ones(ready, main, setting, said):
    main(MERGE_BY_HAND=setting)
    assert ('::notice title=by-hand::' in main.log) == said


@pytest.mark.parametrize('setting, files, said', [
    ('policy/*', ['a.py', 'web/uv.lock', 'AGENTS.md'], 'changes `AGENTS.md`, `web/uv.lock`. The'), ('policy/*', ['a.py'], None), ('none', ['AGENTS.md'], None),
    ('policy/*', [{'filename': 'old/ci.yml', 'previous_filename': '.github/workflows/ci.yml'}], 'changes `.github/workflows/ci.yml`. The'),
    ('policy/*', ['.claude/`%d\n@x' % n for n in range(5)], "`.claude/'0 @x`, `.claude/'1 @x`, `.claude/'2 @x` and 2 more. The")])
def test_a_change_to_a_usual_file_that_no_longer_waits_says_so(ready, main, setting, files, said):
    ready.set_up(files=files)
    ready.box.answer(AT + 'issues/5/comments', {'id': 1})
    assert main(MERGE_BY_HAND=setting) == 'Merged.\n'
    calls = ready.box.log('calls.jsonl')
    comments = [n for n, call in enumerate(calls) if AT + 'issues/5/comments' in call]
    assert len(comments) == bool(said) and all(said in ' '.join(calls[n]) for n in comments)
    assert all(AT + 'pulls/5/merge' in ' '.join(calls[:n][-2]) for n in comments)  # not before it is true


def test_a_note_that_cannot_be_posted_undoes_no_merge(ready, main):
    ready.set_up(files=['AGENTS.md'])
    assert main(MERGE_BY_HAND='policy/*') == 'Merged.\n' and main.status == 0 and 'could not be posted' in main.log


def test_it_names_every_reason_for_a_person_that_it_finds_in_the_change(ready):
    ready.set_up(pull={**PULL, 'additions': 999}, files=['uv.lock', 'a.py', {'filename': 'b.py', 'previous_filename': 'policy/b'}])
    assert ready() == 'It changes 1099 lines, and more than 300 are for a person. It changes policy/b, uv.lock, so a person merges it.'


def test_a_file_name_gives_github_no_command(ready, main):
    ready.set_up(files=['policy/a\n::error::b%0A'])
    main(MERGE_BY_HAND='policy/*')
    assert '\n::error' not in main.log and 'policy/a ::error::b%250A, so' in main.log


def test_a_method_that_github_does_not_know_is_reported_at_once(ready, main):
    assert '"Squash", and it has to be one of squash, merge, rebase' in main(MERGE_METHOD='Squash')


def test_when_github_refuses_the_log_says_why_and_the_job_does_not_fail(ready, main):
    ready.box.answer(AT + 'pulls/5/merge', 'down')
    said = main()
    assert 'Not merged. GitHub did not answer' in said and said.endswith('can merge it with: land.py finish 5\n') and main.status == 0


def test_each_line_is_one_pattern(ready, main):
    ready.set_up(files=['docs/my plan.md'])
    assert 'docs/my plan.md, so a person' in main(MERGE_BY_HAND='secret/*\n\n  docs/my plan.md\n')


@pytest.mark.parametrize('checks, lacking', [
    ('', 'build, types, tests, lint, secrets, security'),
    ('\n'.join(ALL[:-1]), 'security'),
    ('\n'.join(ALL[:-1] + ['security:']), 'security'),
])
def test_nothing_merges_until_every_kind_of_check_is_named(ready, main, checks, lacking):
    assert 'No check is named for %s,' % lacking in main(MERGE_CHECKS=checks)
    assert not ready.merges()
