"""actions/release/builds.py on real repositories: each rule breaks once, and a build that keeps them goes all the way to its release."""
import os
import re
import tarfile
import tomllib

import pytest
from conftest import ROOT, load

builds = load('actions/release/builds.py')
rel = load('actions/release/release.py')

LINES = '''
publish_at_once = ["*"]
[[line]]
tag = "app"
title = "The app"
paths = ["app/", "shared.txt"]
version = "app/VERSION"
changelog = "app/CHANGELOG.md"
unversioned = ["app/runs/"]
requires = ["lib 1.0.0"]
[line.extra.builds]
file = "app/runs/BUILD"
folder = "app/runs"
archive = "old"
requires_file = "app/NEEDS"

[[line]]
tag = "lib"
title = "The library"
paths = ["lib/"]
version = "lib/VERSION"
changelog = "lib/CHANGELOG.md"
'''


@pytest.fixture
def repo(box, monkeypatch, capsys):
    monkeypatch.setenv('RELEASE_BASE', 'origin/main')

    def run(*args):
        code = builds.main(list(args))
        got = capsys.readouterr()
        return code, got.out + got.err

    def record(number, version='1.0.0', of='', message='the record'):
        """Commit the record of a build of the code as it stands."""
        commit, tree = box.sh('git', 'rev-parse', 'HEAD', 'HEAD' + (':' + of if of else '^{tree}')).split()
        names = 'Verified commit `%s` (tree `%s`%s).' % (commit[:10], tree[:10], ' of `%s`' % of if of else '')
        return box.commit(message, **{'app/runs/BUILD': '%s+%s\n' % (version, number), 'app/runs/README.md': names, 'app/runs/full.log': number})

    def merged():
        box.sh('git', 'push', '-q', 'origin', 'HEAD:main')
        box.sh('git', 'fetch', '-q', '--prune', 'origin')

    box.run, box.record, box.merged = run, record, merged
    box.commit('first', **{'.github/release-lines.toml': LINES, 'app/VERSION': '1.0.0\n', 'app/CHANGELOG.md': '## 1.0.0\n\nThe start.\n',
                           'app/main.py': 'one', 'app/NEEDS': '# built with\nlib 1.0.0\n', 'shared.txt': 'all', 'README.md': 'hello',
                           'lib/VERSION': '1.0.0\n', 'lib/CHANGELOG.md': '## 1.0.0\n\nThe start.\n'})
    box.push('main')
    return box


@pytest.fixture
def built(repo):
    """Build 0001 is on main, tagged, and its branch is gone."""
    assert repo.run('take', 'app')[0] == 0
    repo.record('0001')
    repo.sh('git', 'fetch', '-q', 'origin')
    assert repo.run('check')[0] == 0
    repo.merged()
    assert repo.run('publish')[0] == 0
    repo.sh('git', 'fetch', '-q', '--prune', '--tags', 'origin')
    return repo


def taken(repo, number):
    assert repo.run('take', 'app')[1].startswith('took build %s of app' % number)
    repo.sh('git', 'fetch', '-q', 'origin')


def refused(repo, why):
    code, out = repo.run('check')
    assert code == 1 and why in out, out


# ---- numbers ----------------------------------------------------------------------------------------------------------
def test_each_build_takes_a_number_of_its_own(repo):
    taken(repo, '0001')
    taken(repo, '0002')
    assert repo.remote_branches() == {'main', 'build/app/0001', 'build/app/0002'}
    repo.sh('git', 'push', '-q', 'origin', 'main:refs/tags/app/build-0041')
    taken(repo, '0042')
    repo.write('app/runs/BUILD', '1.0.0+0099\n')
    taken(repo, '0100')


def test_two_that_take_a_number_at_the_same_moment_get_two(repo, monkeypatch):
    real, seen = builds.remote, [{}]        # the first look comes before the other has pushed
    repo.sh('git', 'push', '-q', 'origin', 'main:refs/heads/build/app/0001')
    monkeypatch.setattr(builds, 'remote', lambda *p: seen.pop() if seen else real(*p))
    taken(repo, '0002')


def test_a_number_has_its_digits_and_no_more(repo):
    repo.write('.github/release-lines.toml', LINES.replace('archive = "old"', 'digits = 1\nbranch = "b/{number}-{line}"\ntag = "{line}.{number}"'))
    repo.sh('git', 'push', '-q', 'origin', 'main:refs/tags/app.8')
    assert repo.run('take', 'app')[0] == 0 and 'b/9-app' in repo.remote_branches()
    code, out = repo.run('take', 'app')
    assert code == 1 and 'raise `digits`' in out


# ---- builds that run --------------------------------------------------------------------------------------------------
def test_an_open_build_is_named_until_it_ends(repo):
    assert repo.run('open') == (0, 'no verification build is open\n')
    taken(repo, '0001')
    taken(repo, '0002')
    assert repo.run('open') == (1, 'build/app/0001 has not ended\nbuild/app/0002 has not ended\n')
    assert repo.run('end', 'app', '1')[0] == 0
    assert 'already' in repo.run('end', 'app', '0001')[1]
    assert repo.run('open') == (1, 'build/app/0002 has not ended\n')
    assert repo.run('open', '--but', 'build/app/0002')[0] == 0
    assert repo.run('end', 'app', '0003') == (1, 'builds: there is no branch build/app/0003\n')


def test_only_the_sign_of_this_very_build_ends_it(repo):
    repo.commit('release build app/0002')
    repo.push('HEAD:refs/heads/build/app/0001')
    repo.commit('release build app/00012')
    repo.push('HEAD:refs/heads/build/app/0003')
    assert repo.run('open')[1].count('has not ended') == 2


def test_the_end_of_a_build_keeps_its_files_and_an_unknown_answer_is_no_good_news(repo):
    taken(repo, '0001')
    repo.sh('git', 'checkout', '-q', 'build/app/0001')
    repo.commit('half a build', **{'app/new.py': 'two'})
    repo.push('HEAD:refs/heads/build/app/0001')
    assert repo.run('end', 'app', '1')[0] == 0
    assert repo.sh('git', 'show', 'build/app/0001:app/new.py', cwd=repo.remote) == 'two'
    repo.sh('git', 'remote', 'set-url', 'origin', str(repo.tmp / 'nowhere'))
    assert repo.run('open')[0] == 1


def test_a_build_that_verifies_nothing_holds_no_merge(repo):
    repo.write('.github/release-lines.toml', LINES.replace('folder = "app/runs"\narchive = "old"\n', ''))
    taken(repo, '0001')
    assert repo.run('open')[0] == 0


# ---- the check of a pull request --------------------------------------------------------------------------------------
def test_a_build_that_keeps_the_rules_passes_and_so_does_what_comes_after(built):
    built.commit('elsewhere', **{'README.md': 'more', 'lib/new.py': 'x'})
    code, out = built.run('check')
    assert code == 0 and '1.0.0+0001: as before' in out and 'nothing in the line has changed' in out


def test_code_that_changed_after_the_build_is_refused(built):
    built.commit('code', **{'app/main.py': 'two'})
    refused(built, 'app/main.py changed since')
    built.sh('git', 'reset', '-q', '--hard', 'origin/main')
    built.commit('code in another place of the line', **{'shared.txt': 'some'})
    refused(built, 'shared.txt changed since')


@pytest.mark.parametrize('number, version, why', [('0001', '1.1.0', 'its number must be higher'), ('0002', '0.9.0', 'the build goes down'),
                                                  ('0003', '1.0.0', 'nobody took the number'), ('02', '1.0.0', 'with 4 digits')])
def test_the_rules_of_a_new_number(built, number, version, why):
    taken(built, '0002')
    built.record(number, version)
    refused(built, why)


def test_the_record_changes_only_with_a_new_build(built):
    built.commit('nicer words', **{'app/runs/full.log': 'all was well'})
    refused(built, 'changed without a new build: app/runs/full.log')
    built.sh('git', 'rm', '-qr', 'app/runs')
    built.commit('gone')
    refused(built, 'changed without a new build')


def test_the_record_has_to_name_the_code(built):
    taken(built, '0002')
    built.commit('words only', **{'app/runs/BUILD': '1.0.0+0002\n', 'app/runs/README.md': 'All is well.'})
    refused(built, 'does not say which code')
    built.commit('another tree', **{'app/runs/README.md': 'commit `1234567` (tree `1234567`)'})
    refused(built, 'which no commit of this history has')
    built.commit('a part of the line', **{'app/runs/README.md': 'commit `1234567` (tree `1234567` of `app`)'})
    refused(built, 'does not hold all paths')
    built.commit('no comparison', **{'.github/release-lines.toml': LINES.replace('archive = "old"', 'record = ""')})
    code, out = built.run('check')
    assert code == 0 and 'Nothing says which code the build verified' in out


def test_the_tree_of_a_folder_survives_a_merge_elsewhere_and_that_of_a_commit_does_not(repo):
    repo.commit('settings', **{'.github/release-lines.toml': LINES.replace(', "shared.txt"', '')})
    repo.merged()
    for number, of, code in (('0001', '', 1), ('0002', 'app', 0)):
        taken(repo, number)
        repo.sh('git', 'checkout', '-q', '-B', 'topic', 'origin/main')
        repo.commit('code', **{'app/main.py': number})
        repo.record(number, of=of)
        repo.sh('git', 'checkout', '-q', '-B', 'other', 'origin/main')
        repo.commit('elsewhere', **{'README.md': number})
        repo.merged()
        repo.sh('git', 'rebase', '-q', 'origin/main', 'topic')
        assert repo.run('check')[0] == code


def test_after_a_merge_as_one_commit_the_build_still_stands_for_its_code(repo):
    taken(repo, '0001')
    repo.sh('git', 'checkout', '-q', '-b', 'topic')
    repo.commit('code', **{'app/main.py': 'two'})
    repo.record('0001')
    repo.sh('git', 'checkout', '-q', 'main')
    repo.sh('git', 'merge', '-q', '--squash', 'topic')
    repo.commit('one commit')
    repo.merged()
    assert repo.run('publish')[0] == 0
    repo.commit('elsewhere', **{'README.md': 'more'})
    code, out = repo.run('check')
    assert code == 0 and 'is not in this history' in out
    repo.commit('code', **{'app/main.py': 'three'})
    repo.commit('touch the number', **{'app/runs/BUILD': '1.0.0+0009\n'})
    repo.commit('and put it back', **{'app/runs/BUILD': '1.0.0+0001\n'})
    refused(repo, 'app/main.py changed since')


def test_the_build_says_what_it_was_made_with(built):
    built.commit('other words', **{'app/NEEDS': 'lib 0.9.0\n'})
    refused(built, 'does not name the same versions')


def test_a_shallow_clone_and_a_missing_base_are_no_good_news(built, monkeypatch):
    built.sh('git', 'clone', '-q', '--depth=1', 'file://' + str(built.remote), str(built.tmp / 'shallow'))
    monkeypatch.chdir(built.tmp / 'shallow')
    refused(built, 'shallow history')
    monkeypatch.delenv('RELEASE_BASE')
    assert built.run('check')[0] == 1


# ---- the default branch -----------------------------------------------------------------------------------------------
def test_a_build_gets_its_tag_and_its_branch_goes(built):
    assert built.remote_branches() == {'main'}
    assert built.sh('git', 'rev-parse', 'app/build-0001', cwd=built.remote) == built.sh('git', 'rev-parse', 'main')
    assert built.run('publish') == (0, '')


def test_no_branch_goes_that_holds_work_or_a_number_that_can_be_taken(built):
    def branch(number, files, ended=True):
        built.sh('git', 'checkout', '-q', '-B', 'tmp', 'main')
        built.commit('work', **files)
        built.sh('git', 'push', '-q', 'origin', 'HEAD:refs/heads/build/app/' + number)
        assert not ended or built.run('end', 'app', number)[0] == 0
        built.sh('git', 'checkout', '-q', 'main')

    branch('0002', {})
    branch('0003', {'README.md': 'nowhere else'})
    branch('0004', {}, ended=False)
    branch('0005', {'README.md': 'picked'})
    branch('0007', {})
    picked = built.sh('git', 'rev-parse', 'refs/heads/build/app/0005~1', cwd=built.remote)
    built.sh('git', 'push', '-q', 'origin', 'main:refs/heads/build/app/0006', 'main:refs/heads/build/app/notes')
    built.sh('git', 'fetch', '-q', 'origin')
    built.commit('code', **{'app/main.py': 'two'})
    built.sh('git', 'cherry-pick', picked)
    built.record('0006')
    built.merged()
    code, out = built.run('publish')
    assert code == 0 and 'build/app/0003 stays, though its build is over: 1 of its commits' in out
    assert built.remote_branches() == {'main', 'build/app/0003', 'build/app/0004', 'build/app/0007', 'build/app/notes'}


def submodule(box, letter):
    box.sh('git', 'update-index', '--add', '--cacheinfo', '160000,%s,s' % (letter * 40))
    box.sh('git', 'commit', '-qm', 'moved to ' + letter)


def test_work_that_only_moves_spaces_or_a_submodule_stays(built):
    built.commit('code', **{'app/main.py': 'if x:\n    y\nz\n', '.gitmodules': '[submodule "s"]\npath = s\nurl = ./s\nignore = all\n'})
    submodule(built, 'a')
    built.merged()
    for number, files in (('0002', {'app/main.py': 'if x:\n    y\n    z\n'}), ('0003', {})):
        built.sh('git', 'checkout', '-q', '-B', 'tmp', 'main')
        if not files:
            submodule(built, 'b')
        else:
            built.commit('work', **files)
        built.sh('git', 'push', '-q', 'origin', 'HEAD:refs/heads/build/app/' + number)
        assert built.run('end', 'app', number)[0] == 0
        built.sh('git', 'checkout', '-q', '-f', 'main')
    built.commit('the same but for the spaces', **{'app/main.py': 'if x:\n    y\n  z\n'})
    submodule(built, 'c')
    built.record('0004')
    built.merged()
    built.sh('git', 'fetch', '-q', 'origin')
    assert built.run('publish')[0] == 0
    assert {'build/app/0002', 'build/app/0003'} <= built.remote_branches()


def test_a_line_may_keep_its_builds_in_its_version_file(repo):
    repo.write('.github/release-lines.toml', LINES.split('[line.extra.builds]')[0].replace('requires = ["lib 1.0.0"]', '')
               + '[line.extra.builds]\nfile = "app/VERSION"\n' + LINES[LINES.index('[[line]]\ntag = "lib"'):])
    repo.commit('settings')
    repo.sh('git', 'push', '-q', 'origin', 'HEAD:main')
    repo.sh('git', 'fetch', '-q', 'origin')
    assert repo.run('check') == (0, repo.run('check')[1]) and 'no build yet' in repo.run('check')[1]
    assert repo.run('take', 'app')[0] == 0


def test_a_version_needs_its_verification_build_before_its_release(built):
    assert built.run('line', 'app') == (0, 'Verified by build 0001 (`app/runs/`).\n')
    built.commit('raise', **{'app/VERSION': '1.1.0\n'})
    code, out = built.run('line', 'app')
    assert code == 1 and 'The last build is of 1.0.0, not of 1.1.0.' in out
    built.sh('git', 'tag', 'app/v1.1.0')
    assert built.run('line', 'app')[0] == 0


def test_the_release_action_runs_it_all(repo, capsys):
    hooks = '[hooks]\ncheck = \'python3 "$RELEASE_ACTION/builds.py" check\'\npublish = \'python3 "$RELEASE_ACTION/builds.py" publish\'\n'
    file = repo.tmp / 'out' / 'verification.tar.gz'
    line = 'check = \'python3 "$RELEASE_ACTION/builds.py" line app\'\nprepare = \'python3 "$RELEASE_ACTION/builds.py" pack app %s\'\nassets = ["%s"]\n' % (file, file)
    taken(repo, '0001')
    repo.sh('git', 'mv', '.github/release-lines.toml', '.github/lines.toml')        # the action tells where its settings are
    repo.commit('settings', **{'.github/lines.toml': LINES.replace('[line.extra', line + '[line.extra') + hooks, 'app/runs/old/0000/full.log': 'old'})
    repo.record('0001')
    repo.write('app/runs/not-in-git.log', 'private')
    assert rel.main(['--config', '.github/lines.toml', 'check', 'origin/main']) == 0, capsys.readouterr()
    repo.merged()
    assert rel.main(['--config', '.github/lines.toml', 'publish']) == 0, capsys.readouterr()
    made = {r['tag']: r for r in repo.log('releases.jsonl')}
    assert 'Verified by build 0001' in made['app/v1.0.0']['notes'] and made['app/v1.0.0']['files'] == ['app-1.0.0-verification.tar.gz']
    assert 'app/build-0001' in repo.sh('git', 'tag', cwd=repo.remote).split()
    with tarfile.open(file) as t:
        assert sorted(t.getnames()) == ['build-0001/BUILD', 'build-0001/README.md', 'build-0001/full.log']


# ---- settings ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('old, new, why', [
    ('archive', 'archiv', "unknown key 'archiv'"), ('"old"', '7', 'wrong kind'), ('archive = "old"', 'digits = true', 'wrong kind'),
    ('file = "app/runs/BUILD"', '', 'file is missing'), ('"app/runs/BUILD"', '"app/BUILD"', 'put file into the folder'),
    ('archive = "old"', 'digits = 0', 'from 1 to 12'), ('archive = "old"', 'branch = "build/{line}"', 'hold {number} once'),
    ('folder = "app/runs"', 'folder = "app"', 'one of its own'), ('"old"', '"../lib"', 'from the folder of the build'), ('tag = "app"', 'tag = "App"', 'small letters'),
    ('folder = "app/runs"', '', 'need a folder'), ('changelog = "lib/CHANGELOG.md"', 'changelog = "c"\nextra = { builds = { file = "f", branch = "build/app/{number}" } }', 'put {line} into it')])
def test_settings_that_cannot_be_used_are_refused(repo, old, new, why):
    repo.write('.github/release-lines.toml', LINES.replace(old, new))
    code, out = repo.run('open')
    assert code == 2 and why in out, out


def test_the_guide_names_every_setting_and_the_example_can_be_used(box):
    with open(ROOT + '/docs/numbered-builds.md', encoding='utf-8') as f:
        guide = f.read()
    assert set(re.findall(r'(?m)^\| `(\w+)` \|', guide)) == set(builds.KEYS)
    (ln,) = builds.settings(ROOT + '/examples/numbered-builds.toml')
    assert ln['builds']['folder'] == 'app/verification/' and os.path.dirname(ln['builds']['file']) + '/' == ln['builds']['folder']
    with open(ROOT + '/examples/numbered-builds.toml', 'rb') as f:
        assert set(tomllib.load(f)['hooks']) == set(rel.HOOKS)
