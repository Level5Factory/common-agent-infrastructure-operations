import shutil
import subprocess

import pytest
from conftest import load

mend = load('tools/git_mend.py')


def sync(capsys, *args):
    """The exit status, and what it said"""
    status = mend.main(['sync', *args])
    said = capsys.readouterr()
    return status, said.out + said.err


def on_main(box, title='other', squash=None, **files):
    """A commit on the remote's main branch, with these files or with all the work of a branch, the way GitHub squashes it"""
    here = box.sh('git', 'branch', '--show-current')
    box.sh('git', 'checkout', '-q', '-B', 'main', 'origin/main')
    if squash:
        box.sh('git', 'merge', '-q', '--squash', squash)
    commit = box.commit(title, **files)
    box.push('main')
    box.sh('git', 'checkout', '-q', here)
    return commit


@pytest.fixture
def work(box):
    """main with one file, and a pushed branch `fix` with two commits that change it."""
    box.commit('start', a='1\n2\n3\n', b='b\n')
    box.push('main')
    box.sh('git', 'checkout', '-qb', 'fix')
    box.first = box.commit('first', a='one\n2\n3\n')
    box.second = box.commit('second', a='ONE\n2\n3\n')
    box.push('fix')
    return box


def log(box, what='origin/main..HEAD'):
    return box.sh('git', 'log', '--format=%s', what).split('\n')


@pytest.mark.parametrize('deleted', [False, True])  # the branch on the remote, as many code hosts do after a merge
def test_a_branch_goes_on_after_its_first_part_was_squashed(work, capsys, deleted):
    on_main(work, 'Fix (#1)', squash='fix')
    on_main(work, a='uno\n2\n3\n')  # the same line changes again, so git alone would find a conflict
    work.commit('third', c='c\n')
    work.write('d', 'd\n')
    if deleted:
        work.sh('git', 'push', '-q', 'origin', ':fix')
    status, said = sync(capsys, '-m', 'fourth')
    assert status == 0 and 'Fix (#1)' in said and 'pushed; %d commits ahead of main' % (2 if deleted else 5) in said
    assert log(work) == (['fourth', 'third'] if deleted else ['Merge origin/main into fix', 'fourth', 'third', 'second', 'first'])
    assert (work.clone / 'a').read_text() == 'uno\n2\n3\n'
    assert work.sh('git', 'rev-parse', 'fix', cwd=work.remote) == work.sh('git', 'rev-parse', 'HEAD')
    assert sync(capsys) == (0, 'fix: %d commits ahead of main\n' % (2 if deleted else 5))


@pytest.mark.parametrize('pushed', ['second', 'mine', 'theirs'])  # the last commit there: from before the squash, a new one, or one of somebody else
@pytest.mark.parametrize('later', [(), ('uno',), ('1',), ('1', 'uno')])  # main stays, changes the line again, takes it back, or does both
@pytest.mark.parametrize('conflict', [False, True])
def test_no_commit_on_the_remote_is_ever_replaced(work, capsys, pushed, later, conflict):
    if pushed == 'theirs':
        work.commit('theirs', d='d\n')
        work.push('fix')
    on_main(work, 'Fix (#1)', squash='fix')
    for value in later:
        on_main(work, a=value + '\n2\n3\n')
    if conflict:
        on_main(work, c='main\n')
    if pushed == 'theirs':  # and I never saw it
        work.sh('git', 'reset', '-q', '--hard', work.second)
    work.commit('mine', c='mine\n')
    work.sh('git', 'config', 'merge.conflictStyle', 'diff3')  # which must not change the answer
    if pushed == 'mine':
        work.push('fix')
    there = work.sh('git', 'rev-parse', 'fix', cwd=work.remote)
    status, said = sync(capsys)
    assert status == (conflict or later == ('1',)) and 'not pushed' not in said and ('conflicts with main in c' in said) == conflict
    assert ('main took back' in said) == (later == ('1',)) and (work.clone / 'c').read_text() == 'mine\n'
    work.sh('git', 'merge-base', '--is-ancestor', there, 'refs/heads/fix', cwd=work.remote)
    if not conflict:
        assert (work.clone / 'a').read_text() == (*later, 'ONE')[len(later) and -2] + '\n2\n3\n'


@pytest.mark.parametrize('conflict', [False, True])
def test_main_took_the_work_back_and_the_branch_is_gone_there(work, capsys, conflict):
    on_main(work, 'Fix (#1)', squash='fix')
    on_main(work, a='1\n2\n3\n', **({'c': 'main\n'} if conflict else {}))
    work.sh('git', 'push', '-q', 'origin', ':fix')
    work.commit('mine', c='mine\n')
    status, said = sync(capsys)
    assert status == 1 and 'main took back' in said and 'pushed; ' in said and log(work)[-3:] == ['mine', 'second', 'first']


def test_somebody_replaced_commits_on_the_remote(work, capsys, tmp_path):
    """As to remove something from the history, so nothing may bring it back"""
    shutil.copytree(work.clone, tmp_path / 'two')
    work.commit('third', c='c\n')
    work.sh('git', 'push', '-q', '--force', 'origin', 'HEAD~2:fix')
    work.clone = tmp_path / 'two'
    work.commit('mine', d='d\n')
    for _ in range(2):
        status, said = sync(capsys, '-C', str(work.clone))
        assert status == 1 and 'not pushed: somebody replaced commits of origin/fix' in said and 'git rebase --onto origin/fix ' + work.second[:7] in said
        assert work.sh('git', 'rev-parse', 'fix', cwd=work.remote) == work.first
    work.sh('git', 'rebase', '-q', '--onto', 'origin/fix', work.second)  # as it says
    assert sync(capsys, '-C', str(work.clone))[0] == 0 and log(work) == ['mine', 'first']
    on_main(work, 'Fix (#1)', squash='fix')
    work.sh('git', 'push', '-q', '--force', 'origin', 'main:fix')
    work.commit('more', e='e\n')
    assert sync(capsys, '-C', str(work.clone))[0] == 0 and log(work) == ['more']  # main has them, so nothing comes back


@pytest.mark.parametrize('later', ['eins', 'ONE'])  # a new line, or back to the one that was squashed
def test_main_changes_again_after_it_was_taken_in(work, capsys, later):
    on_main(work, 'Fix (#1)', squash='fix')
    on_main(work, a='uno\n2\n3\n')
    work.commit('third', c='c\n')
    work.push('fix')
    assert sync(capsys)[0] == 0
    on_main(work, a=later + '\n2\n3\n')
    assert sync(capsys)[1].startswith('fix: took in 1 commit of main; pushed; ') and (work.clone / 'a').read_text() == later + '\n2\n3\n'


@pytest.mark.parametrize('later', ['eins', '1'])
def test_a_part_was_squashed_after_main_was_taken_in(work, capsys, later):
    on_main(work, b='B\n')
    work.commit('third', c='c\n')
    work.sh('git', 'fetch', '-q')
    work.sh('git', 'merge', '-q', '--no-edit', 'origin/main')
    on_main(work, 'Fix (#1)', squash=work.second)
    on_main(work, a=later + '\n2\n3\n', b='b\n')
    status, said = sync(capsys)
    assert status == (later == '1') and 'main %s the work up to %s already' % ('had' if status else 'has', work.second[:7]) in said
    assert [(work.clone / name).read_text() for name in 'abc'] == [later + '\n2\n3\n', 'b\n', 'c\n']


def test_work_taken_back_after_the_merge_is_not_lost(work, capsys):
    on_main(work, 'Fix (#1)', squash='fix')
    work.sh('git', 'revert', '--no-edit', work.second, work.first)
    assert sync(capsys)[0] == 0 and (work.clone / 'a').read_text() == '1\n2\n3\n'


def test_a_stop_in_the_middle_of_a_merge(work, capsys, monkeypatch):
    on_main(work, 'Fix (#1)', squash='fix')
    on_main(work, b='B\n')
    work.commit('third', c='c\n')
    git = mend.Clone.git

    def stop(self, *args, **how):
        done = git(self, *args, **how)
        if args[0] == 'read-tree':
            raise KeyboardInterrupt
        return done
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(mend.Clone, 'git', stop)
        sync(capsys)
    assert sync(capsys, '-m', 'the rest')[0] == 0 and (work.clone / 'b').read_text() == 'B\n'


def test_a_merge_that_holds_a_change_of_its_own(work, capsys):
    """A rebase would leave it out"""
    on_main(work, 'Fix (#1)', squash='fix')
    on_main(work, a='uno\n2\n3\n')
    work.sh('git', 'checkout', '-qb', 'side')
    work.commit('side', c='c\n')
    work.sh('git', 'checkout', '-q', 'fix')
    work.commit('third', d='d\n')
    work.sh('git', 'merge', '-q', '--no-commit', 'side')
    work.commit('merge', e='only here\n')
    assert sync(capsys)[0] == 0 and (work.clone / 'e').exists() and (work.clone / 'a').read_text() == 'uno\n2\n3\n'


def test_a_part_that_main_took_back_and_brought_again(work, capsys):
    """Main took the first part back before the branch took main in, and brings it again with the next one"""
    on_main(work, 'Fix (#1)', squash='fix')
    on_main(work, a='1\n2\n3\n')
    work.commit('third', c='c\n')
    assert 'main took back' in sync(capsys)[1]
    on_main(work, a='ONE\n2\n3\n', c='c\n')
    assert sync(capsys)[0] == 0 and (work.clone / 'a').read_text() == 'ONE\n2\n3\n'


def test_main_went_back_to_the_middle_of_the_branch(work, capsys):
    on_main(work, 'Fix (#1)', squash='fix')
    on_main(work, a='one\n2\n3\n')
    work.commit('third', c='c\n')
    assert 'up to %s already, as ' % work.second[:7] in sync(capsys)[1] and (work.clone / 'a').read_text() == 'one\n2\n3\n'


def test_the_branch_takes_back_a_part_that_main_has(work, capsys):
    work.sh('git', 'checkout', '-qb', 'more', 'origin/main')
    work.commit('part', a='one\n2\n3\n', d='d\n')
    work.commit('not so', a='1\n2\n3\n', c='c\n', d='')
    on_main(work, a='one\n2\n3\n', c='c\n')  # now main has what came with `not so`, but not what it took back
    on_main(work, d='d\n')
    assert sync(capsys)[0] == 0 and [(work.clone / name).read_text() for name in 'acd'] == ['1\n2\n3\n', 'c\n', '']


@pytest.mark.parametrize('again', [False, True])
def test_main_took_the_work_back(work, capsys, again):
    """The commits stay on the branch, and it says so, because a merge leaves this work out"""
    work.commit('first of b', b='b\n' + '\n' * 9 + 'mine\n', c='c\n')
    work.push('fix')
    by = on_main(work, 'Fix (#1)', squash='fix')
    if again:  # the end of b is another one now, and its start is as before the work.  Of a, nothing was taken back
        on_main(work, b='b\n' + '\n' * 9 + 'theirs\n', a='uno\n2\n3\n')
        work.commit('repair', d='d\n')
        assert sync(capsys)[0] == 0 and (work.clone / 'c').exists()
        return
    work.sh('git', 'checkout', '-q', 'main')
    work.sh('git', 'revert', '--no-edit', by)
    work.push('main')
    work.sh('git', 'checkout', '-q', 'fix')
    work.commit('repair', d='d\n')
    status, said = sync(capsys)
    assert status == 1 and 'main had the work up to ' in said and 'main took back what it had of your work in a, b, c. git log origin/main -- FILE ' in said
    assert log(work, 'origin/main..origin/fix')[1:] == ['repair', 'first of b', 'second', 'first'] and not (work.clone / 'c').exists()
    work.sh('git', 'revert', '--no-edit', 'origin/main')  # as it says
    assert (work.clone / 'c').exists() and (work.clone / 'a').read_text() == 'ONE\n2\n3\n'
    assert sync(capsys)[0] == 0


def test_all_of_it_was_merged(work, capsys):
    on_main(work, 'Fix (#1)', squash='fix')
    status, said = sync(capsys)
    assert status == 0 and 'no work that main lacks' in said
    assert work.sh('git', 'rev-parse', 'HEAD') == work.sh('git', 'rev-parse', 'origin/main')
    assert work.sh('git', 'rev-parse', 'fix', cwd=work.remote) == work.second


def test_an_open_branch_takes_main_in(work, capsys):
    on_main(work, b='B\n')
    work.write('c', 'c\n')
    work.sh('git', 'push', '-q', 'origin', 'HEAD^:refs/heads/fix', '--force')
    work.sh('git', 'branch', '-dr', 'origin/fix')  # with what this clone knows of the commit that was there
    assert sync(capsys, '--no-push', '-m', 'third')[0] == 0
    assert work.sh('git', 'rev-parse', 'fix', cwd=work.remote) == work.first
    assert sync(capsys) == (0, 'fix: pushed; 4 commits ahead of main\n')
    assert log(work)[1:] == ['third', 'second', 'first'] and (work.clone / 'b').read_text() == 'B\n'
    work.sh('git', 'checkout', '-qb', 'new', 'origin/main')
    work.commit('one', a='x\n2\n3\n', c='c\n')
    work.commit('two', a='y\n2\n3\n')
    on_main(work, a='y\n2\n3\n')  # a rebase would stop at `one`, and a merge does not
    assert sync(capsys) == (0, 'new: took in 1 commit of main; pushed; 3 commits ahead of main\n')
    work.sh('git', 'checkout', '-q', '--orphan', 'pages')
    assert sync(capsys, '-m', 'pages') == (0, 'pages: committed 3 files; pushed; 1 commit ahead of main\n')


def test_a_conflict_changes_nothing_but_the_work_is_safe(work, capsys):
    on_main(work, a='uno\n2\n3\n')
    work.write('c', 'c\n')
    status, said = sync(capsys, '-m', 'third')
    assert status == 1 and 'conflicts with main in a' in said and 'git merge origin/main' in said
    assert log(work, 'fix') == ['third', 'second', 'first', 'start'] and not work.sh('git', 'status', '--porcelain')
    assert work.sh('git', 'rev-parse', 'fix', cwd=work.remote) == work.sh('git', 'rev-parse', 'HEAD')


@pytest.mark.parametrize('later', ['uno', '1'])  # a new line, or back to the first one
@pytest.mark.parametrize('other', ['main', 'fix'])
def test_a_merge_by_hand_shows_the_real_conflicts_only(work, capsys, tmp_path, later, other):
    shutil.copytree(work.clone, tmp_path / 'two')
    on_main(work, 'Fix (#1)', squash='fix')
    on_main(work, a=later + '\n2\n3\n', **({'c': 'main\n'} if other == 'main' else {}))
    if other == 'fix':
        work.commit('third', c='fix\n')
        assert sync(capsys)[0] == (later == '1')
        work.clone = tmp_path / 'two'
    work.commit('mine', c='mine\n')
    status, said = sync(capsys, '-C', str(work.clone))
    assert status == 1 and 'conflict' in said and 'Fix (#1)' in said and 'git merge origin/%s' % other in said
    with pytest.raises(AssertionError):
        work.sh('git', 'merge', 'origin/' + other)
    assert work.sh('git', 'diff', '--name-only', '--diff-filter=U') == 'c' and (work.clone / 'a').read_text() == later + '\n2\n3\n'


def test_somebody_else_pushed_to_the_branch(work, capsys):
    theirs = work.commit('theirs', c='c\n')
    work.push('fix')
    work.sh('git', 'reset', '-q', '--hard', work.second)
    work.commit('ours', d='d\n')
    status, said = sync(capsys)
    assert status == 0 and 'took in what origin/fix had' in said
    work.sh('git', 'merge-base', '--is-ancestor', theirs, 'refs/heads/fix', cwd=work.remote)
    work.sh('git', 'reset', '-q', '--hard', work.second)
    work.commit('ours', c='C\n')
    status, said = sync(capsys)
    assert status == 1 and 'conflict in c' in said and log(work, 'HEAD')[0] == 'ours'


@pytest.mark.parametrize('later', ['uno', '1'])  # a new line, or back to the first one
@pytest.mark.parametrize('more', [False, True])
def test_two_who_work_on_one_branch_after_a_squash(work, capsys, tmp_path, later, more):
    shutil.copytree(work.clone, tmp_path / 'two')
    on_main(work, 'Fix (#1)', squash='fix')
    on_main(work, a=later + '\n2\n3\n')
    work.commit('third', c='c\n')
    old = ['second', 'first']
    assert sync(capsys)[0] == (later == '1') and log(work, 'origin/main..origin/fix')[1:] == ['third', *old]
    work.clone = tmp_path / 'two'
    if more:
        work.commit('fourth', d='d\n')
    status, said = sync(capsys, '-C', str(work.clone))
    assert status == 0 and 'took in what origin/fix had' in said
    assert (work.clone / 'a').read_text() == later + '\n2\n3\n' and [one for one in log(work) if 'erge' not in one] == ['fourth'] * more + ['third', *old]


def test_one_of_two_took_in_main_by_hand(work, capsys, tmp_path):
    """The other one changed what main changed too, so their work conflicts, also where the commits may not be moved"""
    shutil.copytree(work.clone, tmp_path / 'two')
    on_main(work, 'Fix (#1)', squash='fix')
    on_main(work, b='main\n')
    work.commit('third', b='mine\n')
    assert 'took in ' in sync(capsys)[1]
    work.clone = tmp_path / 'two'
    work.sh('git', 'fetch', '-q', 'origin', 'main:refs/remotes/origin/main')
    work.sh('git', 'merge', '-q', '--no-edit', 'origin/main')
    work.commit('fourth', c='c\n')
    work.sh('git', 'push', '-q', 'origin', 'HEAD:refs/heads/copy')
    status, said = sync(capsys, '-C', str(work.clone))
    assert status == 1 and 'not pushed: origin/fix has other commits, which conflict in b' in said and (work.clone / 'b').read_text() == 'main\n'


@pytest.mark.parametrize('later', ['uno', '1'])
def test_work_of_both_sides_was_squashed(work, capsys, tmp_path, later):
    """I have not pushed since, somebody else has, and main has a part of each"""
    work.commit('mine', c='c\n')
    shutil.copytree(work.clone, tmp_path / 'two')
    work.sh('git', 'reset', '-q', '--hard', work.second)
    work.commit('theirs', d='d\n')
    work.push('fix')
    on_main(work, 'Theirs (#2)', squash='fix')
    on_main(work, 'Mine (#3)', c='c\n')
    on_main(work, a=later + '\n2\n3\n', c=later, d=later)
    work.commit('more', e='e\n')
    work.push('fix')
    work.clone = tmp_path / 'two'
    assert sync(capsys, '-C', str(work.clone))[0] == (later == '1')
    assert [(work.clone / name).read_text() for name in 'acde'] == [later + '\n2\n3\n', later, later, 'e\n']


def test_a_new_branch_and_several_clones_at_once(work, capsys, tmp_path):
    shutil.copytree(work.clone, tmp_path / 'two')
    on_main(work, b='B\n')
    work.sh('git', 'checkout', '-q', '-B', 'main', work.second + '~2')
    work.write('new', 'x\n')
    assert 'there is work on main itself' in sync(capsys, '-m', 'New', '--onto', 'fix')[1]
    work.write('.env', 'KEY=1\n')
    work.write('server.PEM', 'x\n')
    work.write('local.env', 'KEY=1\n')
    assert 'origin has a branch fix already' in sync(capsys, '-m', 'New', '--branch', 'fix')[1]
    status, said = sync(capsys, '-m', 'New', '--branch', 'new')
    assert status == 1 and '.env, local.env, server.PEM' in said and log(work, 'HEAD') == ['start']
    (work.clone / 'server.PEM').unlink()
    (work.clone / 'local.env').unlink()
    (work.clone / '.env').rename(work.clone / '.env.example')
    status, said = sync(capsys, '-C', str(tmp_path), '-m', 'New', 'clone', 'two', 'none')
    assert status == 1 and [line.split(':')[0] for line in sorted(said.splitlines()) if 'ahead of main' in line] == ['clone', 'two'] and 'none: ' in said
    assert 'new' in work.remote_branches() and log(work) == ['New']  # on top of main, with no merge


def test_a_branch_on_top_of_another_open_branch(work, capsys):
    work.sh('git', 'checkout', '-qb', 'next')
    work.commit('next', c='c\n')
    on_main(work, b='B\n')
    assert sync(capsys)[0] == 0
    work.sh('git', 'merge-base', '--is-ancestor', work.second, 'refs/heads/next', cwd=work.remote)  # `fix` has this commit too


def test_a_hook_that_stops_the_merge(work, capsys):
    on_main(work, 'Fix (#1)', squash='fix')
    on_main(work, a='uno\n2\n3\n')
    work.commit('third', c='c\n')
    work.push('fix')
    before = work.sh('git', 'rev-parse', 'HEAD')
    hook = work.clone / '.git' / 'hooks' / 'commit-msg'
    hook.write_text('#!/bin/sh\necho not today >&2; exit 1\n')
    hook.chmod(0o755)
    status, said = sync(capsys)
    assert status == 1 and 'not pushed: git commit: not today' in said and work.sh('git', 'rev-parse', 'HEAD') == before
    assert not work.sh('git', 'status', '--porcelain') and not (work.clone / '.git' / 'MERGE_HEAD').exists()


def test_a_submodule_goes_along(work, capsys):
    """Git does not move it, so the next commit would take back what main records"""
    lib, seen = work.tmp / 'lib', []
    with open(work.tmp / 'gitconfig', 'a') as f:
        f.write('[protocol "file"]\nallow = always\n')
    work.sh('git', 'init', '-q', str(lib))
    for text in 'xyz':
        work.sh('git', 'commit', '-q', '--allow-empty', '-m', text, cwd=lib)
        seen.append(work.sh('git', 'rev-parse', 'HEAD', cwd=lib))
    work.sh('git', 'submodule', '--quiet', 'add', str(lib), 'lib')

    def record(commit, branch='main'):
        """Somebody else records another commit of the submodule in main"""
        here = work.sh('git', 'branch', '--show-current')
        work.sh('git', 'checkout', '-q', '-B', branch, 'origin/main')
        work.sh('git', 'update-index', '--cacheinfo', '160000,%s,lib' % commit)
        work.sh('git', 'commit', '-qm', 'raise lib')
        work.push(branch)
        work.sh('git', 'checkout', '-q', here)

    def recorded_and_checked_out():
        return work.sh('git', 'rev-parse', 'HEAD:lib'), work.sh('git', 'rev-parse', 'HEAD', cwd=work.clone / 'lib')
    work.sh('git', 'checkout', '-q', seen[0], cwd=work.clone / 'lib')
    work.commit('add lib')
    work.push('fix', 'fix:main')
    work.commit('third', c='c\n')
    for commit in (seen[1], seen[0]):  # to a newer one, and back
        record(commit)
        for name in 'de':
            work.write(name, commit)
            assert sync(capsys, '-C', 'lib/..', '-m', name)[0] == 0 and recorded_and_checked_out() == (commit, commit)
    record(seen[1])
    work.sh('git', 'merge', '-q', 'origin/main')
    work.write('f', 'f\n')
    status, said = sync(capsys, '-m', 'f')
    assert status == 1 and said.startswith('submodule lib lacks the commit that is recorded for it') and recorded_and_checked_out() == (seen[1], seen[0])
    work.sh('git', 'add', 'lib')  # as the message says, if it is meant
    assert sync(capsys, '-m', 'f')[0] == 0 and recorded_and_checked_out() == (seen[0], seen[0])
    work.sh('git', 'config', 'submodule.lib.update', 'none')
    work.sh('git', 'checkout', '-q', seen[1], cwd=work.clone / 'lib')
    work.commit('newer lib')
    record(seen[0])  # back to an older one
    assert 'submodule lib is not at the commit recorded for it: its settings keep it where it is' in sync(capsys)[1]
    work.write('f', 'F\n')
    assert ' or is at one that was recorded earlier, ' in sync(capsys, '-m', 'F')[1] and recorded_and_checked_out() == (seen[0], seen[1])
    work.sh('git', 'checkout', '-q', '--', 'f')
    record(seen[2])
    work.sh('git', 'checkout', '-q', '-B', 'main', 'origin/main~1')
    work.sh('git', 'checkout', '-q', seen[0], cwd=work.clone / 'lib')
    assert sync(capsys)[1].endswith('raise lib; submodule lib is not at the commit recorded for it: its settings keep it where it is\n')
    work.sh('git', 'config', '--unset', 'submodule.lib.update')
    work.sh('git', 'submodule', '--quiet', 'update')
    assert sync(capsys)[0] == 0 and recorded_and_checked_out() == (seen[2], seen[2])


def test_a_tag_with_the_name_of_the_branch(work, capsys):
    work.sh('git', 'tag', 'fix')
    work.sh('git', 'tag', 'main')
    work.commit('third', c='c\n')
    assert sync(capsys) == (0, 'fix: pushed; 3 commits ahead of main\n') and work.remote_branches() == {'fix', 'main'}
    work.sh('git', 'checkout', '-q', '-B', 'main', 'origin/main', '--')
    work.write('d', 'd\n')
    assert 'there is work on main itself' in sync(capsys, '-m', 'x')[1] and work.remote_branches() == {'fix', 'main'}


def test_conflicts_are_not_committed(work, capsys):
    work.write('a', 'uno\n2\n3\n')
    work.sh('git', 'stash', '-q')
    before = work.commit('third', a='eins\n2\n3\n')
    with pytest.raises(AssertionError):
        work.sh('git', 'stash', 'pop')
    for args in ((), ('-m', 'x')):
        assert sync(capsys, *args) == (1, 'conflicts are not resolved in a. Resolve them, and git add the files\n')
    assert work.sh('git', 'rev-parse', 'HEAD') == before


def test_what_stops_it(work, capsys):
    work.sh('git', 'clone', '-q', str(work.remote), 'inner')
    assert 'a clone of its own: inner/. ' in sync(capsys, '-m', 'x')[1]
    shutil.rmtree(work.clone / 'inner')
    work.write('a', 'x')
    assert '1 file not committed' in sync(capsys)[1]
    work.sh('git', 'config', 'remote.origin.pushurl', 'nowhere')
    assert 'committed 1 file; not pushed: ' in sync(capsys, '-m', 'x')[1]
    work.sh('git', 'checkout', '-q', '--detach')
    assert 'no branch is checked out' in sync(capsys)[1]
    work.sh('git', 'checkout', '-q', 'fix')
    assert 'no branch nowhere' in sync(capsys, '--onto', 'nowhere')[1]
    work.sh('git', 'merge', '-q', '-s', 'ours', '--no-commit', '--no-ff', 'main~0')
    (work.clone / '.git' / 'MERGE_HEAD').write_text(work.first + '\n')
    assert 'a merge is half done' in sync(capsys)[1]


def test_options_and_variables_that_mean_nothing_here(work, capsys, monkeypatch):
    for args in (['trace', '-m', 'x'], ['trace', '--no-push'], ['look', '--onto', 'fix'], ['sync', '--offline']):
        with pytest.raises(SystemExit) as stop:
            mend.main(args)
        assert stop.value.code == 2 and args[1] + ' goes with ' in capsys.readouterr().err
    monkeypatch.setenv('GIT_DIR', str(work.remote))
    assert sync(capsys) == (0, 'fix: 2 commits ahead of main\n')


def test_a_shallow_clone_gets_its_history(work, capsys, tmp_path):
    on_main(work, b='B\n')
    work.sh('git', 'clone', '-q', '--depth=1', '--branch=fix', 'file://%s' % work.remote, str(tmp_path / 'thin'))
    assert sync(capsys, '-C', str(tmp_path / 'thin'))[0] == 0


def trace(capsys, *args):
    status = mend.main(['trace', *args])
    said = capsys.readouterr()
    return status, said.out + said.err


def test_what_became_of_work(work, capsys):
    by = on_main(work, 'Fix (#1)', squash='fix')[:7]
    on_main(work, a='uno\n2\n3\n')
    assert trace(capsys, 'fix', 'main~2') == (0, 'fix: in main, as %s Fix (#1)\nmain~2: in main\n' % by)
    work.sh('git', 'checkout', '-qb', 'more', 'fix')
    work.commit('more', c='c\n')
    work.push('more')
    status, said = trace(capsys, 'm*')
    assert status == 1 and 'more: 1 commit not in main; the work up to %s is, as %s' % (work.second[:7], by) in said
    assert ' knows z*' in trace(capsys, 'z*')[1]


def test_rebased_commits_and_a_remote_of_another_name(work, capsys):
    work.sh('git', 'remote', 'rename', 'origin', 'other')
    work.sh('git', 'checkout', '-q', '--detach', 'main')
    work.commit('before', b='B\n')
    work.sh('git', 'cherry-pick', work.first, work.second)  # as a rebase merge does it
    work.sh('git', 'push', '-q', 'other', 'HEAD:main')
    first, second = work.sh('git', 'log', '-2', '--reverse', '--format=%h', 'HEAD').split()
    assert trace(capsys, '--remote', 'other', work.first, 'fix') == (0, '%s: in main, as %s first\nfix: in main, as %s second\n' % (work.first, first, second))
    assert trace(capsys, '--remote', 'other', 'ma*')[1] == 'main: in main\n'


def test_names_that_only_the_remote_has(work, capsys):
    by = on_main(work, b='B\n')
    work.sh('git', 'tag', '-a', '-m', 'one', 'v1', by, cwd=work.remote)
    work.sh('git', 'update-ref', 'refs/pull/7/head', by, cwd=work.remote)
    assert trace(capsys, 'pull/*/head', 'tags/*') == (0, 'pull/7/head: in main\ntags/v1: in main\n') and not work.sh('git', 'tag')
    far = work.sh('git', 'commit-tree', '-p', by, '-m', 'far', work.second + '^{tree}', cwd=work.remote)
    work.sh('git', 'update-ref', 'refs/pull/8/head', far, cwd=work.remote)
    assert far + ': 1 commit not in main; ' in trace(capsys, far)[1]
    work.sh('git', 'clone', '-q', '--bare', str(work.remote), str(work.tmp / 'bare'))
    assert trace(capsys, '-C', str(work.tmp / 'bare'), 'main') == (0, 'main: in main\n')
    work.sh('git', 'checkout', '-q', '--orphan', 'new')
    assert trace(capsys, 'main')[0] == 0
    work.commit('new', a='new\n')
    work.write('a', 'newer\n')
    assert 'fix: 2 commits not in main; also changes a (' in trace(capsys, 'fix')[1]
    work.sh('git', 'tag', 'file', by + ':b', cwd=work.remote)
    assert trace(capsys, 'tags/*')[0] == 0 and 'knows tags/file' in trace(capsys, 'tags/file')[1]
    assert 'knows z*, y.' in trace(capsys, 'z*', 'b' * 40, 'y')[1]


def test_what_others_and_you_did_since(work, capsys):
    by = on_main(work, 'Fix (#1)', squash='fix')[:7]
    other = work.tmp / 'other'
    work.sh('git', 'clone', '-q', '-b', 'fix', str(work.remote), str(other), cwd=work.tmp)
    (other / 'c').write_text('c')
    for command in (['add', 'c'], ['commit', '-qm', 'c'], ['push', '-q', 'origin', 'fix', 'fix:unseen']):
        work.sh('git', *command, cwd=other)
    said = trace(capsys, '-C', str(work.clone), 'fix', 'unseen')[1]
    assert said.count(': 1 commit not in main; the work up to %s is, as %s Fix (#1) (' % (work.second[:7], by)) == 2
    work.sh('git', 'push', '-q', '--force', 'origin', work.second + ':fix')
    work.commit('not pushed', d='d')
    status, said = trace(capsys, '?ix')
    assert status == 1 and 'fix: in main, as %s' % by in said and 'fix here: 1 commit not in main' in said
    work.sh('git', 'reset', '-q', '--hard', work.second)
    work.sh('git', 'merge', '-q', '--no-edit', 'origin/main')
    work.commit('more', d='d')
    status, said = trace(capsys, 'HEAD~1', 'HEAD', '--onto', 'main')
    assert status == 1 and 'HEAD~1: in main, as %s' % by in said and 'HEAD: 1 commit not in main; the work up to' in said


@pytest.mark.parametrize('status, said, ask', [(0, '\0\0', lambda clone: clone.files('a', 'b')), (0, ' M \0', lambda clone: clone.changes()),
                                               (128, '', lambda clone: clone.commit('HEAD'))])
def test_what_git_cannot_read_is_not_taken_for_no_work(monkeypatch, status, said, ask):
    monkeypatch.setattr(mend.subprocess, 'run', lambda *args, **more: subprocess.CompletedProcess([], status, said, ''))
    with pytest.raises(mend.Failed, match='^git (diff-tree|status) names a file without a name|^git rev-parse: '):
        ask(mend.Clone())


def test_a_submodule_that_moved_is_work(box, capsys):
    box.move('lib', 'a')
    box.push('main')
    box.sh('git', 'checkout', '-qb', 'newer')
    box.move('lib', 'b')
    box.push('newer')
    assert trace(capsys, 'newer')[1].startswith('newer: 1 commit not in main')


def test_work_that_was_given_up_is_not_in_main(work, capsys):
    on_main(work, a='uno\n2\n3\n')
    work.sh('git', 'merge', '-q', '--no-edit', '-X', 'theirs', 'origin/main')  # it takes only what main has
    assert 'HEAD: 3 commits not in main (' in trace(capsys, 'HEAD')[1]
    work.sh('git', 'reset', '-q', '--hard', work.second)
    work.sh('git', 'revert', '--no-edit', work.second, work.first)
    status, said = trace(capsys, 'HEAD', work.first)
    assert status == 1 and said.count(' not in main (') == 2
    for name in ('\udcff[\u00e9]', 'new\nline'):
        work.commit('kept', **{name: 'c\n'})
        by = on_main(work, 'Keep (#2)', squash='fix')[:7]
        said = trace(capsys, 'HEAD', work.first)[1]
        assert 'HEAD: in main, as %s' % by in said
    assert '%s: 1 commit not in main; a branch that holds it was merged as %s Keep (#2) (' % (work.first, by) in said


def test_work_that_was_taken_back_after_it_was_merged(work, capsys):
    on_main(work, 'Fix (#1)', squash='fix')
    work.sh('git', 'revert', '--no-edit', work.second, work.first)  # a plain merge would not notice that main lacks this
    assert 'HEAD: 2 commits not in main; the work up to %s is, as ' % work.second[:7] in trace(capsys, 'HEAD')[1]
    by = on_main(work, 'Back', a='1\n2\n3\n')[:7]
    assert trace(capsys, 'HEAD') == (0, 'HEAD: in main, as %s Back\n' % by)
    assert trace(capsys, 'origin/fix')[1].endswith(' Fix (#1); main took back a part of it since, in a\n') and trace(capsys, 'origin/fix')[0] == 1


def test_a_true_merge_and_a_branch_that_the_remote_deleted(work, capsys, tmp_path):
    work.sh('git', 'clone', '-q', '--depth=1', '--branch=fix', 'file://%s' % work.remote, str(tmp_path / 'thin'))
    assert 'fix: 2 commits not in main (' in trace(capsys, '-C', str(tmp_path / 'thin'), 'fix')[1]
    work.sh('git', 'checkout', '-q', 'main')
    work.sh('git', 'branch', '-q', '-D', 'fix')
    work.sh('git', 'branch', '-q', '-D', 'fix', cwd=work.remote)
    assert 'fix: 2 commits not in main; no longer on origin (' in trace(capsys, 'fix')[1]
    work.sh('git', 'merge', '-q', '--no-ff', '-m', 'Merge fix', 'origin/fix')
    work.sh('git', 'push', '-q', 'origin', 'HEAD:main')
    by = work.sh('git', 'rev-parse', '--short', 'HEAD')
    assert trace(capsys, 'fix') == (0, 'fix: in main, as %s Merge fix; no longer on origin\n' % by)
    on_main(work, b='B\n')
    assert trace(capsys, work.second, work.first, 'HEAD') == (0, '{1}: in main, as {0} Merge fix\n{2}: in main, as {0} Merge fix\nHEAD: in main\n'.format(by, work.second, work.first))


def test_a_passing_fault_of_the_network(monkeypatch):
    clone, pauses, status = mend.Clone(), [], [0, 128, 128]
    monkeypatch.setattr(mend.time, 'sleep', pauses.append)
    monkeypatch.setattr(clone, 'git', lambda *args, ok, stdin: mend.subprocess.CompletedProcess(args, status.pop(), '', 'error: 502'))
    assert clone.online('fetch').returncode == 0 and pauses == [2, 4]


def test_who_else_changes_the_same_files(work, capsys):
    work.sh('git', 'checkout', '-qb', 'mine', 'origin/main')
    assert trace(capsys) == (0, 'no other branch changes the same files\n')
    work.write('a', 'eins\n2\n3\n')  # not committed yet
    assert 'fix: 2 commits not in main; also changes a (' in trace(capsys)[1]
    work.commit('mine')
    status, said = trace(capsys)
    assert status == 1 and 'fix: 2 commits not in main; conflicts with you in a (' in said
    on_main(work, b='B\n')
    work.sh('git', 'checkout', '-q', '-B', 'fix', 'mine~1')
    work.sh('git', 'mv', 'a', 'z')
    work.commit('rename', b='bee\n')
    work.push('+fix', 'mine')
    work.sh('git', 'checkout', '-q', 'mine')
    work.sh('git', 'merge', '-q', '--no-edit', 'origin/main')
    status, said = trace(capsys)
    assert 'fix: 1 commit not in main; ' in said and ' a (' in said and 'mine' not in said and ' b' not in said  # b is main's
    assert 'conflicts' not in said
    work.sh('git', 'checkout', '-q', 'fix')
    work.commit('both', z='4\n2\n3\n')
    work.push('fix', 'mine', 'fix:refs/heads/left')
    work.sh('git', 'checkout', '-q', 'mine')
    for said in (trace(capsys)[1], trace(capsys, 'fix')[1]):
        assert 'fix: 2 commits not in main; conflicts with you in a (' in said  # by the name that I know
    work.sh('git', 'branch', '-q', '-u', 'origin/fix', 'fix')
    work.sh('git', 'branch', '-q', '-D', 'fix', 'left', cwd=work.remote)
    work.sh('git', 'checkout', '-q', '-b', 'next', 'origin/fix')
    work.commit('more', **{'n\nm': 'n\n'})
    work.sh('git', 'checkout', '-q', 'mine')
    work.commit('more', **{'n\nm': 'm\n'})
    for tidy in ('show', 'prune'):
        work.sh('git', 'remote', tidy, 'origin')
        said = trace(capsys)[1]
        assert 'fix: 2 commits not in main; no longer on origin; conflicts with you in a (' in said  # it may hold newer work
        assert 'next: 3 commits not in main; conflicts with you in a, n\\nm (' in said and 'left: ' not in said


def test_where_a_merge_would_conflict(work, capsys):
    first = on_main(work, 'Fix (#1)', squash='fix')
    work.commit('more', a='ONE\n2\nthree\n', b='bee\n', d='a file\n')
    work.push('fix')
    work.sh('git', 'checkout', '-qb', 'mine', 'origin/main')
    work.commit('mine', a='uno\n2\n3\n')
    said = trace(capsys)[1]
    assert said.startswith('fix: 1 commit not in main; the work up to %s is, as %s Fix (#1); also changes a (' % (work.second[:7], first[:7]))
    on_main(work, b='B\n')
    work.sh('git', 'merge', '-q', '--no-edit', 'origin/main')
    work.write('b', 'me\n')
    assert 'Fix (#1); also changes a, b (' in trace(capsys)[1]  # b conflicts with main, and mine is not committed
    work.commit('folder', **{'d/e': 'e\n'})
    for said in (trace(capsys)[1], trace(capsys, 'fix')[1]):
        assert 'Fix (#1); conflicts with you in b, d; also changes a (' in said
    work.sh('git', 'checkout', '-q', '--orphan', 'new')
    assert 'Fix (#1); also changes a, b (' in trace(capsys)[1] and 'fix: 1 commit not' in trace(capsys, 'fix')[1]


def test_my_own_branch_before_i_amended_it(work, capsys):
    work.sh('git', 'commit', '-q', '--amend', '-m', 'better')
    assert trace(capsys) == (0, 'no other branch changes the same files\n') and trace(capsys, 'origin/fix')[0] == 1
    work.sh('git', 'checkout', '-q', '--detach', 'origin/fix')
    work.commit('theirs', a='uno\n2\n3\n')
    work.sh('git', 'push', '-q', 'origin', 'HEAD:fix')
    work.sh('git', 'checkout', '-q', 'fix')
    assert trace(capsys)[1].startswith('fix: 3 commits not in main; conflicts with you in a (')


def test_a_merge_after_a_part_has_landed(work, capsys):
    on_main(work, 'Fix (#1)', squash='fix', c='c\n')
    work.sh('git', 'checkout', '-qb', 'other', 'origin/main')
    work.commit('other', a='uno\n2\n3\n', b='B\n')
    work.push('other')
    work.sh('git', 'checkout', '-q', 'fix')
    work.commit('more', b='bee\n', c='C\n')
    assert trace(capsys)[1].startswith('other: 1 commit not in main; conflicts with you in b (')  # my part of a is in main, c is main's
    work.sh('git', 'push', '-q', 'origin', ':other')
    work.sh('git', 'branch', '-q', '-D', 'other')
    work.sh('git', 'merge', '-q', '--no-edit', '-X', 'ours', 'origin/main')
    work.commit('X', a='X\n2\n3\n')
    work.push('fix')
    work.commit('Y', a='Y\n2\n3\n')
    assert 'conflicts' not in trace(capsys, 'origin/fix')[1] and trace(capsys)[0] == 0  # it is a part of mine
    work.push('fix')
    work.sh('git', 'reset', '-q', '--hard', 'HEAD~1')
    assert trace(capsys)[1].startswith('fix: 4 commits not in main; ')


def test_what_both_have_is_not_a_change_of_the_other(work, capsys):
    work.commit('theirs', c='c\n')
    work.push('fix', 'fix:refs/heads/next')
    work.sh('git', 'reset', '-q', '--hard', work.second)
    work.commit('ours', b='B\n')
    assert trace(capsys) == (0, 'no other branch changes the same files\n')  # `a` is in all three, by the same commits
    work.sh('git', 'push', '-q', 'origin', 'fix:on-top')
    work.sh('git', 'reset', '-q', '--hard', work.second)
    assert trace(capsys)[0] == 0  # they went on from my last commit, in other files
    work.sh('git', 'checkout', '-q', '--detach')
    work.commit('again', a='two\n')
    work.sh('git', 'push', '-q', 'origin', 'HEAD:on-top', '--force')
    work.sh('git', 'checkout', '-q', 'fix')
    assert trace(capsys)[1].startswith('on-top: 3 commits not in main; also changes a (')
    work.sh('git', 'push', '-q', 'origin', ':on-top')
    work.commit('ours', b='B\n')
    work.write('c', 'C\n')
    said = trace(capsys)[1]
    assert said.startswith('next: 3 commits not in main; also changes c (') and 'fix: ' not in said  # what I pushed and went back from
    (work.clone / 'c').unlink()
    on_main(work, 'Fix (#1)', squash='fix')
    work.sh('git', 'checkout', '-qb', 'last', 'origin/main')
    work.commit('last', a='uno\n2\n3\n')
    work.push('last')
    work.sh('git', 'checkout', '-q', 'fix')
    assert trace(capsys) == (0, 'no other branch changes the same files\n')  # my change of `a` is in main


def look(capsys, *args):
    status = mend.main(['look', *args])
    said = capsys.readouterr()
    return status, said.out + said.err


def test_nothing_is_wrong(work, capsys):
    assert look(capsys) == (0, '1 clone, nothing to mend\n')
    on_main(work, b='B\n')
    status, said = look(capsys)
    assert status == 1 and 'fix lacks 1 commit of origin/main -> ' in said and 'sync -C .' in said
    on_main(work, 'Fix (#1)', squash='fix')
    work.push(':fix')
    assert 'main has the work of fix, as ' in look(capsys)[1] and 'only here' not in look(capsys)[1]
    assert look(capsys, '-C', str(work.remote.parent / 'gh')) == (0, 'there is no clone here\n')
    work.sh('git', 'checkout', '-q', '--orphan', 'pages')
    assert look(capsys)[1].startswith('.: 2 files not committed -> ')
    work.commit('pages')
    work.push('pages')
    assert look(capsys) == (0, '1 clone, nothing to mend\n')


def test_a_damaged_disk(work, capsys, monkeypatch):
    for disk, errors in (('sda1', 0), ('sdb1', 3)):
        (work.tmp / disk).mkdir()
        (work.tmp / disk / 'errors_count').write_text('%d\n' % errors)
    monkeypatch.setattr(mend, 'DISKS', str(work.tmp / '*' / 'errors_count'))
    status, said = look(capsys)
    assert status == 1 and said.startswith('the disk sdb1 has errors, ') and said.count('\n') == 1


@pytest.mark.parametrize('how', [(), ('--offline',)])
def test_work_that_is_only_here(work, capsys, how):
    work.write('b', 'x')
    work.sh('git', 'stash', '-q')
    work.sh('git', 'checkout', '-qb', 'local')
    work.commit('local', c='c\n')
    work.sh('git', 'checkout', '-q', '--detach', 'main')
    work.commit('lost', d='d\n')
    work.write('b', 'y')
    work.write('new', 'n')
    (work.clone / '.git' / 'MERGE_HEAD').write_text(work.first + '\n')
    status, said = look(capsys, *how)
    assert status == 1
    for part in ('a merge is half done', '2 files not committed, 1 of them new', '--branch NAME', '1 change only in the stash',
                 '1 commit of local only here -> git -C . push -u origin local', '1 commit on no branch, and only here'):
        assert part in said
    work.sh('git', 'remote', 'remove', 'origin')
    assert 'no remote called origin' in look(capsys, *how)[1]


@pytest.fixture
def hub(work):
    """The remote as acme/old on GitHub"""
    with open(work.tmp / 'gitconfig', 'a') as f:
        f.write('[url "%s"]\ninsteadOf = https://github.com/acme/old\n[protocol "file"]\nallow = always\n' % work.remote)
    work.sh('git', 'remote', 'set-url', 'origin', 'https://github.com/acme/old')
    return work


def test_submodules_and_many_clones(hub, capsys):
    hub.sh('git', 'clone', '-q', '-b', 'main', str(hub.remote), str(hub.tmp / 'all' / 'app'), cwd=hub.tmp)
    app = hub.tmp / 'all' / 'app'
    hub.sh('git', 'submodule', '--quiet', 'add', 'https://github.com/acme/old', 'lib', cwd=app)
    hub.sh('git', 'commit', '-qm', 'lib', cwd=app)
    hub.sh('git', 'push', '-q', cwd=app)
    hub.sh('git', 'commit', '-q', '--allow-empty', '-m', 'inside', cwd=app / 'lib')
    hub.sh('git', 'clone', '-q', '-b', 'main', str(hub.remote), str(hub.tmp / 'all' / 'two'), cwd=hub.tmp)
    status, said = look(capsys, '-C', str(hub.tmp / 'all'))
    assert status == 1 and said.count('\n') == 3
    for part in ('submodule lib is not at the commit recorded', '1 commit of main only here',
                 'two: submodule lib is not downloaded -> '):
        assert part in said
    hub.sh('git', 'submodule', '--quiet', 'update', '--init', '--depth=1', cwd=hub.tmp / 'all' / 'two')
    assert 'two' not in look(capsys, '-C', str(hub.tmp / 'all'), '--offline')[1]
    status, said = sync(capsys, '-C', str(app), '-m', 'raise lib', '--branch', 'raise')
    assert status == 1 and 'not be found on any remote: lib' in said
