"""tools/licences.py on small repositories made here: each rule breaks once, and a repository that keeps them passes."""
import subprocess

import pytest
from conftest import load

lic = load('tools/licences.py')

TABLE = '''permissive = ["MIT", "BSD-3-Clause"]
[own]
packages = ["widgets"]
modules = ["widgets"]
[package.tidy]
licence = "MIT"
versions = ">=2,<3"
[package.sticky]
licence = "GPL-3.0-only"
[package.pyyaml]
licence = "MIT"
modules = ["yaml"]
'''


@pytest.fixture
def repo(tmp_path):
    def make(files, table=TABLE):
        subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
        (tmp_path / '.github').mkdir(exist_ok=True)
        if table is not None:
            (tmp_path / '.github' / 'licences.toml').write_text(table)
        for name, text in files.items():
            p = tmp_path / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        subprocess.run(['git', '-C', str(tmp_path), 'add', '-A'], check=True)
        return str(tmp_path)
    return make


def found(root, **kw):
    return lic.findings(root, installed=lambda name: None, **kw)


def test_a_repository_that_keeps_the_rule_passes(repo):
    root = repo({'pyproject.toml': '[project]\nname = "widgets"\ndependencies = ["tidy>=2.1,<3"]\n',
                 'widgets/__init__.py': 'import os\nimport yaml\nimport tidy\nfrom widgets import parts\n'})
    assert found(root) == []


def test_each_rule_broken_once(repo):
    root = repo({'requirements.txt': 'tidy>=2\nsticky\nmystery==1.0\n',
                 'a.py': 'import unknown_thing\n',
                 'b.sh': '# This program is under the GNU General Public License, version 3.\n'})
    out = found(root)
    assert any('tidy' in x and 'outside >=2,<3' in x for x in out), out
    assert any('sticky' in x and 'not permissive' in x for x in out), out
    assert any('mystery' in x and 'no line in the table' in x for x in out), out
    assert any('unknown_thing' in x for x in out), out
    assert any(x.startswith('b.sh: carries the notice') for x in out), out
    assert len(out) == 5, out


def test_a_package_named_by_its_address_is_checked_too(repo):
    root = repo({'requirements.txt': 'sticky @ git+https://example.org/sticky.git\nmystery[fast] @ https://example.org/m.whl\n'
                                     'tidy==2.4.0 \\\n    --hash=sha256:00\n'})
    out = found(root)
    assert any('sticky' in x and 'not permissive' in x for x in out), out
    assert any('mystery' in x and 'no line in the table' in x for x in out), out
    assert len(out) == 2, out


def test_an_installed_version_outside_the_line_fails(repo):
    root = repo({'requirements.txt': 'tidy>=2.1,<3\n'})
    assert lic.findings(root, installed=lambda name: '2.5.0' if name == 'tidy' else None) == []
    out = lic.findings(root, installed=lambda name: '3.0.1' if name == 'tidy' else None)
    assert len(out) == 1 and 'installed: tidy 3.0.1' in out[0], out


def test_a_missing_table_and_another_table(repo, tmp_path):
    root = repo({'a.py': 'import os\n'}, table=None)
    assert found(root) == ['.github/licences.toml: no table of licences (copy examples/licences.toml there, or give --table)']
    other = tmp_path / 'mine.toml'
    other.write_text(TABLE)
    assert found(root, table=str(other)) == []


def test_versions_are_ordered_as_pep_440_orders_them():
    key = lic.version_key
    assert key('2.4.dev1') < key('2.4rc1') < key('2.4') == key('2.4.0') < key('2.4.post1') < key('2.5')
    rng = lic.version_range('~=2.4.1')
    assert lic.in_range(key('2.4.9'), rng) and not lic.in_range(key('2.5.0'), rng)
    assert lic.within(lic.version_range('==2.4.1'), lic.version_range('>=2.4,<2.5'))
    assert not lic.within(lic.version_range('==2.4.*'), lic.version_range('>=2.4,<2.5'))   # 2.4.dev0 is below 2.4
    assert not lic.within(lic.version_range('>=2.4'), lic.version_range('>=2.4,<3'))
    with pytest.raises(ValueError):
        lic.version_range('about 2')


def test_the_command_line(repo, capsys):
    root = repo({'requirements.txt': 'sticky\n'})
    assert lic.main([root]) == 1
    assert 'licences: 1 finding(s)' in capsys.readouterr().out
    root2 = repo({'requirements.txt': 'tidy>=2,<3\n'})
    assert lic.main([root2]) == 0
    assert lic.main(['--table']) == 2
    assert lic.main(['--table=' + root2 + '/.github/licences.toml', root2]) == 0
    assert lic.main(['--help']) == 0
