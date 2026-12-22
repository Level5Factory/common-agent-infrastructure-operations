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


def test_what_became_of_work(work, capsys):
    work.push('fix:open')
    by = on_main(work, 'Fix (#1)', squash='fix')[:7]
    on_main(work, a='uno\n2\n3\n')
    assert mend.main(['trace', 'fix', work.first, 'main~2']) == 0
    assert capsys.readouterr().out == 'fix: in main as %s Fix (#1)\n%s: in main as %s Fix (#1)\nmain~2: in main\n' % (by, work.first, by)
    work.sh('git', 'checkout', '-qb', 'more', 'fix')
    work.commit('more', c='c\n')
    work.push('more')
    assert mend.main(['trace', 'z*', 'b' * 40, 'y']) == 1
    assert 'knows z*, y.' in capsys.readouterr().err
    work.sh('git', 'update-ref', 'refs/pull/7/head', by, cwd=work.remote)
    assert mend.main(['trace', 'm*', 'pull/*/head']) == 1
    said = capsys.readouterr().out
    assert 'pull/7/head: in main\n' in said and 'more: 1 commit not in main; the work up to %s is, as %s' % (work.second[:7], by) in said


def test_what_others_and_you_did_since(work, capsys):
    by = on_main(work, 'Fix (#1)', squash='fix')[:7]
    other = work.tmp / 'other'
    work.sh('git', 'clone', '-q', '-b', 'fix', str(work.remote), str(other), cwd=work.tmp)
    (other / 'c').write_text('c')
    for command in (['add', 'c'], ['commit', '-qm', 'c'], ['push', '-q', 'origin', 'fix', 'fix:unseen']):
        work.sh('git', *command, cwd=other)
    assert mend.main(['trace', '-C', str(work.clone), 'fix', 'unseen']) == 1
    assert capsys.readouterr().out.count(': 1 commit not in main; the work up to %s is, as %s Fix (#1) (' % (work.second[:7], by)) == 2
    work.sh('git', 'push', '-q', '--force', 'origin', work.second + ':fix')
    work.commit('not pushed', d='d')
    assert mend.main(['trace', 'fix']) == 1
    said = capsys.readouterr().out
    assert 'fix: in main as %s' % by in said and 'fix here: 1 commit not in main' in said
    work.sh('git', 'reset', '-q', '--hard', work.second)
    work.sh('git', 'merge', '-q', '--no-edit', 'origin/main')
    work.commit('more', d='d')
    assert mend.main(['trace', 'HEAD~1', 'HEAD', '--onto', 'main']) == 1
    said = capsys.readouterr().out
    assert 'HEAD~1: in main as %s' % by in said and 'HEAD: 1 commit not in main; the work up to' in said


def test_a_passing_fault_of_the_network(monkeypatch):
    clone, pauses, status = mend.Clone(), [], [0, 128, 128]
    monkeypatch.setattr(mend.time, 'sleep', pauses.append)
    monkeypatch.setattr(clone, 'git', lambda *args, ok: mend.subprocess.CompletedProcess(args, status.pop(), '', 'error: 502'))
    assert clone.online('fetch').returncode == 0 and pauses == [2, 4]
