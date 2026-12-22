import pytest
from conftest import load

mend = load('tools/git_mend.py')


def squash(box, branch, title):
    """Merge a branch into main on the remote as one new commit, the way GitHub does."""
    here = box.sh('git', 'branch', '--show-current')
    box.sh('git', 'checkout', '-q', '-B', 'main', 'origin/main')
    box.sh('git', 'merge', '-q', '--squash', branch)
    commit = box.commit(title)
    box.push('main')
    box.sh('git', 'checkout', '-q', here)
    return commit


def on_main(box, title='other', **files):
    here = box.sh('git', 'branch', '--show-current')
    box.sh('git', 'checkout', '-q', '-B', 'main', 'origin/main')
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


def test_what_became_of_work(work, capsys):
    work.push('fix:open')
    by = squash(work, 'fix', 'Fix (#1)')[:7]
    on_main(work, a='uno\n2\n3\n')
    assert mend.main(['trace', 'fix', work.second, 'main~2']) == 0
    assert capsys.readouterr().out == 'fix: in main as %s Fix (#1)\n%s: in main as %s Fix (#1)\nmain~2: in main\n' % (by, work.second, by)
    work.sh('git', 'checkout', '-qb', 'more', 'fix')
    work.commit('more', c='c\n')
    work.push('more')
    assert mend.main(['trace', 'z*', 'b' * 40, 'y']) == 1
    assert 'knows z*, y.' in capsys.readouterr().err
    work.sh('git', 'update-ref', 'refs/pull/7/head', by, cwd=work.remote)
    assert mend.main(['trace', 'm*', 'pull/*/head']) == 1
    said = capsys.readouterr().out
    assert 'pull/7/head: in main\n' in said and 'more: 1 commit not in main; the work up to %s is, as %s' % (work.second[:7], by) in said


def test_who_else_changes_the_same_files(work, capsys):
    work.sh('git', 'checkout', '-qb', 'mine', 'origin/main')
    assert mend.main(['trace']) == 0
    work.write('a', 'eins\n2\n3\n')  # not committed yet
    assert mend.main(['trace']) == 1
    assert 'fix: 2 commits not in main; also changes a (' in capsys.readouterr().out
    work.commit('mine')
    assert mend.main(['trace']) == 1
    assert 'fix: 2 commits not in main; conflicts with you in a (' in capsys.readouterr().out
