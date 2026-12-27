import tarfile

import pytest
from conftest import load

rel = load('actions/release/release.py')

SETTINGS = '''
guarded = ["plugins/"]

[[line]]
tag = "app"
title = "The app"
paths = ["app/"]
version = "app/VERSION"
changelog = "app/CHANGELOG.md"
requires = ["lib 1.0.0"]

[[line]]
tag = "lib"
title = "The library"
paths = ["lib/"]
version = "lib/pyproject.toml"
package_version = "lib/lib.py"
changelog = "lib/CHANGELOG.md"
unversioned = ["lib/notes/"]
archive = "lib"
'''


def lib(v, notes='Something new.'):
    return {'lib/pyproject.toml': '[project]\nname = "lib"\nversion = "%s"\n' % v, 'lib/lib.py': '__version__ = "%s"\n' % v,
            'lib/CHANGELOG.md': '# Changes\n\n## %s (today)\n\n%s\n\n## 0.0.1\n\nThe start.\n' % (v, notes)}


def app(v):
    return {'app/VERSION': v + '\n', 'app/CHANGELOG.md': '## %s\n\nThe app moved.\n' % v}


@pytest.fixture
def repo(box):
    def change(files, message='change'):
        box.sh('git', 'checkout', '-q', '-B', 'topic')
        box.commit(message, **files)

    def merge():
        box.sh('git', 'checkout', '-q', '-B', 'main')
        box.push('main')

    box.change, box.merge = change, merge
    box.check = lambda: rel.main(['check', 'origin/main'])
    box.publish = lambda *a: rel.main(['publish', *a])
    box.tags = lambda: set(box.sh('git', 'tag', cwd=box.remote).split())
    box.commit('first', **{'.github/release-lines.toml': SETTINGS, 'README.md': 'hello', **lib('1.0.0')})
    box.push('main')
    return box


def test_the_first_release(repo):
    assert repo.publish() == 0
    (made,) = repo.log('releases.jsonl')
    assert made['tag'] == 'lib/v1.0.0' and made['title'] == 'The library 1.0.0' and made['files'] == ['lib-1.0.0.tar.gz']
    assert made['notes'].startswith('Something new.') and 'The start.' not in made['notes']
    assert repo.tags() == {'lib/v1.0.0'}


def test_git_needs_no_credentials_to_release(repo, monkeypatch):
    ran, git = [], rel.git
    monkeypatch.setattr(rel, 'git', lambda *a, **k: ran.append(a[0]) or git(*a, **k))
    assert repo.publish() == 0 and repo.tags() == {'lib/v1.0.0'}
    assert ran and set(ran) <= {'check-ref-format', 'rev-parse', 'merge-base', 'show', 'ls-files'}  # none of these talks to GitHub: gh does that


def test_a_second_run_releases_nothing(repo):
    repo.publish()
    repo.sh('git', 'fetch', '-q', '--tags')
    assert repo.publish() == 0 and len(repo.log('releases.jsonl')) == 1


def test_a_dry_run_releases_nothing(repo, capsys):
    assert repo.publish('--dry-run') == 0
    assert 'would release lib/v1.0.0' in capsys.readouterr().out and repo.tags() == set()


def test_a_change_must_raise_the_version(repo, capsys):
    repo.change({'lib/more.py': 'x = 1\n'})
    assert repo.check() == 1 and 'raise it' in capsys.readouterr().out
    repo.change(lib('1.0.1'))
    assert repo.check() == 0


def test_build_metadata_is_ignored(repo, capsys):
    repo.publish()
    repo.change({'app/VERSION': '1.0.0+7\n', 'app/CHANGELOG.md': '## 1.0.0\n\nThe app moved.\n'})
    assert repo.check() == 0
    repo.merge()
    assert repo.publish() == 0
    assert 'app/v1.0.0' in repo.tags()
    repo.change({'app/VERSION': '1.0.0+8\n'})
    assert repo.check() == 1
    assert 'the version is still 1.0.0' in capsys.readouterr().out


def test_what_needs_no_version(repo):
    repo.change({'lib/notes/idea.md': 'x', 'README.md': 'more'})
    assert repo.check() == 0


@pytest.mark.parametrize('files, why', [
    (lib('0.9.0'), 'goes down'),
    (lib('1.1.0', notes=''), 'is empty'),
    ({**lib('1.1.0'), 'lib/CHANGELOG.md': '## 1.1.01\n\nx\n'}, 'has no section "## 1.1.0"'),
    ({**lib('1.1.0'), 'lib/lib.py': '__version__ = "1.0.0"\n'}, 'lib/lib.py says 1.0.0'),
    ({**lib('1.1.0'), 'lib/pyproject.toml': '[project]\nversion = "1.1"\n'}, 'not a version x.y.z'),
    ({'plugins/new/code.py': 'x'}, 'a guarded folder'),
    ({'app/code.py': 'x'}, 'app/VERSION is missing'),
])
def test_what_a_check_refuses(repo, capsys, files, why):
    repo.change(files)
    assert repo.check() == 1 and why in capsys.readouterr().out


def test_a_submodule_that_moved_counts_as_a_change(repo, capsys):
    repo.move('lib/parser', 'a')
    repo.push('main')
    repo.sh('git', 'checkout', '-q', '-b', 'topic')
    repo.move('lib/parser', 'b')
    assert repo.check() == 1 and 'raise it' in capsys.readouterr().out


def test_a_deleted_file_counts_as_a_change(repo, capsys):
    repo.sh('git', 'checkout', '-q', '-B', 'topic')
    repo.sh('git', 'rm', '-q', 'lib/pyproject.toml')
    repo.commit('gone')
    assert repo.check() == 1 and 'lib/pyproject.toml is missing' in capsys.readouterr().out


def test_a_released_version_is_not_released_again(repo, capsys):
    repo.sh('git', 'tag', 'lib/v1.1.0')
    repo.change(lib('1.1.0'))
    assert repo.check() == 1 and 'released already' in capsys.readouterr().out


def test_what_a_line_requires_is_released_first(repo):
    repo.change(app('2.0.0'))
    assert repo.check() == 0
    repo.merge()
    assert repo.publish() == 0
    assert [r['tag'] for r in repo.log('releases.jsonl')] == ['lib/v1.0.0', 'app/v2.0.0']
    assert 'Requires lib 1.0.0.' in repo.log('releases.jsonl')[1]['notes']


def test_a_line_waits_when_what_it_requires_failed(repo, capsys):
    repo.commit('both', **app('2.0.0'), **{'lib/CHANGELOG.md': 'nothing'})
    repo.push('main')
    assert repo.publish() == 1 and repo.log('releases.jsonl') == []
    assert 'requires lib 1.0.0, which is not released' in capsys.readouterr().out


def test_a_requirement_above_the_present_version_is_refused(repo, capsys):
    repo.change({**app('2.0.0'), '.github/release-lines.toml': SETTINGS.replace('lib 1.0.0', 'lib 1.0.5')})
    assert repo.check() == 1 and 'does not reach' in capsys.readouterr().out


def test_a_requirement_that_was_never_released_is_refused(repo, capsys):
    repo.commit('lib moves on', **lib('1.2.0'))
    repo.push('main')
    repo.change(app('2.0.0'))
    assert repo.check() == 1 and 'never released' in capsys.readouterr().out


def test_a_tag_without_its_release(repo, capsys):
    repo.sh('git', 'tag', 'lib/v1.0.0')
    assert repo.publish() == 0                            # on this very commit: finish it
    repo.commit('later')
    repo.push('main')
    repo.answer('repos/{owner}/{repo}/releases/tags/lib%2Fv1.0.0', 'down')
    assert repo.publish() == 1 and 'Nothing says whether' in capsys.readouterr().out


def test_an_old_tag_is_never_moved(repo, capsys):
    repo.sh('git', 'tag', 'lib/v1.0.0')
    repo.commit('later')
    repo.push('main')
    assert repo.publish() == 1 and 'earlier commit' in capsys.readouterr().out
    assert repo.log('releases.jsonl') == []


def test_a_failed_release_fails_the_run(repo, capsys):
    (repo.gh / 'release-fails').write_text('')
    assert repo.publish() == 1 and 'no release for you' in capsys.readouterr().out


def configure(repo, old, new):
    repo.commit('settings', **{'.github/release-lines.toml': SETTINGS.replace(old, new)})
    repo.push('main')


def test_the_archive_holds_only_what_is_in_git(repo, tmp_path, monkeypatch):
    seen = []
    real = rel.assets
    monkeypatch.setattr(rel, 'assets', lambda ln, v, stage: [seen.append(tarfile.open(f).getnames()) or f
                                                             for f in real(ln, v, stage)])
    repo.write('lib/secret.env', 'x')
    assert repo.publish() == 0
    assert 'lib-1.0.0/lib.py' in seen[0] and 'lib-1.0.0/secret.env' not in seen[0]


def test_commands_and_assets(repo, monkeypatch):
    configure(repo, 'archive = "lib"', 'setup = "touch set-up"\ncheck = "echo one; echo 12 tests pass"\n'
              'prepare = "mkdir -p out && echo x > out/log.txt"\nassets = ["out/*.txt"]')
    assert repo.publish() == 0
    (made,) = repo.log('releases.jsonl')
    assert made['files'] == ['lib-1.0.0-log.txt'] and '12 tests pass' in made['notes'] and 'one' not in made['notes'].split()
    assert not (repo.clone / 'set-up').exists()           # only on a runner
    monkeypatch.setenv('CI', 'true')
    assert repo.check() == 0 and (repo.clone / 'set-up').exists()


def test_a_failing_check_stops_the_release(repo, capsys):
    configure(repo, 'archive = "lib"', 'check = "echo broken; exit 3"')
    assert repo.publish() == 1 and 'broken' in capsys.readouterr().out and repo.tags() == set()


def test_an_asset_that_matches_nothing(repo, capsys):
    configure(repo, 'archive = "lib"', 'assets = ["nowhere/*"]')
    assert repo.publish() == 1 and "no file matches the asset 'nowhere/*'" in capsys.readouterr().out


def test_hooks(repo, capsys):
    configure(repo, 'guarded = ["plugins/"]', 'guarded = ["plugins/"]\n[hooks]\ncheck = "echo base $RELEASE_BASE; exit 1"\n'
                                            'publish = "echo tagging"')
    assert repo.check() == 1 and 'base origin/main' in capsys.readouterr().out
    assert repo.publish() == 0 and 'tagging' in capsys.readouterr().out
    assert repo.publish('--dry-run') == 0 and 'tagging' not in capsys.readouterr().out


@pytest.mark.parametrize('old, new, why', [
    ('title = "The app"', 'titel = "The app"', 'title is missing'),
    ('title = "The app"', 'title = "The app"\ncolour = "red"', "unknown key 'colour'"),
    ('paths = ["app/"]', 'paths = "app/"', 'wrong kind'),
    ('tag = "app"', 'tag = "App"', 'small letters'),
    ('tag = "app"', 'tag = "app/v2"', 'small letters'),
    ('tag = "app"', 'tag = "lib"', 'listed twice'),
    ('"lib 1.0.0"', '"lib"', 'write requires as'),
    ('"lib 1.0.0"', '"core 1.0.0"', 'not a line here'),
    ('archive = "lib"', 'requires = ["app 1.0.0"]', 'require each other'),
    ('guarded = ["plugins/"]', '[hooks]\nbefore = "x"', "unknown hook 'before'"),
    ('guarded = ["plugins/"]', 'tag_format = "v{version}"', 'tag_format must hold'),
    ('guarded = ["plugins/"]', 'tag_format = "{line} {version}"', 'cannot be a tag'),
    ('guarded = ["plugins/"]', 'changelog_heading = "{version}"', 'changelog_heading must hold'),
    ('archive = "lib"', 'version_pattern = "version"', 'must have one group'),
    ('archive = "lib"', 'version_pattern = "(version"', 'is not a pattern'),
    ('archive = "lib"', 'same_version = ["lib/lib.py"]', 'write each place in same_version'),
])
def test_wrong_settings(repo, capsys, old, new, why):
    configure(repo, old, new)
    assert repo.check() == 1 and why in capsys.readouterr().err


ONE = '''
tag_format = "v{version}"
changelog_heading = "### Version {version}"
allowed = ["README.md"]

[[line]]
tag = "tool"
title = "Tool"
paths = ["src/", "package.json", "CHANGES.md"]
version = "package.json"
version_pattern = \'^  "version": "([^"]+)"\'
same_version = [{ file = "src/version.h", pattern = \'^#define VERSION "(.+)"\' }]
changelog = "CHANGES.md"
prepare = "mkdir -p out && cp src/version.h out/tool.txt"
assets = ["out/*.txt"]
'''


def tool(v, header=None):
    return {'package.json': '{\n  "name": "tool",\n  "version": "%s"\n}\n' % v, 'src/version.h': '#define VERSION "%s"\n' % (header or v),
            'CHANGES.md': '## Changes\n\n### Version %s\n\nFaster.\n\n### Version 0.0.1\n\nThe start.\n' % v}


def test_another_language_another_tag_and_another_heading(repo, capsys):
    repo.commit('one part', **{'.github/release-lines.toml': ONE, **tool('1.0.0')})
    repo.push('main')
    assert repo.publish() == 0
    (made,) = repo.log('releases.jsonl')
    assert made['tag'] == 'v1.0.0' and made['files'] == ['tool-1.0.0-tool.txt']
    assert made['notes'].startswith('Faster.') and 'The start.' not in made['notes']
    repo.sh('git', 'fetch', '-q', '--tags')
    repo.change({'src/version.h': '#define VERSION "1.0.0"\nint x;\n'})
    assert repo.check() == 1 and 'the version is still' in capsys.readouterr().out
    repo.change(tool('1.1.0', header='1.0.0'))
    assert repo.check() == 1 and 'src/version.h says 1.0.0 and package.json says 1.1.0' in capsys.readouterr().out
    repo.change(tool('1.1.0'))
    assert repo.check() == 0
    repo.merge()
    assert repo.publish() == 0 and repo.tags() == {'v1.0.0', 'v1.1.0'}
