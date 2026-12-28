"""examples/stages.sh, the driver of a long run that can be resumed (docs/long-run.md): it skips what passed on the same
code, runs a failed stage again, stops at a `!` stage, refuses a bad file before any stage runs, and lets no stage read
the list.  Each test runs it in a small git repository of its own."""
import os
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVER = os.path.join(ROOT, 'examples', 'stages.sh')


def git(*args, cwd):
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    git('init', '-q', cwd=tmp_path)
    (tmp_path / '.gitignore').write_text('run-state/\nstages.txt\nmarks/\n')
    git('add', '.gitignore', cwd=tmp_path)
    git('-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'one', cwd=tmp_path)
    (tmp_path / 'marks').mkdir()
    return tmp_path


def run(repo, text):
    (repo / 'stages.txt').write_text(text)
    done = subprocess.run(['bash', DRIVER, 'stages.txt'], cwd=repo, capture_output=True, text=True,
                          env={'PATH': os.environ['PATH'], 'HOME': str(repo)})
    return done.returncode, done.stdout + done.stderr


def ran(repo):
    return sorted(p.name for p in (repo / 'marks').iterdir())


def test_a_second_run_skips_what_passed_and_runs_the_failed_stage_again(repo):
    text = 'a: touch marks/a\nb: touch marks/b; test -f ok\nc: touch marks/c\n'
    assert run(repo, text)[0] == 1 and ran(repo) == ['a', 'b', 'c']
    for p in (repo / 'marks').iterdir():
        p.unlink()
    (repo / 'ok').write_text('')
    status, said = run(repo, text)
    assert status == 0 and ran(repo) == ['b'] and 'a: passed before, skipped' in said and 'c: passed before' in said


def test_a_stage_with_a_bang_stops_the_run(repo):
    assert run(repo, '!a: false\nb: touch marks/b\n')[0] == 1 and ran(repo) == []
    assert 'STOP after a' in (repo / 'run-state' / 'run.log').read_text()


def test_a_stage_keeps_its_state_in_its_own_folder(repo):
    assert run(repo, 'a: echo kept > "$STAGE_STATE/x"\n')[0] == 0
    assert (repo / 'run-state' / 'a' / 'x').read_text() == 'kept\n'


def test_new_code_runs_every_stage_again(repo):
    assert run(repo, 'a: touch marks/a\n')[0] == 0
    (repo / 'marks' / 'a').unlink()
    (repo / 'f').write_text('new')
    git('add', 'f', cwd=repo)
    git('-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'two', cwd=repo)
    assert run(repo, 'a: touch marks/a\n')[0] == 0 and ran(repo) == ['a']


def test_no_stage_reads_the_list(repo):
    assert run(repo, 'a: cat > /dev/null; touch marks/a\nb: touch marks/b\n')[0] == 0 and ran(repo) == ['a', 'b']


@pytest.mark.parametrize('text', ['a touch marks/a\n', '..: true\n', 'run.log: true\n', 'a b: true\n', 'a:\n',
                                  'a: true\na: true\n', 'z: touch marks/z\n!: true\n'])
def test_a_bad_file_is_refused_before_any_stage_runs(repo, text):
    status, said = run(repo, text)
    assert status == 2 and ran(repo) == [] and 'stages.sh:' in said


def test_changes_to_tracked_files_are_refused(repo):
    (repo / '.gitignore').write_text('changed\n')
    assert run(repo, 'a: touch marks/a\n')[0] == 2 and ran(repo) == []
