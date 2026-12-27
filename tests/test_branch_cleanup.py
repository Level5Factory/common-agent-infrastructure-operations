import datetime

import pytest
from conftest import load

claims = load('coordination/agent_claims.py')
bc = load('actions/branch-cleanup/branch_cleanup.py')


def pull(number, branch, sha, state='closed', merged=None, base='main', repo='example/project'):
    return {'number': number, 'state': state, 'merged_at': merged, 'closed_at': merged or '2026-01-01T00:00:00Z',
            'head': {'ref': branch, 'sha': sha, 'repo': repo and {'full_name': repo}}, 'base': {'ref': base}}


@pytest.fixture
def repo(box):
    box.commit('first', days_ago=90, readme='hello')
    box.push('main')
    box.pulls, box.protected = [], []

    def branch(name, days_ago=0, empty=False, files=True):
        """empty: no commit of its own; files=False: a commit that changes no file."""
        box.sh('git', 'checkout', '-q', '-b', name, 'main')
        sha = box.sh('git', 'rev-parse', 'HEAD') if empty else \
            box.commit(name, days_ago, **({name.replace('/', '-'): 'x'} if files else {}))
        box.push(name)
        box.sh('git', 'checkout', '-q', 'main')
        return sha

    def run(*args, expect=0):
        box.answer('repos/{owner}/{repo}/pulls?state=all&per_page=100&page=1', box.pulls)
        box.answer('repos/{owner}/{repo}/branches?protected=true&per_page=100&page=1', [{'name': b} for b in box.protected])
        assert bc.main(list(args)) == expect
        return box.remote_branches()

    box.branch, box.run = branch, run
    return box


def test_merged_goes_and_open_stays(repo):
    repo.pulls = [pull(1, 'done', repo.branch('done'), merged='2026-01-02T00:00:00Z'),
                  pull(2, 'going', repo.branch('going'), state='open')]
    assert repo.run() == {'main', 'going'}


def test_the_base_of_an_open_pull_request_stays(repo):
    repo.pulls = [pull(1, 'below', repo.branch('below'), merged='2026-01-02T00:00:00Z'),
                  pull(2, 'above', repo.branch('above'), state='open', base='below')]
    assert repo.run() == {'main', 'below', 'above'}


def test_a_branch_used_again_after_its_merge_is_kept(repo):
    repo.branch('more', days_ago=60)
    repo.pulls = [pull(1, 'more', '0' * 40, merged='2026-01-02T00:00:00Z')]
    assert repo.run() == {'main', 'more'}
    repo.write('.github/branch-cleanup.toml', 'delete_unmerged = true')
    assert repo.run() == {'main'}


def test_a_fork_with_the_same_branch_name_decides_nothing(repo):
    sha = repo.branch('patch', days_ago=60)
    repo.pulls = [pull(1, 'patch', sha, merged='2026-01-02T00:00:00Z', repo='someone/project'),
                  pull(2, 'patch', sha, merged='2026-01-02T00:00:00Z', repo=None)]
    assert repo.run() == {'main', 'patch'}


def test_closed_without_merging_waits(repo):
    repo.pulls = [pull(1, 'fresh', repo.branch('fresh', 5)), pull(2, 'old', repo.branch('old', 40))]
    assert repo.run() == {'main', 'fresh'}


CLAIMS = 'issue_branches = ["held/issue-{number}"]\nexpire_only = ["used/*"]\n'


def test_claims_follow_their_issue(repo, capsys):
    for n, state in ((1, 'closed'), (2, 'open')):
        repo.branch('held/issue-%d' % n, days_ago=60)
        repo.answer('repos/{owner}/{repo}/issues/%d' % n, {'state': state})
    repo.branch('held/issue-3', days_ago=60)                   # GitHub does not say: kept
    assert repo.run() == {'main', 'held/issue-1', 'held/issue-2', 'held/issue-3'}      # no name is special by itself
    repo.write('.github/branch-cleanup.toml', CLAIMS)
    assert repo.run() == {'main', 'held/issue-2', 'held/issue-3'}
    assert 'issue #3 is unknown: GitHub did not answer, or refused: gh: Not Found (HTTP 404)' in capsys.readouterr().out


def test_reservations_only_expire(repo):
    repo.branch('used/migration/1', empty=True)
    repo.branch('used/migration/2', days_ago=40, files=False)
    repo.branch('used/migration/3', days_ago=2, files=False)
    repo.write('.github/branch-cleanup.toml', CLAIMS + 'delete_empty = true\nstale_days = 100')
    assert repo.run() == {'main', 'used/migration/1', 'used/migration/2', 'used/migration/3'}
    repo.write('.github/branch-cleanup.toml', CLAIMS)
    assert repo.run() == {'main', 'used/migration/3'}


def test_a_reservation_by_agent_claims_expires(repo, monkeypatch):
    now = claims.now()
    for number, days in ('1', 40), ('2', 2):
        monkeypatch.setattr(claims, 'now', lambda: now - datetime.timedelta(days=days))
        assert claims.main(['--as', 'ann', 'reserve', 'migration', number]) == 0
    repo.sh('git', 'checkout', '-q', '--orphan', 'used/migration/3')
    repo.commit('work', days_ago=40, work='x')
    repo.push('used/migration/3')
    repo.sh('git', 'checkout', '-q', 'main')
    repo.write('.github/branch-cleanup.toml', CLAIMS)
    assert repo.run() == {'main', 'used/migration/2', 'used/migration/3'}


def test_a_reservation_that_holds_work_does_not_expire(repo, capsys):
    repo.branch('used/migration/1', days_ago=40)
    repo.write('.github/branch-cleanup.toml', CLAIMS)
    assert repo.run() == {'main', 'used/migration/1'}
    assert '1 kept with work that main lacks' in capsys.readouterr().out
    repo.write('.github/branch-cleanup.toml', CLAIMS + 'delete_unmerged = true')
    assert repo.run() == {'main'}


def test_a_protected_branch_stays(repo):
    repo.pulls = [pull(1, 'v1', repo.branch('v1'), merged='2026-01-02T00:00:00Z')]
    repo.protected = ['v1']
    assert repo.run() == {'main', 'v1'}


def test_commits_after_a_closed_pull_request_are_kept(repo, capsys):
    # GitHub keeps the commits of a pull request, and nothing keeps those that came later
    repo.branch('more', days_ago=60)
    repo.pulls = [pull(1, 'more', '0' * 40)]
    assert repo.run() == {'main', 'more'}
    assert 'used again after pull request #1 closed' in capsys.readouterr().out
    repo.write('.github/branch-cleanup.toml', 'delete_unmerged = true')
    assert repo.run() == {'main'}


def test_everything_is_listed_with_its_commit_before_anything_is_deleted(repo, monkeypatch, capsys):
    shas = {b: repo.branch(b) for b in ('a', 'z')}
    repo.pulls = [pull(i, b, shas[b], merged='2026-01-02T00:00:00Z') for i, b in enumerate(shas, 1)]
    listed, delete = [], bc.Repo.delete
    monkeypatch.setattr(bc.Repo, 'delete', lambda self, *a: listed.append(capsys.readouterr().out) or delete(self, *a))
    assert repo.run() == {'main'}
    for b, sha in shas.items():
        assert any(line.split()[:3] == [b, sha, 'delete'] for line in listed[0].splitlines()), b
    repo.sh('git', 'push', '-q', 'origin', shas['a'] + ':refs/heads/a')         # and it can be made again from the list
    assert repo.remote_branches() == {'main', 'a'}


def test_what_a_person_must_decide_is_named_at_the_end(repo, capsys):
    repo.branch('idea', days_ago=3)
    repo.branch('note', files=False)                              # changes no file
    repo.branch('taken')
    repo.sh('git', 'commit', '-q', '--allow-empty', '-m', 'aside')
    repo.sh('git', 'cherry-pick', 'taken')                        # main has the same change as a commit of its own
    repo.sh('git', 'checkout', '-q', '-b', 'behind', 'main~2')
    repo.sh('git', 'reset', '-q', '--hard', repo.sh('git', 'commit-tree', 'main^{tree}', '-p', 'HEAD', '-m', 'files of main'))
    repo.push('behind')
    repo.sh('git', 'checkout', '-q', '-b', 'joined', 'note')
    repo.sh('git', 'merge', '-q', '--no-ff', '-m', 'both', 'main')
    repo.push('joined', 'main')
    repo.sh('git', 'checkout', '-q', 'main')
    assert repo.run() == {'main', 'idea', 'note', 'taken', 'behind', 'joined'}
    end = capsys.readouterr().out.split('kept with work that main lacks, for a person to decide:\n')[1]
    assert [line.split()[:2] for line in end.split('\n\n')[0].splitlines()] == [['idea', '1'], ['joined', '1']]
    repo.write('.github/branch-cleanup.toml', 'delete_unmerged = true')
    repo.run('--dry-run')
    assert 'for a person to decide' not in capsys.readouterr().out


def test_work_without_a_pull_request_is_safe_by_default(repo):
    repo.branch('idea', days_ago=400)
    repo.branch('empty', empty=True)
    assert repo.run() == {'main', 'idea', 'empty'}
    repo.write('.github/branch-cleanup.toml', 'delete_empty = true\ndelete_unmerged = true\nkeep = ["id*"]')
    assert repo.run() == {'main', 'idea'}
    repo.write('.github/branch-cleanup.toml', 'delete_unmerged = true')
    assert repo.run() == {'main'}


def test_a_branch_that_moves_a_submodule_changes_something(repo):
    repo.move('lib', 'a')
    repo.push('main')
    repo.branch('nothing', empty=True)
    repo.sh('git', 'checkout', '-q', '-b', 'newer')
    repo.move('lib', 'b')
    repo.push('newer')
    repo.sh('git', 'checkout', '-q', 'main')
    repo.write('.github/branch-cleanup.toml', 'delete_empty = true')
    assert repo.run() == {'main', 'newer'}


def test_work_in_a_submodule_does_not_expire(repo):
    first = repo.move('lib', 'a')
    repo.push('main')
    for name, files in ('used/lib/1', {}), ('used/lib/2', {'more': 'x'}):
        repo.sh('git', 'checkout', '-q', '-b', name, first)
        for path, text in files.items():
            repo.write(path, text)
            repo.sh('git', 'add', path)
        repo.move('lib', 'b', days_ago=40)
        repo.push(name)
    repo.sh('git', 'checkout', '-q', 'main')
    repo.write('more', 'x')
    repo.sh('git', 'add', 'more')
    repo.move('lib', 'a')  # main gets the file, and then the submodule at yet another commit
    repo.move('lib', 'c')
    repo.push('main')
    repo.write('.github/branch-cleanup.toml', CLAIMS)
    assert repo.run() == {'main', 'used/lib/1', 'used/lib/2'}


def test_an_organizations_settings_apply_until_the_repository_changes_them(repo, capsys):
    repo.branch('used/migration/1', days_ago=40, files=False)
    repo.branch('empty', empty=True)
    shared = CLAIMS + 'delete_empty = true'
    repo.write('.github/branch-cleanup.toml', 'expire_only = []\ndelete_empty = false')
    assert repo.run('--settings', shared) == {'main', 'used/migration/1', 'empty'}
    repo.write('.github/branch-cleanup.toml', 'delete_empty = false')
    assert repo.run('--settings', shared) == {'main', 'empty'}
    assert repo.run('--settings', 'stale = 3', expect=1) == {'main', 'empty'}
    assert 'the settings given to the action' in capsys.readouterr().err


def test_dry_run_deletes_nothing(repo, capsys):
    repo.pulls = [pull(1, 'done', repo.branch('done'), merged='2026-01-02T00:00:00Z')]
    assert repo.run('--dry-run') == {'main', 'done'}
    assert 'delete   pull request #1 is merged' in capsys.readouterr().out


def test_a_push_made_meanwhile_is_not_lost(repo, tmp_path):
    repo.pulls = [pull(1, 'done', repo.branch('done'), merged='2026-01-02T00:00:00Z')]
    other = tmp_path / 'other'
    repo.sh('git', 'clone', '-q', '-b', 'done', str(repo.remote), str(other), cwd=tmp_path)
    repo.sh('git', 'commit', '-q', '--allow-empty', '-m', 'one more', cwd=other)
    repo.sh('git', 'push', '-q', 'origin', 'done', cwd=other)
    assert repo.run(expect=1) == {'main', 'done'}


def test_a_shallow_clone_is_refused(repo, tmp_path, monkeypatch, capsys):
    repo.commit('second')
    repo.push('main')
    repo.sh('git', 'clone', '-q', '--depth', '1', 'file://%s' % repo.remote, str(tmp_path / 'shallow'), cwd=tmp_path)
    monkeypatch.chdir(tmp_path / 'shallow')
    repo.run(expect=1)
    assert 'fetch-depth: 0' in capsys.readouterr().err


@pytest.mark.parametrize('text', ['stale = 3', 'stale_days = "3"', 'stale_days = true', 'stale_days = 0', 'keep = "main"',
                                  'keep = [1]', 'issue_branches = ["held/*"]'])
def test_a_wrong_setting_stops_everything(repo, text):
    repo.pulls = [pull(1, 'done', repo.branch('done'), merged='2026-01-02T00:00:00Z')]
    repo.write('.github/branch-cleanup.toml', text)
    assert repo.run(expect=1) == {'main', 'done'}
