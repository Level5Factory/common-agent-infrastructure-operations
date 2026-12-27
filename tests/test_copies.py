import tomllib

import pytest
from conftest import ROOT, load

copies = load('tools/copies.py')


@pytest.fixture
def source(box):
    """Commit files to the repository that the copies come from."""
    folder = box.tmp / 'source'
    box.sh('git', 'init', '-q', '-b', 'main', str(folder), cwd=box.tmp)

    def commit(**files):
        for name, text in files.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())
        box.sh('git', 'add', '-A', cwd=folder)
        box.sh('git', 'commit', '-q', '--allow-empty', '-m', 'x', cwd=folder)
        return box.sh('git', 'rev-parse', 'HEAD', cwd=folder)

    commit.folder = folder
    commit(**{'SECURITY.md': 'Write to us.\n', 'flows/checks.yml': 'on: push\n', 'rules.md': 'Be kind.\n\nBe brief.\n'})
    return commit


@pytest.fixture
def said(box, capsys):
    def run(*args):
        capsys.readouterr()
        code = copies.main(list(args))
        got = capsys.readouterr()
        return code, got.out + got.err

    return run


AGENTS = '# Mine\r\n<!-- copied from shared: rules.md -->\r\nold\r\n<!-- end of shared: rules.md -->\r\nLast.\r\n'


@pytest.fixture
def settings(box, source, said):
    """Three copies of the source, as `update` makes them."""
    box.write('copies.toml', '# what we share\n[shared]\nfrom = "%s" # here\ncommit = ""\nfiles = ["SECURITY.md", "flows/checks.yml -> a/b/checks.yml"]\n'
              'blocks = ["rules.md -> AGENTS.md"]\n' % source.folder)
    (box.clone / 'AGENTS.md').write_bytes(AGENTS.encode())
    assert said('check')[0] == 2
    assert said('update')[0] == 1  # `old` stands in the block
    assert said('update', '--overwrite')[0] == 0
    return lambda: (box.clone / 'copies.toml').read_text()


def test_the_first_update_makes_the_copies_and_notes_the_commit(box, source, settings, said):
    commit = box.sh('git', 'rev-parse', 'HEAD', cwd=source.folder)
    assert settings().startswith('# what we share\n[shared]\nfrom = "%s" # here\ncommit = "%s"\nfiles' % (source.folder, commit))
    assert (box.clone / 'a/b/checks.yml').read_text() == 'on: push\n'
    assert (box.clone / 'AGENTS.md').read_bytes().decode() == AGENTS.replace('old', 'Be kind.\r\n\r\nBe brief.')
    assert said('check') == said('check', '--latest') == (0, 'Every copy is as in its source.\n')


@pytest.mark.parametrize('change, problem', [
    (lambda c: (c / 'SECURITY.md').write_text('Write to me.\n'), 'SECURITY.md: differs'),
    (lambda c: (c / 'SECURITY.md').unlink(), 'SECURITY.md: is missing'),
    (lambda c: (c / 'SECURITY.md').chmod(0o755), 'SECURITY.md: should not be executable'),
    (lambda c: (c / 'AGENTS.md').write_text(AGENTS), 'AGENTS.md (rules.md): differs'),
    (lambda c: (c / 'AGENTS.md').write_text('# Mine\n'), 'one line with `copied from shared: rules.md`, and after it one with `end of shared: rules.md`')])
def test_a_copy_that_is_not_as_in_the_source_is_named(box, settings, said, change, problem):
    change(box.clone)
    code, out = said('check')
    assert code == 1 and problem in out and '1 of 3 copies' in out


def test_a_change_in_the_source_counts_only_once_it_is_asked_for(box, source, settings, said):
    before = settings()
    source(**{'other.md': 'x'})
    assert said('check', '--latest')[0] == 0  # newer, but none of the copies is
    source(**{'rules.md': 'Be bold.\n'})
    assert said('check')[0] == 0
    code, out = said('check', '--latest')
    assert code == 1 and 'AGENTS.md (rules.md): shared has a newer version' in out and '1 of 3' in out
    assert said('update', 'shared') == (0, 'AGENTS.md (rules.md): updated\n1 of 3 copies were updated.\n')
    assert 'Be bold.' in (box.clone / 'AGENTS.md').read_text() and settings() != before
    assert said('update', '--to', tomllib.loads(before)['shared']['commit'])[0] == 0 and settings() == before


def test_an_update_loses_no_change_that_was_made_here(box, source, settings, said):
    source(**{'SECURITY.md': 'Call us.\n', 'rules.md': 'Be bold.\n'})
    box.write('SECURITY.md', 'Write to me.\n')
    before = settings(), (box.clone / 'AGENTS.md').read_bytes()
    code, out = said('update')
    assert code == 1 and 'SECURITY.md: was changed here' in out and before == (settings(), (box.clone / 'AGENTS.md').read_bytes())
    box.write('SECURITY.md', 'Call us.\n')  # the same change went to the source
    assert said('update')[0] == 0
    box.write('SECURITY.md', 'Write to me.\n')
    assert said('update')[0] == 1 and said('update', '--overwrite')[0] == 0 and said('check')[0] == 0


def test_a_file_that_was_there_first_is_not_replaced(box, source, settings, said):
    box.write('copies.toml', settings().replace('"SECURITY.md"', '"SECURITY.md -> README.md"').replace(tomllib.loads(settings())['shared']['commit'], ''))
    box.write('README.md', 'mine')
    assert said('update')[0] == 1 and (box.clone / 'README.md').read_text() == 'mine'


def test_a_file_that_the_source_got_later_is_not_replaced_either(box, source, settings, said):
    source(**{'new.md': 'theirs'})
    box.write('copies.toml', settings().replace('"SECURITY.md"', '"SECURITY.md", "new.md"'))
    box.write('new.md', 'mine')
    code, out = said('update')
    assert code == 1 and 'new.md: was changed here, or never came from shared' in out and '--overwrite' in out
    assert said('update', '--overwrite')[0] == 0 and (box.clone / 'new.md').read_text() == 'theirs'


def test_the_settings_keep_their_line_ends(box, source, settings, said):
    path = box.clone / 'copies.toml'
    path.write_bytes(path.read_bytes().replace(b'\n', b'\r\n'))
    before, old, new = path.read_bytes(), tomllib.loads(settings())['shared']['commit'], source()
    assert said('update')[0] == 0 and path.read_bytes() == before.replace(old.encode(), new.encode())


def test_a_block_goes_only_between_its_marks(box, settings, said):
    path = box.clone / 'AGENTS.md'
    path.write_bytes(AGENTS.replace('old\r\n', '').encode())
    assert said('update')[0] == 0 and said('check')[0] == 0  # nothing stood there, so nothing is lost
    first, second = 'x # copied from shared: rules.md', '# end of shared: rules.md'
    for text in (first, second + '\n' + first, first + '\n' + first + '\n' + second, first + '.bak\n' + second, None):
        path.unlink() if text is None else path.write_text(text)
        code, out = said('update', '--overwrite')
        assert code == 1 and 'AGENTS.md (rules.md): ' in out and '--overwrite' not in out and (text is None or path.read_text() == text)


def test_the_right_to_run_goes_along(box, source, settings, said):
    (source.folder / 'SECURITY.md').chmod(0o755)
    source()
    assert said('update')[0] == 0 and (box.clone / 'SECURITY.md').stat().st_mode & 0o111 == 0o111


def test_line_ends_that_git_changes_here_make_no_difference(box, settings, said):
    (box.clone / 'SECURITY.md').write_bytes(b'Write to us.\r\n')
    assert said('check')[0] == 1
    box.write('.gitattributes', '/SECURITY.md text eol=crlf\n')
    assert said('check')[0] == 0


def test_the_source_may_be_a_submodule_and_a_hook_may_ask(box, source, settings, said, monkeypatch):
    box.sh('git', 'clone', '-q', '--depth', '1', 'file://%s' % source.folder, 'helpers')  # as actions/checkout does it
    box.write('copies.toml', settings().replace(str(source.folder), 'helpers'))
    source(**{'rules.md': 'Be bold.\n'})
    assert said('check', '--latest')[0] == 0
    box.sh('git', '-C', 'helpers', 'pull', '-q')
    monkeypatch.setenv('GIT_DIR', str(box.clone / '.git'))
    monkeypatch.setenv('GIT_INDEX_FILE', str(box.clone / '.git' / 'index'))
    assert said('check', '--latest')[0] == 1 and said('update')[0] == 0 and said('check', '--latest')[0] == 0
    assert not (box.clone / '.git' / 'shallow').exists()  # nothing was fetched into this repository


@pytest.mark.parametrize('old, new, why', [
    ('"SECURITY.md"', '"../SECURITY.md"', 'outside'), ('"SECURITY.md"', '"SECURITY.md -> .git/config"', 'outside'), ('"SECURITY.md"', '"SECURITY.md -> /tmp/x"', 'outside'),
    ('"SECURITY.md"', '"SECURITY.md -> link/x"', 'behind a link'), ('"SECURITY.md"', '"flows"', 'is no file here'), ('"SECURITY.md"', '"SECURITY.md -> a"', 'is a folder'),
    ('"SECURITY.md"', '"SECURITY.md ->"', 'is not `path`'), ('"SECURITY.md"', '"SECURITY.md -> AGENTS.md"', 'two sources for AGENTS.md'),
    ('"SECURITY.md"', '"SECURITY.md", "rules.md -> SECURITY.md"', 'two sources for SECURITY.md'), ('files', 'file', 'file'), ('"SECURITY.md"', '1', 'no text'), ('"SECURITY.md"', '"flows/ -> b"', 'for a folder'),
    ('"SECURITY.md"', '"SECURITY.md -> new/"', 'for a folder'), ('"SECURITY.md"', '"./flows/checks.yml"', 'has no file'), ('"SECURITY.md"', '"SECURITY.md -> .GIT/x"', 'outside'), ('from', '#', 'needs `from`'),
    ('commit = "', 'commit = "main', 'a full commit'), ('[shared]', '[a.b]', 'needs `from`'), ('[shared]', 'x = [', 'copies.toml'), ('from = "', 'from = "/nowhere', 'git fetch')])
def test_settings_that_are_wrong_check_nothing(box, settings, said, old, new, why):
    (box.clone / 'link').symlink_to(box.tmp)
    box.write('copies.toml', settings().replace(old, new, 1))
    code, out = said('check')
    assert code == 2 and why.replace('is no file here', 'has no file flows') in out


def test_an_update_needs_a_place_for_the_commit_and_a_name_that_is_there(box, settings, said):
    assert said('update', 'other')[0] == 2
    box.write('copies.toml', settings().replace('commit =', '# commit ='))
    code, out = said('update')
    assert code == 2 and 'needs a line `commit = ""`' in out


def test_the_example_in_the_guide_can_be_read(box):
    with open(ROOT + '/docs/copies.md', encoding='utf-8') as f:
        guide = f.read()
    box.write('copies.toml', guide.partition('```toml\n')[2].partition('```')[0])
    _, sources = copies.read('copies.toml', '')
    assert [c.name for c in sources[0].copies] == ['SECURITY.md', '.github/workflows/checks.yml', 'AGENTS.md (rules/agents.md)']
    assert all(mark in guide for mark in sources[0].copies[2].marks())
