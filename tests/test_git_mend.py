import pytest
from conftest import load

mend = load('tools/git_mend.py')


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


def test_work_that_was_taken_back_after_it_was_merged(work, capsys):
    on_main(work, 'Fix (#1)', squash='fix')
    work.sh('git', 'revert', '--no-edit', work.second, work.first)  # a plain merge would not notice that main lacks this
    assert 'HEAD: 2 commits not in main; the work up to %s is, as ' % work.second[:7] in trace(capsys, 'HEAD')[1]
    by = on_main(work, 'Back', a='1\n2\n3\n')[:7]
    assert trace(capsys, 'HEAD') == (0, 'HEAD: in main, as %s Back\n' % by)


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
