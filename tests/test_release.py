import json
import re
import tarfile

import pytest
from conftest import load

rel = load('actions/release/release.py')

SETTINGS = '''
publish_at_once = ["*"]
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


def test_nothing_of_a_release_that_failed_half_way_is_left(repo, capsys):
    (repo.gh / 'release-fails').write_text('edit')        # the files are there, and then GitHub fails
    assert repo.publish() == 1 and 'no release for you' in capsys.readouterr().out and repo.log('releases.jsonl') == []
    (repo.gh / 'release-fails').unlink()
    (repo.gh / 'releases.jsonl').write_text(json.dumps({'tag': 'lib/v1.0.0-unfinished-1234', 'draft': True}) + '\n')  # a run that was stopped
    assert repo.publish() == 0 and repo.tags() == {'lib/v1.0.0'}


def test_a_release_waits_as_a_draft_until_a_person_publishes_it(repo, capsys, monkeypatch, tmp_path):
    for name in ('GITHUB_OUTPUT', 'GITHUB_STEP_SUMMARY'):
        monkeypatch.setenv(name, str(tmp_path / name))
    configure(repo, 'publish_at_once = ["*"]', 'publish_at_once = ["Ann"]')
    assert repo.publish('--dry-run') == 0 and 'would draft lib/v1.0.0' in capsys.readouterr().out and not (tmp_path / 'GITHUB_OUTPUT').exists()
    assert repo.publish('--by=ann', '--by=bob') == 0      # bob ran ann's run again
    (made,) = repo.log('releases.jsonl')
    assert made['tag'] == 'lib/v1.0.0' and made['draft'] and made['title'] == 'The library 1.0.0' and made['files'] == ['lib-1.0.0.tar.gz']
    assert repo.tags() == set() and (tmp_path / 'GITHUB_OUTPUT').read_text() == 'released=\nwaiting=lib/v1.0.0\n'
    address = 'waits for a person to publish it: https://example.com/releases/untagged-1'
    assert (tmp_path / 'GITHUB_STEP_SUMMARY').read_text() == '- lib/v1.0.0 %s\n' % address
    repo.commit('later', **app('2.0.0'))
    repo.push('main')
    for _ in range(2):  # a draft is not made twice, because a person may have edited it, and what requires it waits too, even if ann starts it
        assert repo.publish('--by=ANN') == 0 and [(r['tag'], r['draft']) for r in repo.log('releases.jsonl')] == [('lib/v1.0.0', True), ('app/v2.0.0', True)]
    assert (tmp_path / 'GITHUB_STEP_SUMMARY').read_text().splitlines()[-1] == '- app/v2.0.0 %s (publish lib/v1.0.0 first)' % address
    repo.answer('repos/{owner}/{repo}/releases?per_page=100&page=1', 'down')
    assert repo.publish() == 1 and 'Nothing says which releases wait' in capsys.readouterr().out


@pytest.mark.parametrize('names, by, at_once', [
    ([], [], False), ([], ['ann'], False), (['ann'], [], False), (['ann'], ['Ann', 'ann'], True), (['ann'], ['bob'], False),
    (['ann'], ['ann', 'bob'], False), (['ann', 'bob'], ['ann', 'bob'], True), (['*'], [], True)])
def test_who_publishes_at_once(repo, names, by, at_once):
    configure(repo, 'publish_at_once = ["*"]', 'publish_at_once = %s' % json.dumps(names))
    assert repo.publish(*('--by=' + name for name in by)) == 0
    assert repo.tags() == ({'lib/v1.0.0'} if at_once else set()) and repo.log('releases.jsonl')[0]['draft'] != at_once


def test_a_line_waits_for_an_older_draft_too(repo, capsys):
    configure(repo, 'publish_at_once = ["*"]', '')
    assert repo.publish() == 0
    repo.commit('the library moves on', **lib('1.1.0'), **app('2.0.0'))
    repo.push('main')
    for _ in range(2):
        assert repo.publish() == 0 and '(publish lib/v1.0.0 first)' in capsys.readouterr().out
    assert [r['tag'] for r in repo.log('releases.jsonl')] == ['lib/v1.0.0', 'lib/v1.1.0', 'app/v2.0.0']


def test_a_push_publishes_at_once_only_what_it_raised(repo, capsys, monkeypatch, tmp_path):
    settings = SETTINGS.replace('["*"]', '["ann"]').replace('requires = ["lib 1.0.0"]\n', '')
    before = repo.commit('by bob', **{'.github/release-lines.toml': settings}, **app('1.0.0'))  # with a version of the library that nobody has released yet
    repo.commit('by ann', **app('2.0.0'))
    repo.push('main')
    for unknown in ('0' * 40, ''):                        # as for the first push of a branch: nobody can say what is new
        assert repo.publish('--dry-run', '--by=ann', '--since=' + unknown) == 0 and 'would release' not in capsys.readouterr().out
    monkeypatch.setenv('GITHUB_OUTPUT', str(tmp_path / 'output'))
    assert repo.publish('--by=ann', '--since=' + before) == 0 and repo.tags() == {'app/v2.0.0'}
    assert (tmp_path / 'output').read_text() == 'released=app/v2.0.0\nwaiting=lib/v1.0.0\n'
    assert [r['tag'] for r in repo.log('releases.jsonl') if r['draft']] == ['lib/v1.0.0']


@pytest.mark.parametrize('was, at_once', [
    (app('1.0.0'), True), (app('3.0.0'), False), ({'app/OLD': '1.0.0\n'}, False), ({'app/VERSION': 'version 1.0.0\n'}, False)])
def test_a_push_that_does_not_clearly_raise_a_version_leaves_a_draft(repo, was, at_once):
    settings = SETTINGS.replace('["*"]', '["ann"]').replace('requires = ["lib 1.0.0"]\n', '')
    before = repo.commit('before', **{'.github/release-lines.toml': settings}, **was)
    repo.commit('by ann', **app('2.0.0'))
    repo.push('main')
    assert repo.publish('--by=ann', '--since=' + before) == 0 and repo.tags() == ({'app/v2.0.0'} if at_once else set())
    assert {r['tag']: r['draft'] for r in repo.log('releases.jsonl')} == {'lib/v1.0.0': True, 'app/v2.0.0': not at_once}


def test_what_a_person_published_meanwhile_counts(repo, capsys):
    configure(repo, 'publish_at_once = ["*"]', '')
    assert repo.publish() == 0
    log = repo.gh / 'releases.jsonl'
    log.write_text(log.read_text() + log.read_text().replace('"draft": true', '"draft": false'))  # published, beside a draft that is left over, and its tag is not fetched
    repo.commit('later', **{'.github/release-lines.toml': SETTINGS}, **app('2.0.0'))
    repo.push('main')
    assert repo.publish() == 0 and 'first)' not in capsys.readouterr().out and repo.tags() == {'app/v2.0.0'}
    log.write_text(log.read_text().splitlines()[1] + '\n')
    repo.commit('later still', **app('2.1.0'))
    repo.push('main')
    assert repo.publish() == 0 and repo.tags() == {'app/v2.0.0', 'app/v2.1.0'}


@pytest.mark.parametrize('names, output', [('["*"]', 'released=lib/v1.0.0\nwaiting=\n'), ('[]', 'released=\nwaiting=lib/v1.0.0\n')])
def test_a_release_whose_answer_got_lost_was_made(repo, monkeypatch, tmp_path, names, output):
    configure(repo, '["*"]', names)
    (repo.gh / 'answer-lost').write_text('')
    monkeypatch.setenv('GITHUB_OUTPUT', str(tmp_path / 'output'))
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(tmp_path / 'summary'))
    assert repo.publish() == 0 and (tmp_path / 'output').read_text() == output
    assert (tmp_path / 'summary').read_text().endswith('untagged-1\n' if names == '[]' else '') and len(repo.log('releases.jsonl')) == 1


@pytest.mark.parametrize('was', ['[tool.other]\nversion = "1.0.0"\n', '[project]\nversion = "1.0"\n', '[project\n'])
def test_a_pull_request_can_mend_a_version_that_cannot_be_read(repo, capsys, was):
    repo.commit('before', **{'lib/pyproject.toml': was})
    repo.push('main')
    assert repo.check() == 1 and 'FAILED: lib/pyproject.toml: ' in capsys.readouterr().out
    repo.change(lib('1.1.0'))
    assert repo.check() == 0 and '1.1.0: due when this merges' in capsys.readouterr().out


def test_the_whole_repository_as_one_line(repo, capsys, monkeypatch):
    names, real = [], rel.assets
    monkeypatch.setattr(rel, 'assets', lambda *a: [f.endswith('.gz') and names.extend(tarfile.open(f).getnames()) or f for f in real(*a)])
    repo.commit('one line', **{'.github/release-lines.toml': ONE.replace('"src/", "package.json", "CHANGES.md"', '"./"').replace('prepare', 'archive = "."\nprepare'), **tool('1.0.0')})
    repo.push('main')
    assert repo.check() == 0 and '1.0.0: there is no tag v1.0.0 yet' in capsys.readouterr().out
    assert repo.publish() == 0 and {'tool-1.0.0/README.md', 'tool-1.0.0/src/version.h'} <= set(names)
    repo.sh('git', 'fetch', '-q', '--tags')
    assert repo.check() == 0 and '1.0.0: nothing to release' in capsys.readouterr().out
    repo.change({'README.md': 'new'})
    assert repo.check() == 1 and 'FAILED: README.md, ' in capsys.readouterr().out


def test_the_order_of_versions():
    for order in ('1.0.0-alpha 1.0.0-alpha.1 1.0.0-alpha.beta 1.0.0-beta 1.0.0-beta.2 1.0.0-beta.11 1.0.0-rc.1 1.0.0 1.0.1-0 1.0.1',  # semver.org, rule 11
                  '1.0.0.dev1 1.0.0a1.dev1 1.0.0a1 1.0.0a2 1.0.0a12 1.0.0b1.dev2 1.0.0b1 1.0.0rc1 1.0.0 1.10.0a1 1.10.0'):  # the order that Python packages use
        versions = [rel.parse(text, '') for text in order.split()]
        assert sorted(reversed(versions)) == versions and len(set(versions)) == len(versions)
        assert [rel.written(v) for v in versions if not v.early] == [text for text in order.split() if re.fullmatch('[0-9.]+', text)]
    assert rel.parse('1.0.0a1', '') == rel.parse('1.0.0-alpha.1+7', '') and rel.written(rel.parse('1.0.0-rc.1+7', '')) == '1.0.0-rc.1'
    for wrong in ('1.0', '1.0.0-', '1.0.0-rc..1', '1.0.0c1', '1.0.0.post1', '1.0.0rc', 'v1.0.0', '1.0.0 rc1', '1.0.0-rc_1', '\u0661.0.0'):
        with pytest.raises(rel.Failed, match='is not a version'):
            rel.parse(wrong, '')


def test_a_pre_release(repo, capsys):
    configure(repo, 'package_version = "lib/lib.py"', 'same_version = [{ file = "lib/package.json", pattern = \'"version": "(.+)?"\' }]')
    repo.change({**lib('1.1.0rc1'), 'lib/package.json': '"version": "1.1.0-rc.1"'})
    assert repo.check() == 0 and '1.1.0rc1: due when this merges' in capsys.readouterr().out
    repo.merge()
    assert repo.publish() == 0 and repo.tags() == {'lib/v1.1.0rc1'} and repo.log('releases.jsonl')[0]['early']
    repo.change({**app('2.0.0'), '.github/release-lines.toml': SETTINGS.replace('lib 1.0.0', 'lib 1.1.0')})
    assert repo.check() == 1 and 'it requires lib 1.1.0, which lib/pyproject.toml does not reach' in capsys.readouterr().out
    repo.change({'.github/release-lines.toml': SETTINGS.replace('lib 1.0.0', 'lib 1.1.0-rc.1')})
    assert repo.check() == 1 and 'it requires lib 1.1.0-rc.1: write 1.1.0rc1, as lib/pyproject.toml and the tag do' in capsys.readouterr().out
    repo.sh('git', 'checkout', '-q', 'main')
    repo.change({**lib('1.1.0-rc.1'), '.github/release-lines.toml': SETTINGS.replace('lib/notes/', 'lib/')})
    assert repo.check() == 1 and '1.1.0-rc.1 is the same version as 1.1.0rc1' in capsys.readouterr().out
    repo.sh('git', 'checkout', '-q', 'main')
    changelog = '## 1.1.0-rc.2\n\nToo early.\n\n## 1.1.0rc1\n\nEarly.\n'
    repo.change({**lib('1.1.0'), 'lib/package.json': '"version": "1.1.0"', 'lib/CHANGELOG.md': changelog})
    assert repo.check() == 1 and 'has no section "## 1.1.0"' in capsys.readouterr().out
    repo.change({**lib('1.1.0'), 'lib/package.json': '"version": ""', 'lib/CHANGELOG.md': changelog + '\n## 1.1.0\n\nDone.\n'})
    assert repo.check() == 1 and 'lib/package.json' in capsys.readouterr().out
    repo.change({'lib/package.json': '"version": "1.1.0"'})
    assert repo.check() == 0
    repo.merge()
    assert repo.publish() == 0 and 'lib/v1.1.0' in repo.tags()
    made = repo.log('releases.jsonl')[1]
    assert not made['early'] and made['notes'].startswith('Done.')
    repo.change({**lib('1.1.0rc2'), 'lib/package.json': '"version": "1.1.0rc2"'})
    assert repo.check() == 1 and 'the version goes down, from 1.1.0 to 1.1.0rc2' in capsys.readouterr().out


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
    ('paths = ["app/"]', 'paths = ["/app/"]', "write '/app/' from the root"),
    ('paths = ["app/"]', 'paths = ["."]', 'the root itself as "./"'),
    ('guarded = ["plugins/"]', 'guarded = ["../"]', "write '../' from the root"),
    ('tag = "app"', 'tag = "App"', 'small letters'),
    ('tag = "app"', 'tag = "app/v2"', 'small letters'),
    ('tag = "app"', 'tag = "lib"', 'listed twice'),
    ('"lib 1.0.0"', '"lib"', 'write requires as'),
    ('"lib 1.0.0"', '"core 1.0.0"', 'not a line here'),
    ('archive = "lib"', 'requires = ["app 1.0.0"]', 'require each other'),
    ('guarded = ["plugins/"]', '[hooks]\nbefore = "x"', "unknown hook 'before'"),
    ('publish_at_once = ["*"]', 'publish_at_once = "ann"', 'wrong kind'),
    ('publish_at_once = ["*"]', 'publish_at_once = [true]', 'wrong kind'),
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
publish_at_once = ["*"]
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
