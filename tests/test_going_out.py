"""tools/going_out.py: what a push makes public is in the packet, and nothing else than what was read goes out."""
import base64
import json
import os
import re
import subprocess
import sys

import pytest
from conftest import ROOT, load
from test_leaks import hook, private  # noqa: F401

out = load('tools/going_out.py')
PICTURE = '\0PNG not for the eyes of a text reader'


@pytest.fixture
def go(box, private, capfd):  # noqa: F811
    """A public repository with one commit, a list, and the tool: (code, what it says)."""
    private('heron')
    box.commit('start', **{'a.txt': 'one\ntwo\n'})
    box.push('main')
    box.sh('git', 'checkout', '-q', '-b', 'topic')

    def run(*args):
        capfd.readouterr()
        code = out.main([str(a) for a in args])
        return code, ''.join(capfd.readouterr())
    return run


def text(folder, name='commits.txt'):
    return (folder / 'out' / name).read_text()


def answer(folder, author='clean', reader='clean'):
    name = re.search('`clean (.*?)`', (folder / 'BRIEF.md').read_text())[1]
    for who, said in (('author', author), ('reader', reader)):
        (folder / (who + '.md')).write_text('%s %s\n' % (said, name))


def have_read(go, box, *args, name='p'):
    folder = box.tmp / name
    assert go('packet', folder, *args)[0] == 0 and folder.is_dir()
    answer(folder)
    assert go('passed', folder)[0] == 0
    return folder


def verifier(box):
    return hook(box, '#!/bin/sh\nexec %s %s/tools/going_out.py --push "$@"\n' % (sys.executable, ROOT))


def test_a_push_waits_for_both_readers_and_a_rebase_for_none(go, box):
    push = verifier(box)
    box.commit('add b', **{'b.txt': 'b\n'})
    refused = push('topic')
    assert refused.returncode and 'nobody has read the name refs/heads/topic, commit ' in refused.stderr
    have_read(go, box)
    box.sh('git', 'checkout', '-q', 'main')
    box.commit('meanwhile', **{'c.txt': 'c\n'})
    box.sh('git', 'push', '-q', '--no-verify', 'origin', 'main')
    box.sh('git', 'checkout', '-q', 'topic')
    box.sh('git', 'rebase', '-q', 'main', GIT_COMMITTER_DATE='@1700000000 +0000')
    done = push('topic')
    assert done.returncode == 0, done.stderr
    box.commit('add d', **{'d.txt': 'd\n'})
    assert push('topic').returncode and go('packet', box.tmp / 'q')[0] == 0
    assert 'add d' in text(box.tmp / 'q') and 'add b' not in text(box.tmp / 'q') and 'the name' not in text(box.tmp / 'q')


def test_a_commit_on_a_file_that_is_another_one_now_is_read_again(go, box):
    box.commit('last', **{'a.txt': 'one\ntwo\nthree\n'})
    have_read(go, box)
    box.sh('git', 'checkout', '-q', 'main')
    box.commit('meanwhile', **{'a.txt': 'who left us:\none\ntwo\n'})
    box.push('main')
    box.sh('git', 'rebase', '-q', 'main', 'topic')
    assert go('packet', box.tmp / 'q')[0] == 0 and '+three' in text(box.tmp / 'q')


def test_the_packet_holds_all_that_goes_out(go, box):
    box.write('pic ture.png', PICTURE)
    box.commit('came', **{'b.txt': 'and went\n'})
    (box.clone / 'b.txt').unlink()
    (box.clone / 'pic ture.png').rename(box.clone / 'moved.png')
    box.sh('git', 'commit', '-qam', 'gone', GIT_COMMITTER_NAME='Bo', GIT_COMMITTER_EMAIL='bo@home.example')
    box.sh('git', 'tag', '-a', 'v1', '-m', 'the first one')
    box.write('../title.txt', 'A title')
    folder = box.tmp / 'p'
    assert go('packet', folder, 'topic:other', 'v1', '--text', box.tmp / 'title.txt')[0] == 0
    got = text(folder)
    for part in ('the name refs/heads/other', 'the name refs/tags/v1', 'the first one', 'came', '+and went', '-and went', 'b/b.txt', 'committer Bo <bo@home.example>',
                 'its lines are not here: pic ture.png, see files/1-pic_ture.png', 'its lines are not here: pic ture.png, it is gone', 'start'):
        assert (part in got) == (part != 'start'), part
    assert 'not for the eyes' not in got and text(folder, 'files/1-pic_ture.png') == PICTURE and text(folder, 'texts/title.txt') == 'A title'
    assert folder.stat().st_mode & 0o077 == 0


@pytest.mark.parametrize('settings', [('diff.external', 'true'), ('diff.noprefix', 'true'), ('log.showSignature', 'true'), ('diff.ignoreSubmodules', 'all'), ('color.ui', 'always')])
def test_nothing_of_a_change_is_left_out(go, box, settings, monkeypatch):
    box.sh('git', 'config', *settings)
    monkeypatch.setenv('GIT_LITERAL_PATHSPECS', '1')
    box.write('x', PICTURE)
    box.commit('a file', **{'.gitattributes': 'hidden.txt -diff\n'})
    (box.clone / 'x').unlink()
    box.commit('a folder of that name', **{'x/y.txt': 'in the folder\n', 'hidden.txt': 'without a diff\n'})
    box.sh('git', 'update-index', '--chmod=+x', 'a.txt')
    box.sh('git', 'commit', '-qm', 'a program')
    box.move('sub', 'a')
    assert go('packet', box.tmp / 'p')[0] == 0
    got = text(box.tmp / 'p')
    for part in ('+in the folder', '+without a diff', 'new mode 100755', '+Subproject commit aaaa'):
        assert part in got, part


def test_of_a_merge_only_what_it_adds_itself_is_shown(go, box):
    box.commit('ours', **{'a.txt': 'one\nours\n'})
    box.sh('git', 'checkout', '-q', 'main')
    box.commit('theirs', **{'a.txt': 'one\ntheirs\n', 't.txt': 'public\n'})
    box.push('main')
    box.sh('git', 'checkout', '-q', 'topic')
    subprocess.run(['git', 'merge', '-q', 'main'], cwd=box.clone, capture_output=True)
    box.commit('merged', **{'a.txt': 'one\nboth\n'})
    assert go('packet', box.tmp / 'p')[0] == 0
    got = text(box.tmp / 'p')
    assert '++both' in got and '+ours' in got and '+public' not in got


def test_a_merge_shows_files_without_a_diff_too(go, box):
    box.commit('marks', **{'.gitattributes': '*.lock -diff\n*.svg binary\n', 'b.txt': 'b\n'})
    box.sh('git', 'checkout', '-q', 'main')
    box.commit('theirs', **{'t.txt': 'public\n'})
    box.push('main')
    box.sh('git', 'checkout', '-q', 'topic')
    box.sh('git', 'merge', '-q', '--no-ff', '--no-commit', 'main')
    box.commit('merged', **{'x.lock': 'only in the merge\n', 'y.svg': '<svg>also there</svg>\n'})
    assert go('packet', box.tmp / 'p')[0] == 0
    said = text(box.tmp / 'p')
    for part in ('only in the merge', 'also there'):
        assert part in said or any(part in f.read_text() for f in (box.tmp / 'p' / 'out' / 'files').iterdir()), part


def test_the_guard_comes_first(go, box):
    box.write('../note.md', 'fine\na heron\n')
    box.write('../heron.md', 'fine\n')
    for args, where in (((), 'its message'), (('main:heron',), 'the name of a branch'), (('--text', box.tmp / 'note.md'), 'note.md: the text:2'),
                        (('--text', box.tmp / 'heron.md'), 'its name')):
        box.sh('git', 'commit', '-q', '--allow-empty', '-m', 'a heron')
        code, said = go('packet', box.tmp / 'p', *args)
        assert code == 1 and where in said and 'heron' not in said.lower() and not (box.tmp / 'p').exists()
    assert go('packet', box.tmp / 'p', 'heron')[0] == 2
    assert 'heron' not in go('packet', box.tmp / 'p', 'heron')[1]


def test_a_key_in_a_text_is_found_without_a_list_that_names_it(go, box):
    box.write('../note.md', 'sk-' + 'a1' * 12)
    assert go('packet', box.tmp / 'p', '--text', box.tmp / 'note.md')[0] == 1


@pytest.mark.parametrize('fault', ['no reader', 'leak', 'another packet', 'changed', 'a note changed', 'below'])
def test_an_answer_that_does_not_count_lets_nothing_out(go, box, fault):
    push = verifier(box)
    box.write('../note.md', 'fine')
    box.commit('add b', **{'b.txt': 'b\n'})
    folder = box.tmp / 'p'
    assert go('packet', folder, 'HEAD', '--text', box.tmp / 'note.md')[0] == 0
    answer(folder, reader='leak' if fault == 'leak' else 'clean')
    reader = folder / 'reader.md'
    if fault == 'no reader':
        reader.unlink()
    elif fault == 'another packet':
        reader.write_text('clean 0123456789ab\n')
    elif fault == 'changed':
        (folder / 'out/texts/note.md').write_text('not so fine')
    elif fault == 'a note changed':
        made = json.loads((folder / 'packet.json').read_text())
        made['notes'].append('another')
        (folder / 'packet.json').write_text(json.dumps(made))
    elif fault == 'below':
        reader.write_text('I have read it.\n' + reader.read_text())
    code, said = go('passed', folder)
    assert code == 1 and 'not passed' in said and push('topic').returncode


def test_a_text_is_read_once_and_posted_from_the_packet(go, box):
    box.write('../note.md', 'why\n')
    folder = have_read(go, box, '--text', box.tmp / 'note.md')
    assert not (folder / 'out/commits.txt').exists()
    code, said = go('packet', box.tmp / 'q', '--text', box.tmp / 'note.md')
    assert code == 0 and 'nothing to read' in said and not (box.tmp / 'q').exists()
    assert str(folder / 'out/texts/note.md') in go('passed', folder)[1]


def test_a_text_alone_needs_no_clone(go, box, monkeypatch):
    box.write('../note.md', 'why\n')
    monkeypatch.chdir(box.tmp)
    assert go('packet', 'p', '--text', 'note.md')[0] == 2  # nobody knows where it goes
    assert go('packet', 'p', '--text', 'note.md', '--to', 'https://git.example/acme/shop')[0] == 0
    answer(box.tmp / 'p')
    assert go('passed', 'p')[0] == 0


def test_a_note_holds_for_one_destination(go, box):
    box.sh('git', 'clone', '-q', '--bare', str(box.remote), str(box.tmp / 'mirror.git'))
    box.sh('git', 'remote', 'add', 'mirror', str(box.tmp / 'mirror.git'))
    box.commit('add b', **{'b.txt': 'b\n'})
    have_read(go, box)
    assert go('packet', box.tmp / 'q')[1].count('nothing to read') == 1
    assert go('packet', box.tmp / 'q', '--to', 'mirror')[0] == 0 and 'add b' in text(box.tmp / 'q')
    box.sh('git', 'remote', 'set-url', '--add', 'mirror', str(box.remote))
    assert go('packet', box.tmp / 'r', '--to', 'mirror')[0] == 2


def test_a_private_repository_needs_the_guard_and_no_reader(go, box, private):  # noqa: F811
    push = verifier(box)
    private('private:%s' % box.remote, 'osprey', name='other.txt')
    box.commit('add b', **{'b.txt': 'an osprey\n'})
    assert go('packet', box.tmp / 'p')[0] == 0 and not (box.tmp / 'p').exists() and push('topic').returncode == 0
    box.commit('a heron')  # which the other list keeps
    assert push('topic').returncode


def test_what_is_there_under_another_name_is_not_read_again(go, box):
    """Another clone rebases a branch that is public already."""
    push = verifier(box)
    box.commit('add b', **{'b.txt': 'b\n'})
    have_read(go, box)
    assert push('topic').returncode == 0
    (box.clone / '.git/going-out/read.txt').unlink()
    box.sh('git', 'checkout', '-q', 'main')
    box.commit('meanwhile', **{'c.txt': 'c\n'})
    box.sh('git', 'push', '-q', '--no-verify', 'origin', 'main')
    box.sh('git', 'rebase', '-q', 'main', 'topic')
    assert push('--force', 'topic').returncode == 0


def test_a_branch_that_moved_on_there_makes_no_old_commit_new(go, box):
    box.sh('git', 'clone', '-q', str(box.remote), str(box.tmp / 'other'))
    box.sh('git', 'commit', '-q', '--allow-empty', '-m', 'theirs', cwd=box.tmp / 'other')
    box.sh('git', 'push', '-q', cwd=box.tmp / 'other')
    box.commit('mine')
    before = box.sh('git', 'for-each-ref')
    assert go('packet', box.tmp / 'p')[0] == 0
    assert 'mine' in text(box.tmp / 'p') and 'start' not in text(box.tmp / 'p') and box.sh('git', 'for-each-ref') == before


def test_deleting_a_branch_needs_no_reader_and_a_new_name_does(go, box):
    push = verifier(box)
    assert push('main:refs/heads/other').returncode
    have_read(go, box, 'main:other')
    assert push('main:refs/heads/other').returncode == 0 and push(':other').returncode == 0


def test_who_signed_is_shown_and_another_signature_needs_no_reader(go, box):
    def signed(noise, who=b'Ann <ann@home.example>'):
        letters = base64.b64encode(b'\x89\x01' + who + noise * 30).decode()
        block = '\n '.join(['-----BEGIN PGP SIGNATURE-----', 'Comment: from my desk', '', *re.findall('.{1,64}', letters), '=abcd', '-----END PGP SIGNATURE-----'])
        raw = box.sh('git', 'cat-file', 'commit', 'HEAD').replace('\n\n', '\ngpgsig %s\n\n' % block, 1) + '\n'
        raw = re.sub('\ngpgsig.*?END PGP SIGNATURE-----(?=\ngpgsig)', '', raw, flags=re.S)
        made = subprocess.run(['git', 'hash-object', '-t', 'commit', '-w', '--stdin'], input=raw, text=True, capture_output=True, cwd=box.clone).stdout.strip()
        box.sh('git', 'reset', '-q', '--hard', made)
    box.commit('mine')
    signed(b'\x01\x02')
    folder = have_read(go, box)
    assert 'ann@home.example' in text(folder) and 'from my desk' in text(folder)
    signed(b'\x03\x04')
    assert 'nothing to read' in go('packet', box.tmp / 'q')[1]
    signed(b'\x03\x04', b'Bo <bo@home.example>')
    assert go('packet', box.tmp / 'q')[0] == 0 and 'bo@home.example' in text(box.tmp / 'q')


def test_what_git_lfs_keeps_is_read_too(go, box):
    oid = 'ab' * 32
    box.commit('a film', **{'film.bin': 'version https://git-lfs.github.com/spec/v1\noid sha256:%s\nsize 4\n' % oid})
    code, said = go('packet', box.tmp / 'p')
    assert code == 2 and 'git lfs fetch' in said
    box.write('.git/lfs/objects/ab/ab/' + oid, 'film')
    assert go('packet', box.tmp / 'p')[0] == 0 and text(box.tmp / 'p', 'files/1-film.bin') == 'film'


def test_your_own_brief_is_in_the_packet(go, box):
    box.write('../brief.md', 'The opening hours of the shop.\n')
    box.sh('git', 'config', 'leaks.brief', '../brief.md')
    box.commit('mine')
    assert go('packet', box.tmp / 'p')[0] == 0 and 'The opening hours' in (box.tmp / 'p/BRIEF.md').read_text()
    (box.tmp / 'brief.md').unlink()
    assert go('packet', box.tmp / 'q')[0] == 2 and not (box.tmp / 'q').exists()


def test_what_cannot_be_checked_does_not_pass(go, box, monkeypatch):
    box.commit('mine')
    (box.tmp / 'there').mkdir()
    box.write('../x/note.md', 'x')
    box.write('../note.md', 'x')
    for args in (('packet', box.tmp / 'there'), ('packet', 'inside'), ('packet', box.tmp / 'p', 'HEAD~1'), ('packet', box.tmp / 'p', 'nowhere'),
                 ('packet', box.tmp / 'p', '--to', 'nowhere'), ('packet', box.tmp / 'p', '--to', box.tmp / 'nowhere.git'),
                 ('packet', box.tmp / 'p', '--text', box.tmp / 'note.md', '--text', box.tmp / 'x/note.md'), ('passed', box.tmp / 'there')):
        code, said = go(*args)
        assert code == 2 and 'not checked' in said, args
    for args in ((), ('packet',), ('passed', 'p', 'more'), ('other', 'p'), ('packet', 'p', '--push', 'a', 'b')):
        with pytest.raises(SystemExit) as e:
            go(*args)
        assert e.value.code == 2
    monkeypatch.delenv('LEAKS_LISTS')
    assert go('packet', box.tmp / 'p')[0] == 2
    assert not (box.tmp / 'p').exists() and verifier(box)('topic').returncode


def test_the_commands_in_the_guide(go, box):
    with open(ROOT + '/docs/going-public.md', encoding='utf-8') as f:
        packet, passed, check = [s.partition('```')[0].replace('/path/to', ROOT + '/tools').replace('python3', sys.executable) for s in f.read().split('```sh\n')[1:]]
    push = hook(box, '#!/bin/sh\ncheck=$(git config leaks.check) && exec $check --push "$@"\nexit 1\n')
    box.sh('sh', '-c', check)
    box.commit('mine', **{'description.md': 'why\n'})
    assert push('topic').returncode
    box.sh('sh', '-c', packet)
    answer(box.tmp / 'packet')
    box.sh('sh', '-c', passed)
    assert push('topic').returncode == 0 and box.remote_branches() == {'main', 'topic'}


def test_all_worktrees_share_the_notes(go, box, monkeypatch):
    box.commit('mine')
    have_read(go, box)
    box.sh('git', 'worktree', 'add', '-q', '--detach', str(box.tmp / 'second'), 'topic')
    monkeypatch.chdir(box.tmp / 'second')
    assert 'nothing to read' in go('packet', box.tmp / 'q', 'HEAD:topic')[1] and os.listdir(box.clone / '.git/going-out') == ['read.txt']
