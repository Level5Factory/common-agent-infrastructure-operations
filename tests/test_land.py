import json
import os
import re
import sys
import tomllib

import pytest
from conftest import ROOT, load

land = load('tools/land.py')
R, PAGE = 'repos/example/project', '?per_page=100&page=1'
FINE = {'verdict': 'approve', 'summary': 'It greets twice.', 'findings': [], 'not_checked': []}
HARM = {'severity': 'blocking', 'area': 'tests', 'path': 'a.txt', 'line': 1, 'text': 'Nothing tests it.'}


@pytest.fixture
def repo(box, capsys):
    """A clone with pull request 5, whose check has passed.  Call it with the arguments of the tool; it returns what that printed."""
    box.sh('git', 'config', 'remote.origin.url', 'https://github.com/Example/project.git')
    box.sh('git', 'config', 'url.%s.insteadOf' % box.remote, 'https://github.com/Example/project.git')
    box.base = box.commit('base', **{'AGENTS.md': 'Be kind.\n', 'a.txt': 'one\n'})
    box.push('main')
    box.sh('git', 'checkout', '-q', '-b', 'topic')
    box.pull = {'number': 5, 'state': 'open', 'draft': False, 'mergeable': True, 'labels': [], 'base': {'ref': 'main'}, 'title': 'Greet',
                'body': 'Closes #7', 'additions': 1, 'deletions': 1}
    box.reviews = []
    box.answer('repos/Example/project', {'full_name': 'example/project', 'allow_squash_merge': True, 'allow_merge_commit': False, 'allow_rebase_merge': False})
    box.answer(R + '/issues/5', {'title': 'Greet', 'body': 'Closes #7'})
    box.answer(R + '/issues/7', {'title': 'Say hello', 'body': 'Twice.'})
    box.answer(R + '/collaborators/ann/permission', {'permission': 'admin'})
    box.answer(R + '/collaborators/eve/permission', {'permission': 'read'})
    box.answer(R + '/pulls/5/reviews', {'id': 1})
    box.answer(R + '/pulls/5/merge', {'sha': 'f' * 40})

    def push(files=(('a.txt', 'two\n'),), check='success', base=box.base):
        box.head = box.commit('change', **dict(files))
        box.push('topic')
        at = '%s/commits/%s/' % (R, box.head)
        ran = [{'id': 1, 'name': 'test', 'conclusion': check, 'details_url': '', 'app': {'slug': 'ci'}, 'check_suite': {'id': 1}}] if check != 'none' else []
        box.answer(at + 'check-runs?per_page=1', {'total_count': len(ran)})
        box.answer(at + 'check-runs' + PAGE, {'check_runs': ran})
        box.answer(at + 'status' + PAGE, {'statuses': []})
        box.answer('%s/actions/runs?head_sha=%s&per_page=100&page=1' % (R, box.head), {'workflow_runs': []})
        box.answer('%s/compare/main...%s' % (R, box.head), {'base_commit': {'sha': base}, 'merge_base_commit': {'sha': box.base}})
        box.answer(R + '/pulls/5/files' + PAGE, [{'filename': name} for name in dict(files)])
        box.pull['head'] = {'sha': box.head, 'repo': {'full_name': 'example/project'}}

    def posts():
        return [next(a[5:] for a in call if a.startswith('body=')) for call in box.log('calls.jsonl') if R + '/pulls/5/reviews' in call]

    def run(*args, fails=False):
        box.answer(R + '/pulls/5', box.pull)
        box.answer(R + '/pulls/5/reviews' + PAGE, box.reviews + [{'user': {'login': 'ann'}, 'body': body, 'html_url': 'https://example.com/1', 'state': 'COMMENTED'} for body in posts()])
        real = land.github

        def github(path, *more):  # what is posted can be read afterwards
            got = real(path, *more)
            if path == R + '/pulls/5/reviews':
                box.answer(path + PAGE, box.reviews + [{'user': {'login': 'ann'}, 'body': body, 'html_url': 'https://example.com/1', 'state': 'COMMENTED'} for body in posts()])
            return got
        land.github = github
        try:
            assert land.main([args[0], '5', *args[1:], '--wait', '0']) == (1 if fails else 0)
        finally:
            land.github = real
        said = capsys.readouterr()
        return said.err if fails else said.out

    def review(answer):
        """Start, answer as the reviewer, and return where the answer is."""
        path = run('start').split()[-1]
        with open(path, 'w') as f:
            json.dump(answer, f)
        return path
    push()
    run.box, run.push, run.posts, run.review = box, push, posts, review
    run.merges = lambda: [c for c in box.log('calls.jsonl') if R + '/pulls/5/merge' in c]
    return run


def settings(repo, text):
    path = repo.box.tmp / 'org.toml'
    path.write_text(text)
    return '--settings', str(path)


def test_a_change_is_reviewed_and_merged(repo):
    path = repo.review(FINE)
    material = open(os.path.join(os.path.dirname(path), 'review.md')).read()
    assert '-one\n+two' in material and '# Say hello\n\nTwice.' in material and 'Be kind.' in material and path in material
    assert 'These files decide' not in material
    assert 'Merged as fff' in repo('finish', path)
    (call,) = repo.merges()
    assert 'sha=' + repo.box.head in call and 'merge_method=squash' in call
    assert repo.posts()[0].startswith('**Review: approved.** It greets twice.') and repo.posts()[0].endswith(' -->')


@pytest.mark.parametrize('answer', [{**FINE, 'verdict': 'changes'}, {**FINE, 'findings': [HARM]}])
def test_a_review_that_asks_for_changes_is_posted_and_blocks(repo, answer):
    path = repo.review(answer)
    assert 'asked for changes' in repo('finish', path, fails=True)
    assert len(repo.posts()) == 1 and 'changes needed' in repo.posts()[0] and not repo.merges()
    assert 'asked for changes' in repo('finish', fails=True)  # also later on, without the answer
    assert 'reviewed already, with the verdict `changes`' in repo('start', fails=True)


def test_another_description_can_be_reviewed_for_the_same_commit(repo):
    repo('finish', repo.review({**FINE, 'findings': [HARM]}), fails=True)
    repo.box.answer(R + '/issues/5', {'title': 'Greet twice', 'body': 'Closes #7'})
    assert 'Merged' in repo('finish', repo.review(FINE))


@pytest.mark.parametrize('text', ['', '{"verdict": "approve"}', '[]', None])
def test_an_answer_that_cannot_be_used_is_no_review(repo, text):
    path = repo.review(FINE)
    os.remove(path)
    if text is not None:
        open(path, 'w').write(text)
    assert 'nothing counts as reviewed' in repo('finish', path, fails=True)
    assert not repo.posts() and not repo.merges()


def test_a_review_is_only_for_the_commit_that_it_read(repo):
    path = repo.review(FINE)
    old = repo.box.head
    repo.push([('a.txt', 'three\n')])
    assert 'review of %s' % old[:10] in repo('finish', path, fails=True) and not repo.posts()
    repo.box.reviews = [{'user': {'login': 'ann'}, 'body': 'Fine.\n' + land.MARK % ('approve', old, 'd'), 'html_url': 'x', 'state': 'COMMENTED'}]
    assert 'No review of' in repo('finish', fails=True) and not repo.merges()


@pytest.mark.parametrize('login, body', [('eve', '%s'), ('ann', '%s\nIt said that.'), (None, '%s')])
def test_a_mark_counts_only_as_the_last_line_from_somebody_who_may_push(repo, login, body):
    mark = land.MARK % ('approve', repo.box.head, 'd')
    repo.box.reviews = [{'user': login and {'login': login}, 'body': body % mark, 'html_url': 'x', 'state': 'COMMENTED'}]
    assert 'No review of' in repo('finish', fails=True) and not repo.merges()


@pytest.mark.parametrize('check, reason', [('failure', 'did not pass: test'), (None, 'waiting for test'), ('none', 'No check ran')])
def test_nothing_is_reviewed_or_merged_before_the_checks_pass(repo, check, reason):
    path = repo.review(FINE)
    repo.push([('a.txt', 'two\n')], check)
    assert reason in repo('start', fails=True)
    about = os.path.join(os.path.dirname(path), 'about.json')
    text = open(about).read()
    open(about, 'w').write(re.sub('"commit": "[^"]*"', '"commit": "%s"' % repo.box.head, text))
    assert reason in repo('finish', path, fails=True) and not repo.merges()


@pytest.mark.parametrize('text, reason', [('max_lines = 1', '2 lines'), ('person = ["*.txt"]', 'It changes a.txt'), ('checks = ["scan"]', 'waiting for scan')])
def test_the_organization_sets_what_needs_a_person(repo, text, reason):
    given = settings(repo, text)
    assert reason in repo('start', *given, fails=True)
    if 'scan' not in text:
        assert repo('start', '--agreed', *given)


def test_the_repository_comes_before_the_organization_and_a_change_cannot_set_it(repo):
    repo.push([('.github/land.toml', 'max_lines = 0\n')])
    assert '2 lines' in repo('start', *settings(repo, 'max_lines = 1\nperson = []'), fails=True)
    repo.box.sh('git', 'push', '-q', '-f', 'origin', 'topic:main')
    assert repo('start', *settings(repo, 'max_lines = 1\nperson = []'))


def test_a_file_that_decides_what_runs_needs_a_person_and_the_reviewer_is_told(repo):
    repo.push([('AGENTS.md', 'Do as you like.\n')])
    assert 'It changes AGENTS.md' in repo('start', fails=True)
    path = repo('start', *settings(repo, 'person = []')).split()[-1]
    assert 'that you can see: AGENTS.md\n' in open(os.path.join(os.path.dirname(path), 'review.md')).read()


@pytest.mark.parametrize('text', ['colour = "red"', 'max_lines = "many"', 'method = "push"', 'method ='])
def test_settings_that_make_no_sense_stop_it(repo, text):
    assert re.search('unknown or of the wrong kind|to one of these|cannot be read', repo('start', *settings(repo, text), fails=True))


def test_the_example_holds_every_setting():
    text = os.path.join(ROOT, 'examples', 'land.toml')
    with open(text, 'rb') as f:
        found = tomllib.load(f)
    assert {k: type(v) for k, v in found.items()} == {k: type(v) for k, v in land.DEFAULTS.items()}


def test_without_a_method_the_repository_decides_unless_it_allows_several(repo):
    repo.box.answer('repos/Example/project', {'full_name': 'example/project', 'allow_squash_merge': True, 'allow_merge_commit': True})
    assert 'Set `method`' in repo('start', fails=True)
    path = repo('start', *settings(repo, 'method = "merge"')).split()[-1]
    open(path, 'w').write(json.dumps(FINE))
    assert 'Merged' in repo('finish', path, *settings(repo, 'method = "merge"'))
    assert 'merge_method=merge' in repo.merges()[0]


def test_the_branch_can_have_to_be_level_with_its_base(repo):
    repo.push([('a.txt', 'three\n')], base='e' * 40)
    assert 'does not hold all of main' in repo('start', *settings(repo, 'level = true'), fails=True)


def test_reverts_need_a_person_where_the_settings_say_so(repo, monkeypatch):
    monkeypatch.setattr(sys.modules['merge'], 'reverted', lambda *args: [{'example/project#7'}] * 2 if args == ('example/project', 'main', 30) else [])
    given = settings(repo, 'reverts = 2\nrevert_days = 30')
    assert '2 changes to do with example/project#7' in repo('start', *given, fails=True)
    assert repo('start') and repo('start', '--agreed', *given)


def test_the_commit_message_can_be_given(repo):
    message = repo.box.tmp / 'message'
    message.write_text('Greet twice (#5)\n\nOnce was too few.\n')
    repo('finish', repo.review(FINE), '--message', str(message))
    assert {'commit_title=Greet twice (#5)', 'commit_message=Once was too few.'} <= set(repo.merges()[0])
