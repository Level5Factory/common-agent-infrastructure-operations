import datetime

import pytest
import yaml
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


# ---- only what is merged at its newest commit -------------------------------------------------------------------------
@pytest.fixture
def strict(repo):
    """The stricter settings, a branch that came into main by a squash, and nothing that still runs."""
    def merged(number, name, at=None, into='main', **changes):
        sha = repo.branch(name, **changes)
        merge = repo.commit('%s (#%d)' % (name, number), **{name.replace('/', '-'): 'x'})
        repo.push('main')
        quiet(name, sha)
        return {**pull(number, name, at or sha, merged='2026-01-0%dT00:00:00Z' % number, base=into), 'merge_commit_sha': merge}

    def quiet(name, sha, runs=(), checks=(), statuses=()):
        page = 'per_page=100&page=1'
        repo.answer('repos/{owner}/{repo}/actions/runs?branch=%s&%s' % (name.replace('/', '%2F'), page), {'workflow_runs': list(runs)})
        repo.answer('repos/{owner}/{repo}/commits/%s/check-runs?%s' % (sha, page), {'check_runs': list(checks)})
        repo.answer('repos/{owner}/{repo}/commits/%s/status?%s' % (sha, page), {'statuses': list(statuses)})

    plain = repo.run
    repo.merged, repo.quiet, repo.run = merged, quiet, lambda more='', args=(), **expect: plain(*args, '--settings', 'only_merged = true\n' + more, **expect)
    return repo


def test_the_title_of_a_commit_gives_the_log_no_command(repo, capsys):
    repo.sh('git', 'checkout', '-q', '-b', 'odd', 'main')
    repo.write('work', 'x')
    repo.sh('git', 'add', 'work')
    (repo.tmp / 'message').write_bytes(b'caf\xe9\r::error::no\x1b[31m ##[group]\n')
    repo.sh('git', '-c', 'i18n.commitEncoding=unheard-of', 'commit', '-q', '-F', str(repo.tmp / 'message'))
    repo.push('odd')
    repo.sh('git', 'checkout', '-q', 'main')
    assert repo.run() == {'main', 'odd'}
    assert 'the last one: caf\ufffd : :error: :no?[31m # # [group]\n' in capsys.readouterr().out


def test_only_what_main_has_at_its_newest_commit_goes(strict, capsys):
    strict.pulls = [strict.merged(1, 'feature/done'), strict.merged(2, 'more', at='0' * 40),
                    pull(3, 'closed', strict.branch('closed', days_ago=400))]
    elsewhere = strict.branch('below')
    strict.pulls.append({**pull(4, 'above', strict.branch('above'), merged='2026-01-04T00:00:00Z', base='below'), 'merge_commit_sha': elsewhere})
    strict.branch('idea', days_ago=400)
    assert strict.run() == {'main', 'more', 'closed', 'below', 'above', 'idea'}
    end = capsys.readouterr().out.split('for a person to decide:\n')[1]
    assert end.splitlines()[0].split() == ['above', '1', 'commit,', 'the', 'last', 'one:', 'above']
    assert [line.split()[0] for line in end.split('\n\n')[0].splitlines()] == ['above', 'below', 'closed', 'idea']


def test_a_merge_that_main_has_lost_does_not_count(strict):
    strict.pulls = [strict.merged(1, 'done')]
    strict.sh('git', 'reset', '-q', '--hard', 'main~1')
    strict.sh('git', 'push', '-q', '--force', 'origin', 'main')
    assert strict.run() == {'main', 'done'}


@pytest.mark.parametrize('way', ['squash', 'merge'])
def test_a_branch_with_a_tag_may_be_one_for_releases(strict, capsys, way):
    strict.pulls = [strict.merged(1, 'done'), strict.merged(2, 'v1')]
    if way == 'merge':
        strict.sh('git', 'merge', '-q', '--no-ff', '-X', 'ours', '-m', 'v1 as it is', 'v1')
        strict.push('main')
        strict.pulls[1]['merge_commit_sha'] = strict.sh('git', 'rev-parse', 'main')
    strict.sh('git', 'tag', '-a', '-m', 'one', 'v1.0.0', 'v1')
    strict.sh('git', 'tag', 'v2.0.0', 'main')  # on main, which says nothing about a branch
    strict.push('v1.0.0', 'v2.0.0')
    assert strict.run() == {'main', 'v1'}
    assert 'keep     pull request #2 is merged, but a release may come from here, because the tag v1.0.0 is on it' in capsys.readouterr().out


@pytest.fixture
def rounds(strict):
    """Merges a new commit of the branch v1 into main as `way` says, once for each call."""
    strict.sh('git', 'branch', '-q', 'v1', 'main')

    def merge(way, known=True, back=False):
        n = len(strict.pulls) + 1
        strict.sh('git', 'checkout', '-q', 'v1')
        if back:
            strict.sh('git', 'merge', '-q', '-m', 'v1 with what is new', 'main')
        sha = strict.commit('v1, %s %d' % (way, n), **{'v1-%s-%d' % (way, n): 'x'})
        if way == 'the other way round':
            strict.sh('git', 'merge', '-q', '--no-ff', '-m', 'main into v1', 'main')
        strict.sh('git', 'checkout', '-q', 'main')
        if way == 'rebase':
            strict.sh('git', 'cherry-pick', 'v1')
        else:
            strict.sh('git', 'merge', '-q', '-m', 'v1 (#%d)' % n, {'merge': '--no-ff', 'squash': '--squash'}.get(way, '--ff-only'), 'v1')
        if way == 'squash':
            strict.sh('git', 'commit', '-q', '-m', 'v1 (#%d)' % n)
        strict.push('main', '+v1')
        strict.quiet('v1', sha)
        if known:
            strict.pulls.append({**pull(n, 'v1', sha, merged='2026-01-0%dT00:00:00Z' % n), 'merge_commit_sha': strict.sh('git', 'rev-parse', 'main')})
        return sha

    def tag(at):
        strict.sh('git', 'tag', 'v1.0.0', at)
        strict.push('v1.0.0')
    strict.merge, strict.tag = merge, tag
    return strict


@pytest.mark.parametrize('first, second', [('merge', 'merge'), ('squash', 'merge'), ('fast-forward', 'fast-forward'), ('fast-forward', 'merge')])
def test_a_tag_from_an_earlier_merge_of_the_branch_counts(rounds, first, second):
    rounds.tag(rounds.merge(first))
    rounds.merge(second)
    assert rounds.run() == {'main', 'v1'}


def test_a_tag_counts_too_if_the_branch_was_merged_without_a_pull_request(rounds):
    rounds.tag(rounds.merge('merge', known=False))
    rounds.merge('merge')
    assert rounds.run() == {'main', 'v1'}


def test_a_tag_on_a_commit_that_was_pushed_to_main_directly_counts_as_one_of_main(rounds):
    rounds.tag(rounds.merge('fast-forward', known=False))
    rounds.merge('merge')
    assert rounds.run() == {'main'}  # like every branch that begins at a release of main.  The guide says so


def test_a_tag_on_a_commit_that_the_branch_gave_up_is_not_seen(rounds):
    rounds.tag(rounds.merge('squash'))
    rounds.sh('git', 'reset', '-q', '--hard', 'main~1')
    rounds.sh('git', 'branch', '-q', '-f', 'v1', 'main')
    rounds.push('+main')
    del rounds.pulls[0]
    rounds.merge('merge')
    assert rounds.run() == {'main'}  # nothing says any more where that commit came from.  The guide says so


def test_a_tag_may_have_any_name_that_git_allows(rounds):
    rounds.tag(rounds.merge('merge'))
    rounds.sh('git', 'tag', 'one\u2028two', 'main')
    rounds.push('one\u2028two')
    assert rounds.run() == {'main', 'v1'}


@pytest.mark.parametrize('last', ['v1', 'v1~1'])
def test_a_tag_counts_if_the_branch_took_in_main_and_became_it(rounds, last):
    rounds.commit('meanwhile', other='x')
    rounds.tag(rounds.merge('the other way round'))
    rounds.sh('git', 'branch', '-q', '-f', 'v1', last)
    rounds.push('+v1')
    rounds.pulls[0]['head']['sha'] = rounds.sh('git', 'rev-parse', 'v1')
    rounds.quiet('v1', rounds.pulls[0]['head']['sha'])
    assert rounds.run() == {'main', 'v1'}


@pytest.mark.parametrize('way', ['merge', 'squash', 'fast-forward'])
def test_a_branch_merged_twice_goes_if_no_tag_came_from_it(rounds, way):
    rounds.merge(way)
    rounds.merge(way, back=way == 'merge')
    assert rounds.run() == {'main'}


@pytest.mark.parametrize('tagged, left', [(False, {'main'}), (True, {'main', 'v1'})])
def test_every_tag_counts_if_an_earlier_merge_is_not_there_any_more(rounds, tagged, left):
    first = rounds.merge('merge')
    rounds.merge('merge')
    rounds.pulls[0]['merge_commit_sha'] = '0' * 40
    if tagged:
        rounds.tag(first + '~1')
    assert rounds.run() == left


def test_a_release_of_main_that_the_branch_took_in_does_not_count(rounds):
    rounds.merge('merge')
    rounds.tag(rounds.commit('release', other='x'))
    rounds.merge('merge', back=True)
    assert rounds.run() == {'main'}


@pytest.mark.parametrize('way', ['squash', 'rebase'])
def test_a_tag_counts_if_the_branch_began_anew_after_the_merge(rounds, capsys, way):
    rounds.commit('meanwhile', other='x')
    first = rounds.merge(way)
    rounds.tag(first)
    rounds.sh('git', 'branch', '-q', '-f', 'v1', 'main')
    rounds.merge('squash')
    assert rounds.run() == {'main', 'v1'}
    assert 'because the tag v1.0.0 is on it' in capsys.readouterr().out
    rounds.sh('git', 'push', '-q', 'origin', ':v1.0.0')
    rounds.sh('git', 'tag', 'other', 'main')
    rounds.push('other')
    assert rounds.run() == {'main'}


@pytest.mark.parametrize('there, tagged, left', [(True, True, {'main'}), (False, True, {'main', 'v1'}), (False, False, {'main'})])
def test_commits_that_are_only_with_the_host_are_fetched(rounds, monkeypatch, capsys, there, tagged, left):
    first = rounds.merge('squash')
    rounds.sh('git', 'branch', '-q', '-f', 'v1', 'main')
    rounds.merge('merge')
    if tagged:
        rounds.tag('main')
    rounds.sh('git', 'clone', '-q', 'file://%s' % rounds.remote, str(rounds.tmp / 'fresh'), cwd=rounds.tmp)
    monkeypatch.chdir(rounds.tmp / 'fresh')
    if not there:
        rounds.pulls[0]['head']['sha'] = 'f' * 40
    assert bc.subprocess.run(['git', 'cat-file', '-e', first], capture_output=True).returncode  # the clone does not have it
    assert rounds.run() == left
    assert ('cannot be fetched' in capsys.readouterr().out) == ('v1' in left)


@pytest.mark.parametrize('tagged, left', [('v1', {'main', 'v1'}), ('main', {'main'})])
def test_a_tag_from_a_pull_request_that_was_closed_counts_too(rounds, tagged, left):
    rounds.merge('squash')
    rounds.sh('git', 'reset', '-q', '--hard', 'main~1')
    rounds.push('+main')
    rounds.pulls[0].update(merged_at=None, merge_commit_sha='f' * 40)  # GitHub's trial, which no branch has
    rounds.tag(tagged)
    rounds.sh('git', 'branch', '-q', '-f', 'v1', 'main')
    rounds.merge('merge')
    assert rounds.run() == left


def test_a_tag_of_another_branch_that_came_in_between_does_not_count(rounds):
    rounds.merge('squash')
    rounds.tag(rounds.branch('v0'))
    rounds.sh('git', 'merge', '-q', '--no-ff', '-m', 'v0', 'v0')
    rounds.sh('git', 'branch', '-q', '-f', 'v1', 'main')
    rounds.merge('merge')
    assert rounds.run() == {'main', 'v0'}


HERE = 'https://github.com/example/project/actions/runs/7'
RUN = {'id': 7, 'status': 'in_progress', 'html_url': HERE}
CHECK = {'id': 1, 'name': 'build', 'conclusion': None, 'details_url': HERE + '/job/1'}


@pytest.mark.parametrize('running, what', [({'runs': [{**RUN, 'id': 6, 'status': 'completed'}, RUN]}, HERE), ({'checks': [CHECK]}, 'build'),
                                           ({'statuses': [{'context': 'outside', 'state': 'pending'}]}, 'outside')])
def test_what_something_still_runs_on_stays_for_now(strict, capsys, running, what):
    strict.pulls = [strict.merged(1, 'x/done')]
    sha = strict.pulls[0]['head']['sha']
    strict.quiet('x/done', sha, **running)
    assert strict.run() == {'main', 'x/done'}
    assert 'x/done stays for now: %s has not ended yet\n0 deleted' % what in capsys.readouterr().out
    strict.quiet('x/done', sha)
    assert strict.run() == {'main'}


def test_a_dry_run_says_what_would_stay(strict, capsys):
    strict.pulls = [strict.merged(1, 'done'), strict.merged(2, 'going'), strict.merged(3, 'unknown')]
    strict.quiet('going', strict.pulls[1]['head']['sha'], checks=[{**CHECK, 'name': 'build\r::error::x'}])
    strict.answer('repos/{owner}/{repo}/commits/%s/status?per_page=100&page=1' % strict.pulls[2]['head']['sha'], 'down')
    assert strict.run('', args=['--dry-run'], expect=1) == {'main', 'done', 'going', 'unknown'}
    out = capsys.readouterr().out
    assert 'going stays for now: build : :error: :x has not ended yet\nunknown was not deleted: it is not known' in out
    assert out.endswith('0 deleted, 1 could not be deleted (dry run)\n')


def test_an_empty_list_still_shows_what_would_go(strict, capsys):
    strict.pulls = [strict.merged(1, 'done')]
    assert strict.run('keep_list = "about.yaml#keep"') == {'main', 'done'}
    assert 'stays for now' not in capsys.readouterr().out


def test_the_run_of_the_clean_up_itself_does_not_count(strict, monkeypatch):
    strict.pulls = [strict.merged(1, 'done')]
    strict.quiet('done', strict.pulls[0]['head']['sha'], runs=[RUN], checks=[CHECK])
    monkeypatch.setenv('GITHUB_RUN_ID', '7')
    assert strict.run() == {'main'}


def test_a_branch_stays_if_nobody_knows_what_runs_on_it(strict, capsys):
    strict.pulls = [strict.merged(1, 'done')]
    strict.answer('repos/{owner}/{repo}/commits/%s/status?per_page=100&page=1' % strict.pulls[0]['head']['sha'], 'down')
    assert strict.run(expect=1) == {'main', 'done'}
    assert 'done was not deleted: it is not known whether something still uses it.' in capsys.readouterr().out


def meanwhile(monkeypatch, change):
    """What somebody else does after the first look at the repository."""
    look = bc.Repo

    def first():
        monkeypatch.setattr(bc, 'Repo', look)
        seen = look()
        change()
        return seen
    monkeypatch.setattr(bc, 'Repo', first)


def test_a_pull_request_opened_meanwhile_keeps_its_branch(strict, monkeypatch, capsys):
    strict.pulls = [strict.merged(1, 'again'), strict.merged(2, 'done')]
    meanwhile(monkeypatch, lambda: strict.answer('repos/{owner}/{repo}/pulls?state=all&per_page=100&page=1',
                                                 [*strict.pulls, pull(3, 'again', '0' * 40, state='open')]))
    assert strict.run() == {'main', 'again'}
    assert 'again stays for now: an open pull request uses it' in capsys.readouterr().out


@pytest.mark.parametrize('text, left', [('keep: [again]', {'main', 'again'}), ('keep:', {'main', 'again', 'done'})])
def test_a_list_changed_meanwhile_counts(strict, monkeypatch, text, left):
    strict.pulls = [strict.merged(1, 'again'), strict.merged(2, 'done')]
    strict.commit('list', **{'about.yaml': 'keep: []'})
    strict.push('main')
    changed = strict.commit('list', **{'about.yaml': text})
    meanwhile(monkeypatch, lambda: strict.sh('git', 'push', '-q', str(strict.remote), changed + ':refs/heads/main'))
    assert strict.run('keep_list = "about.yaml#keep"') == left


# ---- the list of branches to keep, in a file of the project -----------------------------------------------------------
@pytest.mark.parametrize('file, text, left', [
    ('about.yaml', 'project:\n  keep:\n    - "do*"  # why\n', {'main', 'done'}),
    ('about.yaml', 'project:\n  keep: []\n', {'main'}),
    ('about.yaml', 'project:\n  keep: # such as build/*\n', None),
    ('about.yaml', '\ufeffproject:\n  keep: [done]\n', {'main', 'done'}),  # as some editors begin a file
    ('about.toml', '[project]\nkeep = ["done"]', {'main', 'done'}),
    ('about.toml', '[project]\nkeep = []', {'main'}),
    ('about.toml', 'project = 1', None),
    ('about.json', '{"project": {"keep": ["done"]}}', {'main', 'done'}),
    ('other.yaml', 'project:\n  keep: []\n', None)])
def test_nothing_goes_before_the_project_has_said_what_to_keep(repo, capsys, file, text, left):
    repo.pulls = [pull(1, 'done', repo.branch('done'), merged='2026-01-02T00:00:00Z')]
    repo.commit('list', **{file: text})
    repo.push('main')
    place = 'about.%s#project.keep' % file.partition('.')[2]
    repo.write('.github/branch-cleanup.toml', 'keep_list = "%s"' % place)
    repo.write(file, '')  # what counts is the file on the default branch, and not the one that lies here
    assert repo.run() == (left or {'main', 'done'})
    out = capsys.readouterr().out
    assert (left is None) == ('nobody has filled in %s yet' % place in out)
    assert (left != {'main', 'done'}) == ('delete   pull request #1 is merged' in out)  # it still says what would go


def test_the_names_in_both_lists_stay(repo):
    repo.pulls = [pull(n, name, repo.branch(name), merged='2026-01-02T00:00:00Z') for n, name in enumerate(['done', 'demo', 'release/1'], 1)]
    repo.commit('list', **{'about.yaml': 'keep: [demo]'})
    repo.push('main')
    repo.write('.github/branch-cleanup.toml', 'keep = ["release/*"]\nkeep_list = "about.yaml#keep"')
    assert repo.run() == {'main', 'demo', 'release/1'}


@pytest.mark.parametrize('given, why', [(b'keep: [caf\xe9]\n', 'the file is not in UTF-8'), (b'keep: [done]\nabout: "It goes\n  on"\n', 'about.yaml: line 2 is of a form')])
def test_a_file_that_cannot_be_read_stops_everything_and_says_where(repo, capsys, given, why):
    repo.pulls = [pull(1, 'done', repo.branch('done'), merged='2026-01-02T00:00:00Z')]
    (repo.clone / 'about.yaml').write_bytes(given)
    repo.commit('list')
    repo.push('main')
    repo.write('.github/branch-cleanup.toml', 'keep_list = "about.yaml#keep"')
    assert repo.run(expect=1) == {'main', 'done'}
    assert why in capsys.readouterr().err


@pytest.mark.parametrize('file, text', [('about.yaml', 'project:\n  keep: main\n'), ('about.toml', 'project = '), ('about.json', '{"project": {"keep": [1]}}')])
def test_a_list_that_cannot_be_read_stops_everything(repo, capsys, file, text):
    repo.pulls = [pull(1, 'done', repo.branch('done'), merged='2026-01-02T00:00:00Z')]
    repo.commit('list', **{file: text})
    repo.push('main')
    repo.write('.github/branch-cleanup.toml', 'keep_list = "%s#project.keep"' % file)
    assert repo.run(expect=1) == {'main', 'done'}
    assert file in capsys.readouterr().err


@pytest.mark.parametrize('text, understood', [
    ('a:\n  b:\n  - x\n  - "y/*"\n  - \'z*\' # why\n  c: 1\n', True), ('---\n# a\na:\n    b: [x, "y*", ]  # why\n', True), ('a: {}\n', False),
    ('c: 1\nd:\n  b: [no]\na:\n  c:\n    b: [no]\n\n  "b": []\ne:\n  b: [no]\n', True), ('a:\n  c: |\n    b: [no]\n  b:\n    - feature/x.y-z\n', True),
    ('a:\n  b:\n', True), ('a:\n  b: ~\n', True), ('a:\nb: [no]\n', True), ('', True), ('a:\n  b: x\n', False), ('a:\n  b: |\n    - x\n', False),
    ('a:\n  b: [x,\n    y]\n', False), ('a:\n  b:\n    - x\n      y\n', False), ('a:\n  b:\n    - [x]\n', False), ('a:\n  b:\n    - x: y\n', False),
    ('a: {b: [x]}\n', False), ('a: &c\n  b: [x]\n', False), ('c: &c [x]\na:\n  b: *c\n', False), ('a:\n  b:\n    - "x\\u002a"\n', False),
    ('a:\n  b: []\n  b: [x]\n', False), ('a:\n  b:\n    -\n    - x\n', False), ('a:\n  b: [x, [y]]\n', False), ('a:\n  b: ["x,y"]\n', False),
    ('d: "see\na:\n  b: []\nend"\n', False), ("a:\n  d: !x 'see\n  b: []\n  end'\n", False), ('a:\n  b: [x]\n  ? b\n', False), ('c: ["x\\"]", y]\na:\n  b: [x]\n', True),
    ('c: "x # y"\nd: "[" # "z\ne: it\'s\na:\n  b: [x]\n', True), ('c: >-  # why\n  "say\n\n  - [\na:\n  b: [x]\n', True),
    ('a:\n  b:\n    -\tx\n', False), ('a:\n  b: []\n...\n---\na:\n  b: [x]\n', False)])
def test_yaml_is_read_as_everybody_reads_it_or_not_at_all(text, understood):
    try:
        got = bc.in_yaml(text, ['a', 'b'])
    except bc.Failed:
        got = False
    assert got == (((yaml.safe_load(text) or {}).get('a') or {}).get('b') if understood else False)


@pytest.mark.parametrize('text', ['only_merged = true\ndelete_unmerged = true', 'only_merged = true\ndelete_empty = true', 'keep_list = "about.yaml"',
                                  'keep_list = "about.txt#keep"', 'keep_list = "about.yaml#a b"'])
def test_settings_that_cannot_be_meant_are_refused(repo, text):
    repo.pulls = [pull(1, 'done', repo.branch('done'), merged='2026-01-02T00:00:00Z')]
    repo.write('.github/branch-cleanup.toml', text)
    assert repo.run(expect=1) == {'main', 'done'}
