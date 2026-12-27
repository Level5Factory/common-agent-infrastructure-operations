import pytest
from conftest import load

pins = load('tools/pins.py')
USE = 'jobs:\n  a:\n    steps:\n      - uses: example/tools/actions/%s@%s # ours\n      - uses: actions/checkout@v5\n      - uses: other/example/tools@v1\n'


@pytest.fixture
def layer(box, monkeypatch):
    """A repository that mounts example/tools at common/ and names two of its actions."""
    tools = box.tmp / 'example' / 'tools'
    tools.mkdir(parents=True)
    box.sh('git', 'init', '-q', '-b', 'main', cwd=tools)

    def release(name):
        (tools / 'actions' / name).mkdir(parents=True)
        (tools / 'actions' / name / 'action.yml').write_text('name: x\n')
        box.sh('git', 'add', '-A', cwd=tools)
        box.sh('git', 'commit', '-qm', name, cwd=tools)
        return box.sh('git', 'rev-parse', 'HEAD', cwd=tools).strip()

    for n, (key, value) in enumerate({'protocol.file.allow': 'always', 'uploadpack.allowAnySHA1InWant': 'true'}.items()):
        monkeypatch.setenv('GIT_CONFIG_KEY_%d' % n, key)
        monkeypatch.setenv('GIT_CONFIG_VALUE_%d' % n, value)
    monkeypatch.setenv('GIT_CONFIG_COUNT', '2')
    box.release, box.first = release, release('one')
    box.sh('git', 'submodule', '--quiet', 'add', str(tools), 'common')
    box.commit('layer', **{'.github/workflows/a.yml': USE % ('one', box.first), 'actions/b/action.yaml': USE % ('one', box.first),
                           'README.md': 'Write example/tools/actions/one@COMMIT.\n'})
    return box


def test_all_the_same(layer, capsys):
    assert pins.main(['check', 'common/']) == 0
    assert 'in 2 file(s)' in capsys.readouterr().out


@pytest.mark.parametrize('name, ref, why', [('one', 'main', 'a.yml:4: example/tools/actions/one is at main'), ('one', 'b' * 40, 'is at bbb'),
                                            ('gone', None, 'actions/gone is not in common')])
def test_a_mention_that_is_wrong(layer, capsys, name, ref, why):
    layer.commit('change', **{'.github/workflows/a.yml': USE % (name, ref or layer.first)})
    assert pins.main(['check', 'common']) == 1
    assert why in capsys.readouterr().err


def test_everything_moves_together(layer):
    second = layer.release('two')
    layer.write('.github/workflows/new.yml', USE % ('two', 'COMMIT'))
    (layer.clone / 'actions/b/action.yaml').rename(layer.clone / 'actions/b/action.yml')
    assert pins.main(['set', 'common', 'main']) == 0
    assert pins.commit_of('common') == second
    assert (layer.clone / '.github/workflows/a.yml').read_text() == USE % ('one', second)
    assert (layer.clone / '.github/workflows/new.yml').read_text() == USE % ('two', second)
    (layer.clone / '.github/workflows/new.yml').unlink()
    assert pins.main(['set', 'common', layer.first]) == 0
    assert (layer.clone / 'actions/b/action.yml').read_text() == USE % ('one', layer.first)


def test_how_far_behind(layer, capsys):
    def said(*branch):
        assert pins.main(['behind', 'common/', *branch]) == 0
        return capsys.readouterr().out.replace(layer.first, 'FIRST').strip()

    assert said() == 'common is at FIRST, level with the default branch.'
    layer.release('two')
    assert said() == 'common is at FIRST, 1 commit behind the default branch.'
    layer.release('three')
    assert said() == 'common is at FIRST, 2 commits behind the default branch.'
    layer.sh('git', 'branch', 'calm', 'HEAD~1', cwd=layer.tmp / 'example/tools')
    assert said('calm') == 'common is at FIRST, 1 commit behind calm.'
    assert pins.commit_of('common') == layer.first == layer.sh('git', '-C', 'common', 'rev-parse', 'HEAD').strip()
    assert layer.sh('git', 'status', '--porcelain') == ''


def test_a_commit_that_the_branch_lacks(layer, capsys):
    second, tools = layer.release('two'), layer.tmp / 'example/tools'
    assert pins.main(['set', 'common', second]) == 0
    layer.sh('git', 'reset', '-q', '--hard', layer.first, cwd=tools)
    capsys.readouterr()
    assert pins.main(['behind', 'common']) == 0
    assert capsys.readouterr().out == 'common is at %s, level with the default branch. That branch lacks 1 commit of it.\n' % second


def test_a_submodule_without_its_older_commits(layer, capsys):
    """A branch that began before the commit of the submodule and was merged after it: only two commits are missing."""
    tools = layer.tmp / 'example/tools'
    second = layer.release('two')
    layer.sh('git', 'checkout', '-q', '-b', 'side', layer.first, cwd=tools)
    layer.release('three')
    layer.sh('git', 'checkout', '-q', 'main', cwd=tools)
    layer.sh('git', 'merge', '-q', '--no-edit', 'side', cwd=tools)
    layer.sh('git', 'submodule', 'deinit', '-q', '-f', 'common')
    for command in (['init', '-q'], ['remote', 'add', 'origin', str(tools)], ['fetch', '-q', '--depth', '1', 'origin', second], ['checkout', '-q', second]):
        layer.sh('git', *command, cwd=layer.clone / 'common')
    layer.sh('git', 'add', 'common')
    assert pins.main(['behind', 'common', 'main']) == 0
    assert ', 2 commits behind main.' in capsys.readouterr().out


def test_a_folder_that_is_empty_or_old(layer, capsys):
    second = layer.release('two')
    layer.sh('git', 'update-index', '--cacheinfo', '160000,%s,common' % ('c' * 40))
    assert pins.main(['behind', 'common']) == 1
    assert 'Run git submodule update' in capsys.readouterr().err
    layer.sh('git', 'reset', '-q')
    layer.sh('git', 'submodule', 'deinit', '-q', '-f', 'common')
    before = layer.sh('git', 'rev-parse', '--abbrev-ref', 'HEAD')
    for command in (['behind', 'common'], ['set', 'common', second]):
        assert pins.main(command) == 1
        assert 'common is empty' in capsys.readouterr().err
    assert layer.sh('git', 'rev-parse', '--abbrev-ref', 'HEAD') == before


def test_what_is_not_a_submodule(layer, capsys):
    assert pins.main(['check', 'actions']) == 1
    assert 'is not a submodule' in capsys.readouterr().err
    assert pins.main(['set', 'common', 'nowhere']) == 1
    assert pins.main([]) == 2
