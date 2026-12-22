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


def test_what_is_not_a_submodule(layer, capsys):
    assert pins.main(['check', 'actions']) == 1
    assert 'is not a submodule' in capsys.readouterr().err
    assert pins.main(['set', 'common', 'nowhere']) == 1
    assert pins.main([]) == 2
