"""tools/session_checks.py on small repositories made here.  Each fault is planted in one that passes without it.  The tools are stood
in for, except in the tests that need ruff, mypy and bandit: those run where they are installed beside this Python."""
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys

import pytest
from conftest import load

sc = load('tools/session_checks.py')
REAL = {name: getattr(sc, name) for name in ('ruff', 'mypy', 'bandit', 'zizmor', 'leaks', 'tools', 'project')}
ALL = ['secrets', 'lint', 'types', 'security', 'build', 'tests']
OK = '''build = ["true"]
tests = ["true"]
[[python]]
paths = ["src"]
'''
PYTEST = '%s -m pytest -q -p no:cacheprovider' % shlex.quote(sys.executable)
IGNORE, LOOK_AWAY, CHECKING = 'type' + ': ignore', 'no_type' + '_check', 'TYPE_' + 'CHECKING'    # apart, because the checks read this too


def git(*args):
    who = ['-c', 'user.name=t', '-c', 'user.email=t@example.invalid']
    return subprocess.run(['git', *who, *args], capture_output=True, text=True, check=True).stdout


def write(files):
    for name, text in files.items():
        path = pathlib.Path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def commit(files=()):
    write(dict(files))
    git('add', '-A')
    git('commit', '-q', '--allow-empty', '-m', 'work')


def base(files=()):
    """These files are in the base too."""
    commit(files)
    git('branch', '-f', 'main')


def word(name):
    """A stand-in for a tool, which finds each line with `NAME!`."""
    return lambda folder, files, rules=(): [(f, 'X1', 'it is bad', n, n) for f in files
                                            for n, line in enumerate(sc.text_of(folder, f), 1) if name + '!' in line]


@pytest.fixture
def small(tmp_path, monkeypatch):
    root = tmp_path / 'shop'
    root.mkdir()
    monkeypatch.chdir(root)
    git('init', '-q', '-b', 'work')
    base({sc.SETTINGS: OK, 'src/a.py': 'x = 1\n'})
    for name in ('ruff', 'mypy', 'bandit'):
        monkeypatch.setattr(sc, name, word(name))
    monkeypatch.setattr(sc, 'zizmor', lambda tree, files, own: [
        ((f, 'Z1', 'it is unsafe', (line,)), n) for f in files for n, line in enumerate(sc.text_of(tree, f), 1) if 'zizmor!' in line])
    monkeypatch.setattr(sc, 'leaks', lambda found: [
        (path, 'key', one, 1) for path, blob in sorted(found)
        for one in re.findall(r'key=(\w+)', git('cat-file', 'blob', blob) if blob else pathlib.Path(path).read_text())])
    monkeypatch.setattr(sc, 'tools', lambda: os.path.dirname(sys.executable))
    monkeypatch.setattr(sc, 'project', lambda folder, settings: os.path.dirname(sys.executable))
    return root


def failed(capsys, *args, ref='main'):
    """The kinds that failed, in a run that came as far as the kinds."""
    status = sc.main(['--base', ref, *args])
    out = capsys.readouterr().out
    last = out.splitlines()[-1]
    assert re.fullmatch(r'session-checks: %s head=[0-9a-f]{40}(\+files)? base=[0-9a-f]{40}' % ('fail' if status else 'pass'), last), out
    kinds = re.findall(r'^(\w+): FAILED$', out, re.M)
    assert status == int(bool(kinds)) and len(re.findall(r'^\w+: passed$', out, re.M)) == 6 - len(kinds), out
    assert git('worktree', 'list').count('\n') == 1
    return kinds, out


def test_all_six_pass_on_one_commit_and_on_the_files_as_they_are(small, tmp_path, capsys):
    commit({'src/b.py': 'y = 2\n'})
    head, report = git('rev-parse', 'HEAD').strip(), tmp_path / 'report.txt'
    write({'src/c.py': 'z = 3  # ruff!\n'})                                     # not in the commit
    kinds, out = failed(capsys, '--commit', 'HEAD', '--report', str(report))
    assert not kinds and out == report.read_text() and os.getcwd() == str(small)
    assert out.endswith('session-checks: pass head=%s base=%s\n' % (head, git('rev-parse', 'main').strip()))
    kinds, out = failed(capsys)
    assert kinds == ['lint'] and 'src/c.py:1: X1' in out and 'head=%s+files' % head in out


@pytest.mark.parametrize('name, kind', [('ruff', 'lint'), ('mypy', 'types'), ('bandit', 'security')])
def test_only_a_new_finding_fails(small, capsys, name, kind):
    commit({'src/a.py': 'x = 1  # %s!\n' % name})
    assert failed(capsys)[0] == [kind]
    git('branch', '-f', 'main')
    commit({'src/a.py': 'y = 2\nx = 1  # %s!\n' % name})                        # an old one, which moved
    assert not failed(capsys)[0]
    git('mv', 'src/a.py', 'src/b.py')                                            # and its file with it
    commit()
    assert not failed(capsys)[0]
    commit({'src/b.py': 'y = 2\nx = 1  # %s!\nx = 1  # %s!\n' % (name, name)})  # the same again is another one
    assert failed(capsys)[0] == [kind]


@pytest.mark.parametrize('was, now, kinds', [
    ('build = ["true"]', 'build = ["false"]', ['build']), ('tests = ["true"]', 'tests = ["true", "false"]', ['tests']),
    ('build = ["true"]', 'build = ["no-such-program"]', ['build']),
    ('build = ["true"]', '', ['build']), ('tests = ["true"]', 'tests = []', ['tests']),
    ('[[python]]\npaths = ["src"]\n', '', ['lint', 'types', 'security']),
    ('[[python]]\npaths = ["src"]\n', 'lint = ["true"]\ntypes = ["false"]\nsecurity = ["true"]', ['types'])])
def test_a_kind_that_fails_or_is_missing_does_not_pass(small, capsys, was, now, kinds):
    base({sc.SETTINGS: OK.replace(was, now)})
    assert failed(capsys)[0] == kinds


def test_the_settings_are_those_of_the_base(small, capsys):
    base({sc.SETTINGS: OK.replace('"true"', '"false"', 1)})
    commit({sc.SETTINGS: OK})
    kinds, out = failed(capsys, '--commit', 'HEAD')
    assert kinds == ['build'] and 'of the base' in out
    git('rm', '-q', sc.SETTINGS)
    commit()
    assert sc.main(['--base', 'main']) == 2 and 'takes .github/session-checks.toml away' in capsys.readouterr().out
    git('branch', '-f', 'main')
    assert sc.main(['--base', 'main']) == 2 and 'There is no .github/session-checks.toml' in capsys.readouterr().out
    commit({sc.SETTINGS: OK})
    kinds, out = failed(capsys)
    assert not kinds and 'of the change itself' in out


@pytest.mark.parametrize('text', [
    'skip = 1', 'skips = "1"', 'skips = true', 'skips = -1', 'build = "make"', 'build = [1]', 'python = ["src"]', '[[python]]\nfolders = "a"',
    'text = true\nbuild = ["true"]', 'text = 1', 'build = [', '[[beside]]\nat = "../a"', '[[beside]]\nrepository = "a/b"\nat = "../../b"',
    '[[beside]]\nrepository = "a/b"\nat = "/b"', '[[beside]]\nrepository = "a/b"\nat = "../b"\nref = "--upload-pack=x"'])
def test_settings_that_cannot_be_used_are_refused(small, capsys, text):
    commit({sc.SETTINGS: text + '\n'})                                           # also where the base's count this time
    assert sc.main(['--base', 'main']) == 2
    assert capsys.readouterr().out.splitlines()[-1].startswith('session-checks: fail head=')


@pytest.mark.parametrize('body, options, skips, passes', [
    ('assert 1', '', 0, True), ('pytest.skip()', '', 0, False), ('pytest.xfail()', '', 1, True), ('pytest.skip()', '-qq --color=yes', 0, False),
    ('atexit.register(print, "9 passed in 1s"); pytest.skip()', '', 0, False), ('os._exit(0)', '', 0, False),
    ('pytest.skip()', '--junitxml=mine.xml', 0, False), ('assert 1', '--junitxml=mine.xml', 0, True)])
def test_a_test_that_did_not_run_is_no_pass(small, capsys, body, options, skips, passes):
    base({sc.SETTINGS: 'skips = %d\n' % skips + OK.replace('tests = ["true"]', 'tests = ' + json.dumps(['%s %s src' % (PYTEST, options)])),
          'src/test_a.py': 'import atexit, os, pytest\ndef test_a():\n    %s\n' % body})
    assert failed(capsys)[0] == ([] if passes else ['tests'])


@pytest.mark.parametrize('settings, passes', [('skips = 5\n', False), ('skips = 1\nskipped_files = ["src/test_a.py"]\n', True)])
def test_a_file_that_is_skipped_as_a_whole_is_named(small, capsys, settings, passes):
    base({sc.SETTINGS: settings + OK.replace('tests = ["true"]', 'tests = ' + json.dumps([PYTEST + ' src'])),
          'src/test_a.py': 'import pytest\npytest.importorskip("no_such_module")\ndef test_a():\n    pass\n',
          'src/test_b.py': 'def test_b():\n    pass\n'})
    kinds, out = failed(capsys)
    assert kinds == ([] if passes else ['tests']) and ('every test of src.test_a' in out) != passes


@pytest.mark.parametrize('command', ['pytest -q src', "sh -c 'python3 -mpytest src'", 'py.test src'])
def test_pytest_is_written_so_that_its_skips_are_counted(small, capsys, command):
    base({sc.SETTINGS: OK.replace('tests = ["true"]', 'tests = ["%s"]' % command)})
    kinds, out = failed(capsys)
    assert kinds == ['tests'] and 'Write it as `python3 -m pytest`' in out


def test_a_secret_is_found_in_a_commit_that_a_later_one_undoes(small, capsys):
    base({'src/a.py': 'x = 1  # key=old\n'})
    commit({'src/a.py': 'y = 2\nx = 1  # key=old\n'})                           # it was there
    assert not failed(capsys)[0]
    commit({'src/b.py': 'z = 3  # key=new\n'})
    commit({'src/b.py': 'z = 3\n'})
    kinds, out = failed(capsys, '--commit', 'HEAD')
    assert kinds == ['secrets'] and 'src/b.py:1: key' in out
    base({sc.SETTINGS: 'not_secrets = ["docs/*:key"]\n' + OK})
    write({'docs/a.md': 'key=sample\n'})
    assert not failed(capsys)[0]
    write({'src/a.md': 'key=sample\n'})                                          # not committed yet
    assert failed(capsys)[0] == ['secrets']


def test_a_commit_without_all_of_the_base_or_its_history_does_not_pass(small, tmp_path, monkeypatch, capsys):
    git('checkout', '-q', '-b', 'other')
    commit({'notes.md': 'y\n'})
    git('checkout', '-q', 'work')
    assert sc.main(['--base', 'other']) == 1 and 'does not hold all of the base' in capsys.readouterr().out
    git('merge', '-q', '--no-ff', '-m', 'merge', 'other')
    commit({'notes.md': 'z\n'})
    git('clone', '-q', '--depth', '2', '--no-single-branch', 'file://' + str(small), str(tmp_path / 'cut'))
    monkeypatch.chdir(tmp_path / 'cut')
    assert sc.main(['--base', 'origin/main']) == 1 and 'lacks commits' in capsys.readouterr().out


@pytest.mark.parametrize('name, text, passes', [
    ('src/b.py', 'y = 2\n', True), ('notes.txt', 'y\n', True), ('LICENSE-MIT', 'y\n', True), ('run.sh', 'echo 1\n', True), ('run.sh', 'if then\n', False),
    ('new/b.py', 'y = 2\n', False), ('srcs/b.py', 'y = 2\n', False), ('web/b.js', 'x\n', False), ('b.unheard', 'x\n', False),
    ('tool', '#!/usr/bin/env python3\n', False), ('tool', '#!/bin/sh\nif then\n', False), ('notes.txt', '#!/usr/bin/env python3\n', False),
    ('assets/b.js', 'x\n', True)])
def test_a_changed_file_that_no_check_reads_does_not_pass(small, capsys, name, text, passes):
    base({sc.SETTINGS: 'vouched = ["assets/*"]\n' + OK})
    commit({name: text})
    assert failed(capsys)[0] == ([] if passes else ['lint'])


@pytest.mark.parametrize('name, looks', [('notes.md', False), ('src/b.py', True), ('mypy.ini', True), (None, True)])
def test_the_python_is_read_again_unless_only_text_changed(small, capsys, monkeypatch, name, looks):
    read = []
    monkeypatch.setattr(sc, 'mypy', lambda *_: read.append(1) or [])
    if name:
        commit({name: 'y = 2\n'})
    else:
        git('rm', '-q', 'src/a.py')                                              # what is gone counts as well
        commit()
    assert not failed(capsys)[0] and bool(read) == looks


def test_a_link_with_the_name_of_code_is_read_when_its_text_changes(small, capsys):
    os.symlink('../link.txt', 'src/link.py')
    base({'link.txt': 'y = 2\n'})
    commit({'link.txt': 'y = 2  # mypy!\n'})
    assert failed(capsys)[0] == ['types']


def test_scripts_that_stand_apart_are_read_one_by_one_and_only_the_changed(small, monkeypatch, capsys):
    read = []
    base({sc.SETTINGS: OK + 'apart = true\n'})
    commit({'src/b.py': 'y = 2\n', 'src/c.py': 'z = 3\n'})
    monkeypatch.setattr(sc, 'mypy', lambda folder, files, rules=(): read.append(files) or [])
    assert not failed(capsys)[0] and read == [['src/b.py'], ['src/c.py']]


def test_a_base_that_cannot_be_read_can_be_repaired(small, monkeypatch, capsys):
    def picky(folder, files, rules=()):
        if any('broken' in line for f in files for line in sc.text_of(folder, f)):
            raise sc.Failed('it ended with 2')
        return word('mypy')(folder, files)
    monkeypatch.setattr(sc, 'mypy', picky)
    base({'src/a.py': 'broken\n'})
    commit({'src/a.py': 'x = 1\n'})
    assert not failed(capsys)[0]
    commit({'src/b.py': 'broken\n'})
    assert failed(capsys)[0] == ['types']


def test_workflows_are_searched_also_where_nothing_else_changed(small, capsys):
    flow = '.github/workflows/ci.yml'
    base({flow: 'on: push\n# zizmor! an old one\n'})
    commit({flow: 'on: push\nname: ci\n# zizmor! an old one\n'})
    assert not failed(capsys)[0]
    git('mv', flow, '.github/workflows/checks.yml')
    commit()
    assert not failed(capsys)[0]
    commit({'action.yml': '# zizmor! a new one\n'})
    kinds, out = failed(capsys)
    assert kinds == ['security'] and 'action.yml:1: Z1 it is unsafe' in out


def test_zizmor_gets_the_rules_from_here_and_no_others(tmp_path, monkeypatch):
    seen = []

    def stand_in(name, *args, **_):
        with open(args[args.index('--config') + 1], encoding='utf-8') as f:
            seen.append((args, json.load(f)['rules']['unpinned-uses']['config']['policies']))
        place = {'symbolic': {'kind': 'Primary', 'key': {'Local': {'verbatim_path': './a/action.yml'}}},
                 'concrete': {'feature': 'uses: x/y@v1', 'location': {'start_point': {'row': 6}}}}
        return json.dumps([{'ident': 'unpinned-uses', 'desc': 'not pinned', 'locations': [place]}])
    monkeypatch.setattr(sc, 'tool', stand_in)
    assert REAL['zizmor'](str(tmp_path), ['a/action.yml'], ['your-org']) == [(('a/action.yml', 'unpinned-uses', 'not pinned', ('uses: x/y@v1',)), 7)]
    assert '--no-ignores' in seen[0][0] and seen[0][1] == {'your-org/*': 'ref-pin', '*': 'hash-pin'}


def test_gitleaks_reads_each_version_and_no_settings_of_the_change(small, monkeypatch):
    commit({'src/b.py': 'token\n'})

    def stand_in(name, *args, **_):
        assert name == 'gitleaks' and '--ignore-gitleaks-allow' in args and not os.path.exists(os.path.join(args[1], '.gitleaks.toml'))
        found = [{'File': os.path.join(at, f), 'RuleID': 'r', 'Secret': pathlib.Path(at, f).read_text(), 'StartLine': 1}
                 for at, _, files in os.walk(args[1]) for f in files]
        pathlib.Path(args[args.index('--report-path') + 1]).write_text(json.dumps(found))
    monkeypatch.setattr(sc, 'tool', stand_in)
    write({'src/b.py': 'another\n'})
    got = REAL['leaks']({('src/b.py', git('rev-parse', 'HEAD:src/b.py').strip()), ('src/b.py', '')})
    assert [f[:2] for f in got] == [('src/b.py', 'r')] * 2 and got[0][2] != got[1][2] and 'token' not in str(got)


def test_no_secret_reaches_the_programs_of_a_change(monkeypatch):
    names = {'GH_TOKEN': 0, 'MYSQL_PWD': 0, 'AWS_SECRET_ACCESS_KEY': 0, 'DB_PASSWORD': 0, 'NPM_CREDS': 0, 'API_KEY_PROD': 0, 'DBPASS': 0,
             'CHAT_WEBHOOK_URL': 0, 'GITLEAKS_CONFIG': 0, 'GIT_ASKPASS': 1, 'SSH_AUTH_SOCK': 1, 'GIT_AUTHOR_NAME': 1, 'GIT_CONFIG_KEY_7': 1, 'OLDPWD': 1}
    for name in names:
        monkeypatch.setenv(name, 'x')
    look = 'import os; assert {n: int(n in os.environ) for n in %r} == %r' % (list(names), names)
    sc.commands({'tests': [shlex.join([sys.executable, '-c', look])]}, 'tests')


# ---- repositories beside this one ----------------------------------------------------------------------------------------
@pytest.fixture
def sister(small, tmp_path):
    """Where the origin of this repository says that its neighbours are."""
    there = tmp_path / 'hub' / 'acme' / 'parts.git'
    git('init', '-q', '-b', 'main', str(there))
    for n in ('1', '2'):
        (there / 'p.py').write_text('p = %s\n' % n)
        git('-C', str(there), 'add', '-A')
        git('-C', str(there), 'commit', '-qm', 'work')
        git('-C', str(there), 'tag', 'v' + n)
    git('remote', 'add', 'origin', str(tmp_path / 'hub' / 'acme' / 'web-shop.git'))
    return there


@pytest.mark.parametrize('ref, text', [('', 'p = 2\n'), ('ref = "v1"\n', 'p = 1\n')])
def test_both_sides_see_a_repository_beside_this_one(small, sister, monkeypatch, capsys, ref, text):
    seen = []
    base({sc.SETTINGS: OK + '[[beside]]\nrepository = "acme/parts"\nat = "../parts"\n' + ref})
    commit({'src/b.py': 'y = 2\n'})
    monkeypatch.setattr(sc, 'mypy', lambda folder, files, rules=(): seen.append(pathlib.Path(folder, '../parts/p.py').read_text()) or [])
    assert not failed(capsys, '--commit', 'HEAD')[0] and seen == [text, text] and not pathlib.Path('../parts').exists()
    assert sc.main(['--base', 'main']) == 1 and 'fetch it with --beside' in capsys.readouterr().out
    assert sc.main(['--base', 'main', '--beside']) == 0 and not failed(capsys)[0]
    assert sc.main(['--base', 'main', '--beside']) == 1 and 'is there already' in capsys.readouterr().out       # somebody's clone


def test_a_submodule_is_fetched_at_its_commit(small, sister, monkeypatch, capsys):
    seen = []
    base({sc.SETTINGS: OK + '[[beside]]\nrepository = "acme/parts"\nat = "parts"\n'})
    git('update-index', '--add', '--cacheinfo', '160000,%s,parts' % git('-C', str(sister), 'rev-parse', 'v1').strip())
    git('commit', '-qm', 'mount')
    monkeypatch.setattr(sc, 'mypy', lambda folder, files, rules=(): seen.append(pathlib.Path(folder, 'parts/p.py').read_text()) or [])
    assert not failed(capsys, '--commit', 'HEAD')[0] and seen == ['p = 1\n'] * 2


def test_a_repository_that_cannot_be_read_does_not_pass_and_its_address_is_not_told(small, sister, capsys):
    base({sc.SETTINGS: OK + '[[beside]]\nrepository = "acme/wheels"\nat = "../wheels"\n'})
    assert sc.main(['--base', 'main', '--commit', 'HEAD']) == 1
    out = capsys.readouterr().out
    assert 'acme/wheels could not be read at main' in out and '/hub/' not in out and 'session-checks: fail head=' in out


# ---- a repository of texts -----------------------------------------------------------------------------------------------
def test_a_repository_of_texts_has_its_own_six(small, monkeypatch, capsys):
    read = []
    monkeypatch.setattr(sc, 'files_are_read', lambda: read.append(1))            # the action's own build, which asks pip
    git('rm', '-qr', 'src')
    base({sc.SETTINGS: 'text = true\nvouched = [".github/workflows/*"]\n', 'LICENSE': 'Do as you like.\n', 'docs/a.md': '[b](b.md)\n', 'docs/b.md': 'b\n'})
    commit({'.github/workflows/x.yml': 'on: push\n'})
    assert not failed(capsys)[0] and read == [1]
    commit({'.github/workflows/x.yml': 'on: push # zizmor!\n', 'docs/a.md': '[b](c.md) key=new\n'})
    assert failed(capsys)[0] == ['secrets', 'security', 'tests']
    commit({'run.py': 'x = 1\n'})
    assert failed(capsys)[0] == ALL[:4] + ['tests']


def test_a_file_that_cannot_be_read_fails_the_build_of_texts(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(sc, 'run', lambda cmd, env: seen.append((cmd, env)))
    monkeypatch.setenv('CHECK_SKIP', '*')
    sc.files_are_read()
    assert seen[0][0][-1] == 'build' and os.path.isfile(seen[0][0][1]) and 'CHECK_SKIP' not in seen[0][1]


@pytest.mark.parametrize('text, passes', [
    ('[b](b.md#x), [c](/docs/b.md), [d](../../issues), [e](https://example.invalid/x.md), `[f](f.md)`', True), ('[h][h]\n\n[h]: <b.md>', True),
    ('```\n[z](z.md)\n```', True), ('~~~\n[z](z.md)', True), ('``[z](z.md)`` and [x](http://a.invalid/(b).md)', True), ('<!-- [z](z.md) -->', True),
    ('- Write `make\n  [z](z.md)`', True), (r'\[z\](z.md)', True), ('[^1]\n\n[^1]: Measured twice.', True), ('See [z](z.md).', False),
    ('[z](<a z.md>)', False), ('[z](z_(1).md)', False), ('[z]: z.md "Z"', False), ("<A HREF='z.md'>", False), ('<img src="z.png">', False),
    ('The key ` is left of 1.\n\nSee [z](z.md).\n\nPress ` again.', False), ('- The key `\n- See [z](z.md)\n- and ` again', False),
    ('1. ```sh\n   make\n   ```\n\n[z](z.md)', False)])
def test_a_link_leads_to_a_file(tmp_path, monkeypatch, text, passes):
    monkeypatch.chdir(tmp_path)
    write({'docs/a.md': text + '\n', 'docs/b.md': 'b\n'})
    monkeypatch.setattr(sc, 'tracked', lambda: [('100644', 'docs/a.md')])
    if passes:
        sc.links_lead_somewhere()
    else:
        with pytest.raises(sc.Failed, match='docs/a.md: .*z'):
            sc.links_lead_somewhere()


@pytest.mark.parametrize('name, text, mode, passes', [
    ('docs/a.md', '', '100644', True), ('docs/a.yml', '', '100644', True), ('.github/form.yml', '', '100644', True), ('LICENSE-MIT', '', '100644', True),
    ('wiki/.state.json', '', '100644', True), ('docs/a.md', '', '100755', False), ('docs/a.md', '', '120000', False), ('docs/a.md', '', '160000', False),
    ('run.py', '', '100644', False), ('run', '', '100644', False), ('run.txt', '#!/bin/sh\n', '100644', False), ('package.json', '', '100644', False),
    ('.github/hooks/x.json', '', '100644', False), ('.github/workflows/x.yml', '', '100644', False), ('docs/.editor/tasks.json', '', '100644', False),
    ('docs/action.yml', '', '100644', False)])
def test_nothing_in_a_repository_of_texts_may_run(tmp_path, monkeypatch, name, text, mode, passes):
    monkeypatch.chdir(tmp_path)
    write({name: text})
    monkeypatch.setattr(sc, 'tracked', lambda: [(mode, name)])
    if passes:
        sc.nothing_runs({'vouched': ['wiki/*']})
    else:
        with pytest.raises(sc.Failed, match='start something: ' + re.escape(name)):
            sc.nothing_runs({'vouched': ['wiki/*']})


# ---- the tools themselves ------------------------------------------------------------------------------------------------
def test_the_tools_are_those_of_the_action_and_are_made_once(tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(sc, 'HOME', str(tmp_path / 'home'))
    monkeypatch.setattr(sc, 'environment', lambda folder: os.makedirs(folder + '/bin') or folder + '/bin')
    monkeypatch.setattr(sc, 'pip', lambda folder, *wanted: made.append(wanted))
    monkeypatch.setattr(sc.action, 'gitleaks', lambda folder: pathlib.Path(folder, 'gitleaks').write_text(''))
    at = REAL['tools']()
    assert at == REAL['tools']() and os.path.isfile(at + '/gitleaks') and len(made) == 1
    assert set(made[0]) == {p for kind in sc.action.TOOLS.values() for p in kind if not p.startswith(('pytest', 'actionlint'))}
    REAL['project'](str(tmp_path / 'p'), dict(sc.DEFAULTS, install=['-r needs.txt', '.[test]']))
    assert made[1:] == [(sc.PINS['pytest'],), ('-r', 'needs.txt', '.[test]')]
    monkeypatch.setattr(sc.action, 'GITLEAKS', '0')
    REAL['tools']()
    assert len(made) == 4                                                        # others do not go in with them


with_tools = pytest.mark.skipif(not all(os.path.exists(os.path.join(sc.TOOLS_BIN, t)) for t in ('ruff', 'mypy', 'bandit')),
                                reason='ruff, mypy and bandit are not beside this Python')
FAULTS = '''import subprocess
import typing
from typing import %s as free


def f(x):
    y: int = "a"
    return y


@typing.%s
def g() -> int:
    return "a"


z: int = "a"  # %s
password = "hunter2"  # noqa


def h(x=[], password="hunter2"):
    subprocess.run(x, shell=True)  # nosec
    exec(x)
''' % (LOOK_AWAY, LOOK_AWAY, IGNORE)


@with_tools
@pytest.mark.parametrize('kind, found, in_code_alone', [
    ('ruff', {('B006', 20), ('F401', 3)}, set()), ('mypy', {('waiver', 3), ('assignment', 7), ('waiver', 11), ('waiver', 16)}, {('assignment', 7)}),
    ('bandit', {('B105', 17), ('B107', 20), ('B602', 21), ('B102', 22)}, {('B105', 17), ('B107', 20), ('B102', 22)})])
def test_the_tools_find_each_fault_and_a_test_may_do_what_code_may_not(tmp_path, kind, found, in_code_alone):
    for name in ('a.py', 'test_a.py'):
        (tmp_path / name).write_text(FAULTS)
    got = REAL[kind](str(tmp_path), ['a.py', 'test_a.py'], ['E9', 'F', 'B006'])
    assert {(code, first) for f, code, _, first, _ in got if f == 'a.py'} == found
    assert {(code, first) for f, code, _, first, _ in got if f == 'test_a.py'} == found - in_code_alone


@pytest.mark.skipif(not (pathlib.Path(sys.executable).parent / 'bandit').exists(), reason='needs bandit')
def test_bandit_reads_hidden_folders_in_a_worktree_too(small, monkeypatch):
    commit({'.github/scripts/x.py': 'import subprocess\nsubprocess.run("ls " + input(), shell=True)\n'})
    git('worktree', 'add', '-q', '--detach', '../apart', 'HEAD')
    monkeypatch.setattr(sc, 'TOOLS_BIN', str(pathlib.Path(sys.executable).parent))
    assert [f[1] for f in REAL['bandit']('../apart', ['.github/scripts/x.py'])] == ['B602']


def test_a_file_that_bandit_passes_over_does_not_pass(monkeypatch):
    monkeypatch.setattr(sc, 'tool', lambda *a, **k: json.dumps({'errors': [], 'results': [], 'metrics': {'_totals': {}}}))
    with pytest.raises(sc.Failed, match='did not look at a.py'):
        REAL['bandit']('.', ['a.py'])


def test_an_old_finding_may_move_when_its_message_names_a_line(small, monkeypatch, capsys):
    monkeypatch.setattr(sc, 'ruff', lambda folder, files, rules=(): [(f, 'F811', 'again, first on line %d' % (n - 1), n, n) for f in files
                                                                     for n, line in enumerate(sc.text_of(folder, f), 1) if 'twice' in line])
    base({'src/a.py': 'x = 1\ntwice = 2\n'})
    commit({'src/a.py': '# new\nx = 1\ntwice = 2\n'})
    assert sc.main(['--commit', 'HEAD', '--base', 'main']) == 0, capsys.readouterr().out


@with_tools
def test_a_password_is_found_and_never_told(small, monkeypatch, capsys):
    monkeypatch.setattr(sc, 'bandit', REAL['bandit'])
    commit({'src/a.py': "x = 1\ntoken_type = 'bearer'\nTOKEN_NAME = 'SHOP_TOKEN'\nTOKEN_URL = 'https://auth.example/token'\n"})
    kinds, out = failed(capsys)
    assert kinds == ['security'] and 'src/a.py:2: B105 a password in the code' in out and out.count('B105') == 1
    base({sc.SETTINGS: 'not_passwords = ["bearer"]\n' + OK, 'src/a.py': 'x = 1\n'})
    commit({'src/a.py': "x = 1\ntoken_type = 'bearer'\n"})
    assert not failed(capsys)[0]
    commit({'src/a.py': "x = 1\ntoken_type = 'bearer2'\nTOKEN_URL = 'https://me:hunter2@auth.example/token'\n"})
    kinds, out = failed(capsys)
    assert out.count('B105') == 2 and 'bearer2' not in out and 'hunter2' not in out


@pytest.mark.parametrize('code, counts', [
    ('if not @:\n    x = 1', True), ('if not t.@:\n    x = 1', True), ('if @:\n    import y', False), ('if @:\n    y = 1\nelse:\n    x = 1', True),
    ('if x or not @:\n    x = 1', True), ('assert not @', True), ('assert @', False), ('if @:\n    import y\n    sys.exit()', True),
    ('def f():\n    if @:\n        return\n    x = 1', True), ('while @:\n    pass', True), ('if PY2:\n    x = 1', True), ('assert MYPY(1)', False)])
def test_code_kept_from_the_type_checker_is_a_waiver(tmp_path, monkeypatch, code, counts):
    (tmp_path / 'a.py').write_text(code.replace('@', CHECKING) + '\n')
    monkeypatch.setattr(sc, 'tool', lambda *a, **k: '')
    assert [f[1] for f in REAL['mypy'](str(tmp_path), ['a.py'])] == ['waiver'] * counts


def test_a_command_line_that_it_does_not_know_runs_nothing(capsys):
    for words in (['--base'], ['--quick'], ['--comm', 'a'], ['--beside', '--commit', 'a']):
        with pytest.raises(SystemExit) as e:
            sc.main(words)
        assert e.value.code == 2
