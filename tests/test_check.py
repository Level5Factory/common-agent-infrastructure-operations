import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tarfile

import pytest
from conftest import load

ck = load('actions/check/check.py')
FLOW = '.github/workflows/a.yml'


@pytest.fixture
def check(box, monkeypatch, capfd):
    """Commit some files and run a kind of check on them, with the installing left out.  Returns its exit status and output."""
    real, installed = subprocess.run, []

    def run(command, **settings):
        if command[1:4] == ['-m', 'pip', 'install']:
            installed.append(command[6:])
            return None
        return real(command, **settings)
    monkeypatch.setattr(ck.subprocess, 'run', run)

    def attempt(kind, **files):
        box.commit(**files)
        monkeypatch.setattr(sys, 'argv', ['check.py', kind])
        with pytest.raises(SystemExit) as end:
            ck.main()
        out = capfd.readouterr()
        return end.value.code, out.out + out.err + str(end.value.code)
    attempt.installed, attempt.box = installed, box
    return attempt


@pytest.mark.parametrize('name, good, bad', [
    ('a.py', 'x = 1\n', 'x = (\n'), ('a.json', '{}', '{,}'), ('a.toml', 'a = 1\n', 'a = \n'), ('a.yml', 'a: !own [1]\n---\nb: 2\n', 'a: [1\n')])
def test_a_file_that_cannot_be_read_fails_the_build(check, name, good, bad):
    assert check('build', **{name: good})[0] == 0
    status, said = check('build', **{name: bad})
    assert status and name in said


def test_a_package_is_built_only_where_there_is_one():
    assert ck.build([]) == []


def test_a_project_becomes_a_package(box):
    box.commit(**{'pyproject.toml': '[build-system]\nrequires = []\n'})
    (command,) = ck.build(['pyproject.toml'])
    assert command[2:4] == ['pip', 'wheel']


def test_tests_run_and_a_failure_counts(check):
    assert check('tests', **{'a.py': 'x = 1\n', 'test_a.py': 'import a\n\n\ndef test():\n    assert a.x == 1\n'})[0] == 0
    assert check('tests', **{'a.py': 'x = 22\n'})[0] == 1


def test_code_without_a_test_fails_and_text_does_not(check):
    assert check('tests', **{'README.md': 'Hello.\n'}) == (0, 'There is nothing here for this check.\n0')
    status, said = check('tests', **{'run.sh': 'true\n'})
    assert status and 'run.sh' in said


def test_types_and_tests_get_what_they_need_and_the_others_do_not(check, monkeypatch):
    monkeypatch.setenv('CHECK_INSTALL', '\n-e ".[test]"\nother\n')
    check('types', **{'README.md': 'Hello.\n'})
    check('security')
    assert check.installed == [[*ck.TOOLS['types'], '-e', '.[test]', 'other'], ck.TOOLS['security']]


def test_what_is_to_be_skipped_is_and_so_are_links_and_what_git_does_not_track(box):
    box.commit(**{'a.py': '', 'old/b.py': ''})
    (box.clone / 'link.py').symlink_to('a.py')
    box.sh('git', 'add', 'link.py')
    box.write('new.py', '')
    assert ck.tracked(['old/*']) == ['a.py']


def test_each_tool_gets_the_files_that_it_reads():
    files = ['a.py', FLOW, 'docs/' + FLOW, 'actions/x/action.yml', 'b.md']
    (mypy,), (ruff, actionlint), (bandit, zizmor) = ck.types(files), ck.lint(files), ck.security(files)
    assert [c[-1] for c in (mypy, ruff, bandit)] == ['a.py'] * 3
    assert actionlint[-2:] == ['-pyflakes=', FLOW] and zizmor[-2:] == [FLOW, 'actions/x/action.yml']
    assert ck.types(['b.md']) == ck.lint(['b.md']) == ck.security(['b.md']) == []


def test_a_workflow_of_the_same_owner_may_be_named_by_branch(box, monkeypatch):
    monkeypatch.setenv('GITHUB_REPOSITORY_OWNER', 'example')
    ((*_, config, _),) = ck.security([FLOW])
    with open(config, encoding='utf-8') as f:
        assert json.load(f)['rules']['unpinned-uses']['config']['policies'] == {'example/*': 'ref-pin', '*': 'hash-pin'}
    box.write('.github/zizmor.yml', 'rules: {}\n')
    assert '--config' not in ck.security([FLOW])[0]


def test_the_rules_that_a_repository_selects_come_before_ours(box):
    box.write('pyproject.toml', '[tool.ruff]\nline-length = 90\n')
    assert '--select' in ck.lint(['a.py', 'pyproject.toml'])[0]
    box.write('pyproject.toml', '[tool.ruff.lint]\nselect = ["ALL"]\n')
    assert '--select' not in ck.lint(['a.py', 'pyproject.toml'])[0]


def test_secrets_are_looked_for_in_the_whole_history_or_not_at_all(box, monkeypatch):
    box.commit()
    box.commit()
    box.push()
    folders = []
    monkeypatch.setattr(ck, 'gitleaks', folders.append)
    assert [c[:3] for c in ck.secrets([])] == [[folders[0] + '/gitleaks', 'git', '--log-opts=HEAD'], [folders[0] + '/gitleaks', 'dir', '--no-banner']]
    box.sh('git', 'clone', '-q', '--depth', '1', 'file://%s' % box.remote, str(box.tmp / 'shallow'))
    monkeypatch.chdir(box.tmp / 'shallow')
    with pytest.raises(SystemExit, match='fetch-depth: 0'):
        ck.secrets([])


def test_a_scanner_that_is_not_the_expected_file_does_not_run(tmp_path, monkeypatch):
    (tmp_path / 'gitleaks').write_text('the scanner')
    with tarfile.open(tmp_path / 'released', 'w:gz') as t:
        t.add(tmp_path / 'gitleaks', 'gitleaks')
    digest = hashlib.sha256((tmp_path / 'released').read_bytes()).hexdigest()
    asked = []
    monkeypatch.setattr(ck.subprocess, 'run', lambda command, check: (
        asked.append(command[-1]), shutil.copy(tmp_path / 'released', command[command.index('-o') + 1])))
    here, folder = (platform.system(), platform.machine()), tmp_path / 'folder'
    folder.mkdir()
    monkeypatch.setattr(ck, 'GITLEAKS_FILES', {here: ('name', '0' * 64)})
    with pytest.raises(SystemExit, match='not the file that is expected'):
        ck.gitleaks(str(folder))
    assert not (folder / 'gitleaks').exists()
    monkeypatch.setattr(ck, 'GITLEAKS_FILES', {here: ('name', digest)})
    ck.gitleaks(str(folder))
    assert (folder / 'gitleaks').read_text() == 'the scanner'
    assert set(asked) == {'https://github.com/gitleaks/gitleaks/releases/download/v%s/gitleaks_%s_name.tar.gz' % (ck.GITLEAKS, ck.GITLEAKS)}


def test_a_machine_without_a_file_builds_the_scanner(monkeypatch):
    ran = []
    monkeypatch.setattr(ck, 'GITLEAKS_FILES', {})
    monkeypatch.setattr(ck.subprocess, 'run', lambda command, check: ran.append(command))
    ck.gitleaks('here')
    assert [c[:4] for c in ran] == [['env', 'GOBIN=here', 'go', 'install']]


def test_all_kinds_run_one_after_the_other_and_each_failure_is_named(monkeypatch, capsys):
    ran = []

    def run(command, **settings):
        ran.append(command[-1])
        return subprocess.CompletedProcess(command, command[-1] in failing)
    monkeypatch.setattr(ck.subprocess, 'run', run)
    monkeypatch.setattr(sys, 'argv', ['check.py', 'all'])
    failing = ['lint', 'tests']
    with pytest.raises(SystemExit, match='These kinds failed: lint, tests.'):
        ck.main()
    assert ran == ['secrets', 'security', 'lint', 'docs', 'copies', 'build', 'types', 'tests']  # nothing from the repository runs before a scan
    failing = []
    with pytest.raises(SystemExit) as end:
        ck.main()
    assert end.value.code == 0 and 'All kinds passed' in capsys.readouterr().out


def test_one_failure_is_enough_and_the_rest_still_runs(check, monkeypatch):
    monkeypatch.setitem(ck.KINDS, 'lint', lambda files: [['false'], ['echo', 'still here']])
    assert check('lint', **{'README.md': 'Hello.\n'}) == (1, 'still here\n1')


INDEX = '---\nokf_version: "0.3"\n---\n\n# Pages\n'


def test_shared_files_are_compared_where_there_are_settings_for_it(box, check):
    source = box.sh('git', 'rev-parse', '--show-toplevel')
    commit = box.commit(**{'a.txt': 'same\n'})
    settings = '[shared]\nfrom = "%s"\ncommit = "%s"\nfiles = ["a.txt -> b.txt"]\n' % (source, commit)
    assert check('copies')[0] == 0
    assert check('copies', **{'copies.toml': settings, 'b.txt': 'same\n'})[0] == 0
    assert check('copies', **{'b.txt': 'other\n'})[0] == 1


def test_documentation_is_checked_by_the_format_that_it_says_it_has(box, monkeypatch):
    monkeypatch.setattr(ck, 'fetch', lambda name: name)
    box.commit(**{'docs/index.md': '# Only a list\n', 'README.md': '---\nokf_version: "0.3"\n---\n'})
    assert ck.docs(ck.tracked([])) == []
    box.commit(**{'guide/index.md': INDEX, 'wiki/index.md': INDEX, 'wiki/manifest.ai-xf.yaml': 'ai-xf: "0.6"\nname: a\nconformance: 1\n',
                  'lone/manifest.ai-xf.yaml': 'ai-xf: "0.6"\nname: b\n'})
    assert [c[1:] for c in ck.docs(ck.tracked([]))] == [
        ['okf', 'guide'], ['okf', 'wiki'], ['okf', 'lone'],
        ['ai-xf', 'lone', '--level', '2'], ['ai-xf', 'wiki', '--level', '1']]


@pytest.mark.parametrize('manifest', ['conformance: 7\n', 'conformance: full\n', '- a\n', 'a: [\n'])
def test_a_manifest_without_a_level_that_exists_fails(box, monkeypatch, manifest):
    monkeypatch.setattr(ck, 'fetch', lambda name: 'tool')
    box.commit(**{'manifest.ai-xf.yaml': manifest})
    with pytest.raises(SystemExit, match='manifest.ai-xf.yaml'):
        ck.docs(['manifest.ai-xf.yaml'])


def test_a_validator_that_is_not_the_one_we_know_does_not_run(monkeypatch, tmp_path):
    def curl(command, check):
        assert check and command[-1] == 'https://raw.githubusercontent.com/a/b/tool.py'
        with open(command[command.index('-o') + 1], 'w', encoding='utf-8') as f:
            f.write('print()')
    file = tmp_path / 'formats.toml'
    file.write_text(''.join('[%s]\nvalidator = "a/b/tool.py"\nsha256 = "%s"\n' % (name, hashlib.sha256(text).hexdigest())
                            for name, text in (('good', b'print()'), ('bad', b'other'))))
    monkeypatch.setattr(ck, 'FORMATS', str(file))
    monkeypatch.setattr(ck.subprocess, 'run', curl)
    assert ck.fetch('good').endswith('/tool.py')
    with pytest.raises(SystemExit, match='not the file'):
        ck.fetch('bad')
