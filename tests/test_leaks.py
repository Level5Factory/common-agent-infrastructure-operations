import base64
import gzip
import io
import itertools
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time

import pytest
from conftest import ROOT, load

leaks, attempts = load('tools/leaks.py'), load('tools/leaks_try.py')


@pytest.fixture
def private(box, monkeypatch):
    """Write a private list, and make it the one that is used."""
    def write(*lines, name='terms.txt'):
        path = box.tmp / name
        path.write_text('# private\n' + '\n'.join(lines) + '\n')
        monkeypatch.setenv('LEAKS_LISTS', os.pathsep.join(filter(None, (os.environ.get('LEAKS_LISTS'), str(path)))))
        return path

    return write


@pytest.fixture
def said(capsys, monkeypatch):
    def run(*args, given=''):
        capsys.readouterr()
        monkeypatch.setattr(sys, 'stdin', io.TextIOWrapper(io.BytesIO(given if isinstance(given, bytes) else given.encode())))
        code = leaks.main(list(args))
        got = capsys.readouterr()
        return code, got.out.splitlines(), got.err

    return run


@pytest.mark.parametrize('text, found', [
    ('about Blue Heron today', True), ('BLUE\nheron', True), ('blue_heron.py', True), ('see blue  heron_v2', True), ('(blue heron)', True),
    ('blue-heron', True), ('BlueHeron()', True), ('# blue\n# heron', True), ('blue herons', False), ('trueblue heron', False),
    ('ticket HX-12', True), ('hx-', False), ('ann@acme.example', True), ('acme.example', False), ('db.acme.internal', True),
    ('db.acme.internals', False), ('K-7', True), ('desk-7', False), ('', False)])
def test_a_term_is_found_as_a_word_and_a_pattern_as_it_is(private, said, text, found):
    private('Blue Heron', r'RE:\bhx-\d+', '@acme.example', '.acme.internal', 'k-')
    code, out, _ = said('-', given=text)
    assert (code, bool(out)) == ((1, True) if found else (0, False))


def test_the_term_is_never_shown_and_the_place_is(box, private, said):
    private('heron')
    box.write('notes.md', 'one\ntwo\na heron\n')
    box.write('heron/x.md', 'heron')
    code, out, err = said('.')
    assert code == 1 and 'notes.md:3: list 1, line 2' in out and '***/x.md, its name: list 1, line 2' in out
    assert '***/x.md:1: list 1, line 2' in out and 'heron' not in ' '.join(out) + err


def test_what_git_ignores_is_left_out_of_a_folder(box, private, said):
    private('heron')
    box.commit(**{'.gitignore': 'out/\n', 'a.txt': 'fine'})
    box.write('out/x', 'heron')
    (box.clone / 'link').symlink_to('nowhere')
    (box.clone / 'a.txt').unlink()
    assert said('.')[0] == 0
    (box.clone / 'other').symlink_to('heron')
    assert said('.')[0] == 1


def test_history_holds_what_was_removed_again(box, private, said):
    private('heron')
    box.commit('start', **{'a.txt': 'one\n'})
    bad = box.commit('more', **{'a.txt': 'one\nx\na heron\n'})
    box.commit('less', **{'a.txt': 'one\n'})
    assert said('.')[0] == 0
    code, out, _ = said('--history')
    assert (code, out) == (1, ['a.txt:3 in commit %s: list 1, line 2' % bad[:12]])  # adding it counts, and removing it does not


@pytest.mark.parametrize('settings', [
    ('diff.noprefix=true', 'color.ui=always', 'log.showSignature=true'), ('log.showRoot=false', 'diff.renames=copies'), ('log.diffMerges=first-parent',),
    ('log.diffMerges=combined',), ('diff.interHunkContext=9', 'diff.suppressBlankEmpty=true', 'diff.context=5'), ('core.quotePath=true',)])
def test_no_setting_of_the_user_hides_anything(box, private, said, settings):
    private('heron')
    for one in settings:
        box.sh('git', 'config', *one.split('='))
    first = box.commit('start', **{'a b/\u00e9 "c".txt': 'heron\n', 'data.bin': 'x\0heron\0', '.gitattributes': '*.bin binary\n', 'a.txt': 'one\n\nthree\n'})
    second = box.commit('more', **{'a.txt': 'a heron\n\n3\n', 'b.txt': 'fine\n'})
    merge = merged(box, **{'a.txt': 'one\nthe heron\n'})
    code, out, _ = said('--history')
    assert code == 1 and sorted(one for one in out if 'cannot be read' not in one) == sorted('%s in commit %s: list 1, line 2' % (place, commit[:12]) for place, commit in [
        ('a b/\u00e9 "c".txt:1', first), ('data.bin:1', first), ('a.txt:1', second), ('a.txt:2', merge)])


@pytest.mark.parametrize('name', ['Gr\u00f6\u00dfe'.encode(), 'Gro\u0308\u00dfe'.encode(), 'Gr\u00f6\u00dfe'.encode('latin-1')])
def test_a_name_is_found_however_it_is_written(box, private, said, name):
    private('Gr\u00f6\u00dfe')
    path = os.path.join(os.fsencode(box.clone), name)
    with open(path, 'wb') as f:
        f.write(name)
    said_first = ['***, its name: list 1, line 2', '***:1: list 1, line 2']
    assert said('.')[:2] == (1, said_first) == said(os.path.relpath(os.fsdecode(path)))[:2]
    os.remove(path)
    commit = box.commit('fine')
    row = b'refs/heads/x %s refs/heads/%s %s' % (commit.encode(), name, b'0' * 40)
    assert said('--push', 'origin', str(box.remote), given=row)[1] == ['the name of a branch or tag: list 1, line 2']


def test_a_name_in_another_code_is_not_shown_in_the_wrong_letters(box, private, said):
    private('Gr\u00f6\u00dfe', '\u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430')
    for name in ('Gr\u00f6\u00dfe'.encode('cp437'), attempts.OLDER):
        (box.clone / 'a.zip').write_bytes(attempts.packed({'_' * len(name): 'Gr\u00f6\u00dfe'}).replace(b'_' * len(name), name))
        lines = said('a.zip')[1]
        assert 'a.zip, in a file with such a name:1: list 1, line 2' in lines and not re.search('[^ -~]', ''.join(lines))
        path = os.path.join(os.fsencode(box.clone), name)
        with open(path, 'wb') as f:
            f.write(b'x')
        lines = said('.')[1]
        assert '***, its name: list 1, line %d' % (3 if name == attempts.OLDER else 2) in lines and not re.search('[^ -~]', ''.join(lines))
        os.remove(path)


def test_a_file_that_is_away_is_not_named_by_a_term(box, private, said):
    private('kestrel', 'Gr\u00f6\u00dfe')
    assert said(os.fsdecode(b'Kestrel-nix\xf6.txt')) == (2, [], 'leaks: not checked: the reason holds a private term\n')


def test_the_same_word_again_and_again_in_hex_is_no_program():
    assert not leaks.unfit('const H = "0x%s"' % ('cafebabe' * 8), [])


def test_a_term_over_two_lines_counts_though_one_was_there(box, private, said):
    private('Blue Heron')
    box.commit('start', **{'a.txt': 'x\nBlue\nend\n'})
    bad = box.commit('more', **{'a.txt': 'x\nBlue\nheron\nend\n'})
    box.commit('and more', **{'a.txt': 'new\nx\nBlue\nheron\nend\n'})
    assert said('--history')[1] == ['a.txt:2 in commit %s: list 1, line 2' % bad[:12]]


def test_other_encodings(box, private, said):
    private('Gr\u00f6\u00dfe')
    for coding in ('utf-8', 'latin-1', 'utf-16'):
        (box.clone / coding).write_bytes('die\nGr\u00f6\u00dfe'.encode(coding))
    (box.clone / 'mixed').write_bytes(b'\xff\n' + 'Gr\u00f6\u00dfe'.encode())
    (box.clone / 'signs').write_bytes('x\nGro\u0308\u00dfe'.encode())  # an o, and two dots to put on it
    assert sorted(said('.')[1]) == ['%s:2: list 1, line 2' % c for c in ('latin-1', 'mixed', 'signs', 'utf-16', 'utf-8')]


def merged(box, **files):
    """A merge that itself adds these files."""
    box.commit('start', **{'a.txt': 'one\n', 'a.bin': 'x\0\n'})
    box.sh('git', 'checkout', '-q', '-b', 'side')
    box.commit('side', **{'b': '1'})
    box.sh('git', 'checkout', '-q', 'main')
    box.commit('main', **{'c': '1'})
    box.sh('git', 'merge', '-q', '--no-commit', 'side')
    return box.commit('merged', **files)


def test_a_merge_answers_only_for_what_it_adds_itself(box, private, said):
    private('heron')
    box.commit('start', **{'a.txt': 'one\ntwo\nthree\n'})
    box.push('main')
    box.sh('git', 'checkout', '-q', '-b', 'side')
    box.commit('side', **{'a.txt': 'one\ntwo\nthree\nside\n'})
    box.sh('git', 'checkout', '-q', 'main')
    theirs = box.commit('theirs', **{'a.txt': 'heron\ntwo\nthree\n'})
    box.push('main')
    box.sh('git', 'checkout', '-q', 'side')
    box.sh('git', 'merge', '-q', '--no-edit', 'origin/main')
    refs = 'refs/heads/side %s refs/heads/side %s' % (box.sh('git', 'rev-parse', 'side'), '0' * 40)
    assert said('--push', 'origin', str(box.remote), given=refs)[:2] == (0, [])  # what is public already does not stop a push
    box.sh('git', 'reset', '-q', '--hard', 'side~1')
    box.sh('git', 'merge', '-q', '--no-commit', 'origin/main')
    box.write('a.txt', 'heron\ntwo\nthree\nside\nanother heron\n')
    box.sh('git', 'commit', '-qam', 'merged')
    merge = box.sh('git', 'rev-parse', 'side')
    assert said('--push', 'origin', str(box.remote), given=refs.replace(refs.split()[1], merge))[1] == ['a.txt:5 in commit %s: list 1, line 2' % merge[:12]]
    assert 'a.txt:1 in commit %s: list 1, line 2' % theirs[:12] in said('--history')[1]


def test_the_message_the_people_and_the_time_zone_count(box, private, said):
    private('heron', 'zone:+0000', r'author:.* <.*@example\.com>')
    box.commit('fine')
    assert said('--history')[0] == 0
    box.commit('about the\n\nheron')
    box.sh('git', 'commit', '-q', '--allow-empty', '-m', 'x', '--author', 'Ann <ann@home.example>', GIT_AUTHOR_DATE='@1 +0900')
    _, out, _ = said('--history')
    assert sorted(w.partition(': ')[2] for w in out) == ['a time zone that list 1 does not allow', 'an author or committer that list 1 does not allow',
                                                         'list 1, line 2']
    assert 'its message or who made it: list 1, line 2' in ' '.join(out)


def test_a_signed_tag_that_was_merged_counts_as_one(box, private, said):
    private('zone:+0000', r'author:.* <.*@example\.com>')
    tag = 'object %s\ntype commit\ntag v1\ntagger Ann <ann@%%s> 1%%s\n\nfirst\n\ntagger script fixed\n' % box.commit('fine')
    commit = box.sh('git', 'cat-file', 'commit', 'HEAD')
    for where, zone, count in (('example.com', ' +0000', 0), ('home.example', ' +0900', 2), ('home.example', '', 2)):
        header = 'mergetag ' + (tag % (where, zone)).rstrip('\n').replace('\n', '\n ')
        box.write('../object', commit.replace('\n\n', '\n%s\n\n' % header, 1) + '\n')
        box.sh('git', 'update-ref', 'refs/heads/main', box.sh('git', 'hash-object', '-t', 'commit', '-w', '../object'))
        assert len(said('--history')[1]) == count


def test_the_folders_of_this_computer_do_not_count(box, private, said, monkeypatch):
    private('Blue Heron')
    home = box.tmp / 'blue-heron'
    box.write('blue/heron.md', 'x')
    box.write('a.md', 'a blue heron')
    box.clone.rename(home)
    monkeypatch.chdir(box.tmp)
    named = '(a file with such a name), its name: list 1, line 2'
    assert said(str(home))[1] == said('blue-heron')[1] == ['a.md:1: list 1, line 2', named]
    assert said('blue-heron/a.md')[1] == ['a.md:1: list 1, line 2']
    monkeypatch.chdir(box.remote)
    for path in (str(home / 'a.md'), '../blue-heron/a.md'):
        assert said(path)[1] == ['a.md:1: list 1, line 2']
    for path in (str(home / 'blue'), str(home / 'blue' / 'heron.md'), '../blue-heron/blue/heron.md'):
        assert said(path)[1] == [named]  # but those inside the repository do
    monkeypatch.chdir(home / 'blue')
    assert said('heron.md')[1] == said('../blue/heron.md')[1] == [named]
    monkeypatch.chdir(home)
    for folder in ('.git', str(home / '.git')):
        monkeypatch.setenv('GIT_DIR', folder)  # as in a hook
        assert said('blue/heron.md')[1] == said('blue')[1] == [named]
    monkeypatch.delenv('GIT_DIR')
    monkeypatch.chdir('/')
    (box.tmp / 'blue').mkdir()
    (box.tmp / 'blue' / 'heron.md').write_text('teal')  # in no repository
    assert said(str(box.tmp / 'blue' / 'heron.md'))[0] == 0


def test_a_name_is_not_shown_because_of_the_folders_before_it(box, private, said):
    private('re:^hx')
    box.write('hx-1.md', 'x\nhx')
    box.write('..a/b.md', 'hx')
    assert said(str(box.clone / 'hx-1.md'))[1] == ['***, its name: list 1, line 2', '***:2: list 1, line 2']
    assert said('..a/b.md')[1] == ['..a/b.md:1: list 1, line 2']


def test_a_clone_that_is_behind_says_so(box, private, said):
    private('heron')
    refs = 'refs/heads/new %s refs/heads/new %s' % (box.commit('heron'), '0' * 40)
    assert '`git fetch`' not in said('--push', 'origin', str(box.remote), given=refs)[2]
    box.push('main')
    box.sh('git', 'clone', '-q', str(box.remote), str(box.tmp / 'other'))
    box.sh('git', '-C', str(box.tmp / 'other'), 'commit', '-q', '--allow-empty', '-m', 'theirs')
    box.sh('git', '-C', str(box.tmp / 'other'), 'push', '-q', 'origin', 'HEAD:main')
    code, out, err = said('--push', 'origin', str(box.remote), given=refs)
    assert code == 1 and '`git fetch`' in err
    box.sh('git', 'fetch', '-q', 'origin')
    assert said('--push', 'origin', str(box.remote), given=refs)[0] == 0


def test_many_places_in_one_long_line_are_one_finding(private):
    search = leaks.Search([leaks.List(1, private('Blue Heron', 'teal'))])
    text = 'x\n' + 'blue heron, teal; ' * 200_000 + '\nblue\nheron, blue heron\n'
    assert [(line, term) for line, term, _ in search.hits(text)] == [
        (2, 'list 1, line 2'), (4, 'list 1, line 2'), (2, 'list 1, line 3')]  # line 4 alone holds the term, so what begins in line 3 adds nothing


@pytest.mark.parametrize('text, found', [
    ('see Blue\u200b Heron', 'list 1, line 2'), ('nothing at all, about desk-something-very-long-indeed', ''), ('ghp_' + 'a1B2c3D4e5' * 4, 'what looks like a key, GitHub'),
    ('https://ann:%s@db.internal/x' % 'correct4horse', 'what looks like a key, a password in an address'), ('"https:\\/\\/ann:%s@db.internal\\/x"' % 'correct4horse', 'what looks like a key, a password in an address'), ('https://ann@db.internal/x and ann:b@c', '')])
def test_a_text_that_is_about_to_be_published(private, text, found):
    assert leaks.unfit('It says\n' + text, [leaks.List(1, private('Blue Heron'))]) == (['the text:2: ' + found] if found else [])
    assert leaks.unfit('It says\n' + text, []) == (['the text:2: ' + found] if 'key' in found else [])


def test_what_cannot_be_read_does_not_pass_where_it_is_no_file(box, private, said):
    private('heron')
    packed = (attempts.png(), attempts.locked({'a.txt': 'x' * 40}))  # once, because a zip holds the time
    picture, archive = ('data:image/png;base64,' + attempts.base64_of(packed[0]), attempts.base64_of(packed[1]))
    assert [leaks.unfit('It says\n' + text, []) for text in (picture, archive)] == [['the text, in what is packed there: cannot be read, a picture'], ['the text, in a.txt: cannot be read, it is locked']]
    commit = box.commit('start\n\n' + picture, **{'a.txt': 'x'})
    box.sh('git', 'tag', '-a', '-m', archive, 'one')
    tag = box.sh('git', 'rev-parse', 'one').strip()
    code, out, _ = said('--history')
    names = [leaks.names_of(data)[0] for data in packed]
    assert code == 2 and sorted(out) == ['a tag, its message or who made it: cannot be read, it is locked (%s)' % names[1], 'commit %s, its message or who made it: cannot be read, a picture (%s)' % (commit[:12], names[0])]
    for name, left in ((names[0], 1), (tag, 0)):  # by its own name, or by that of all of it
        box.sh('git', 'config', '--add', 'leaks.seen', name)
        assert len(said('--history')[1]) == left


def test_a_picture_that_was_there_before_holds_no_push(box, private):
    private('heron')
    push, text = hook(box), '<svg id="%%s"><image href="data:image/png;base64,%s"/></svg>' % attempts.base64_of(attempts.png())
    box.commit('start', **{'a.svg': text % 1})
    assert push('main').returncode != 0 and push('main', '--no-verify').returncode == 0
    box.commit('more', **{'a.svg': text % 2})
    assert push('main').returncode == 0
    box.commit('another', **{'a.svg': text % 3 + 'data:image/png;base64,' + attempts.base64_of(attempts.png((b'tEXt', b'a\0b')))})
    assert push('main').returncode != 0


@pytest.mark.parametrize('address, found', [
    ('app:Zk4mQ8Lw2x@localhost:5432/x', True), ('postgres:postgres@127.0.0.1/x', False), ('app:Zk4mQ8Lw2x@fakestore.internal/x', True), ('app:Zk4mQ8Lw2x@db.example.com/x', False), ('app:Zk4mQ8Lw2x@example.shop/x', True), ('app:admin123@db.localhost/x', False), ('app:Zk4m:Q8Lw@db.prod.internal/x', True), ('app:Secret@Zk4m@db.prod.internal/x', True), ('app:secret@db.prod.internal?to=a@git.example', False), ('user:P%40ssw0rd@db.example.com/x', False), ('jane:p@ssword@git.example', False), ('user:password@mail.prod.internal:587?from=bot@prod.internal', False),
    ('app:Zk4mQ8Lw2x@db.prod.internal?to=a@git.example', True), ('postgres:postgres@localhost?name=a@prod.internal', False), ('postgres:postgres@[::1]:5432/x', False), (':pserver:anoncvs@cvs.prod.internal:/x', False), ('app:correct:horse@db.prod.internal/x', True), ("o'neil:Zk4'mQ8Lw2x@db.prod.internal/x", True), ('app:Zk4<mQ8>Lw2x@db.prod.internal/x', True), ('app:{Zk4mQ8Lw2x@db.prod.internal/x', True),
    ('app:{password}@db.prod.internal/x', False), ('app:\'+word+\'@db.prod.internal/x', False), ('app:<my-word-here>@db.prod.internal/x', False), ('8080>,<ann@db.prod.internal', False), ('busybox:1.36:linux@prod.internal', False), ('localhost:8080:ann@prod.internal', False),
    ('ann@tools.dev:Zk4mQ8Lw2x@mail.prod.internal', True), ('app:mysecretpassword@localhost/x', False), ('app:Zk4mQ8Lw2x@host.prod.internal/x', True), ('app:Zk4mQ8Lw2x@host-12.internal/x', True),
    ('app:Zk4mQ8Lw2x@localhost.corp.internal/x', True), ('app:Zk4mQ8Lw2x@db/x', True), ('postgres:postgres@db:5432/x', False), ('postgres:postgres@db.prod.internal/x', True),
    ('app:password123@db/x', False), ('app:password123@db.prod.internal/x', True), ('app:rootpassword@db.test/x', False), ('app:rootpassword@db.prod.internal/x', True),
    ('user:my-password@git.tools.dev/x', False), ('ci:some-other-token@git.tools.dev/x', False)])
def test_which_password_in_an_address_is_only_for_show(address, found):
    assert bool([*leaks.keys('see postgres://' + address)]) == found


@pytest.mark.parametrize('data', [
    attempts.gzip_of('teal'), attempts.gzip_of('a') + attempts.gzip_of('teal'), b'\x1f\x8b\x08\x14' + bytes(6) + b'\4\0teal' + b'to teal\0' + attempts.gzip_of('')[10:], attempts.remarked(b'teal'),
    attempts.packed({'___l.txt': 'x'}).replace(b'___l', b't\xc3\xa9l'), attempts.packed({'a_teal': 'x'}).replace(b'a_teal', b'a\0teal')])
def test_the_names_and_remarks_in_an_archive_count_however_short(private, data):
    search = leaks.Search([leaks.List(1, private('teal', 't\u00e9l'))])
    assert [term[:6] for _, term, _ in search.look(data)[0]][:1] == ['list 1']


def test_a_packed_file_is_left_as_soon_as_it_holds_too_much(private, monkeypatch):
    read, forms = [], sys.modules['leaks_forms']
    monkeypatch.setattr(forms, 'LARGEST', 5000)
    monkeypatch.setattr(forms.zipfile.ZipFile, 'read', lambda self, entry: read.append(entry.filename) or b'x' * 3000)
    closed = leaks.Search([leaks.List(1, private('heron'))]).look(attempts.packed({'%d.txt' % n: 'x' for n in range(9)}))[1]
    assert closed[0][1].startswith('it holds too much') and len(read) < 3


def test_the_example_in_the_guide_is_a_list(private):
    with open(ROOT + '/docs/leaks.md', encoding='utf-8') as f:
        example = f.read().partition('```text\n')[2].partition('```')[0]
    ls = leaks.List(1, private(*(line.strip() for line in example.splitlines())))
    assert (len(ls.terms), ls.zones, len(ls.authors), ls.homes) == (4, ['+0000'], 1, [['acme', 'shared-internal']])
    assert (ls.owners, ls.public) == ([(9, 'acme')], [(10, 'acme/tools')])
    assert ls.authors[0].fullmatch('Ann <1+ann@users.noreply.github.com>') and not ls.authors[0].fullmatch('Ann <ann@home.example>')


def test_a_merge_counts_where_a_file_is_no_text(box, private, said):
    private('heron')
    merge = merged(box, **{'a.bin': 'x\0\nblue\n', 'new-heron': ''})[:12]
    assert said('--history')[1][:1] == ['***, its name in commit %s: list 1, line 2' % merge]
    private('blue', name='second.txt')
    assert 'a.bin:2 in commit %s: list 2, line 2' % merge in said('--history')[1]


def hook(box, text='#!/bin/sh\nexec %s %s/tools/leaks.py --push "$@"\n' % (sys.executable, ROOT)):
    path = box.clone / '.git' / 'hooks' / 'pre-push'
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return lambda *refs: subprocess.run(['git', 'push', '-q', 'origin', *refs], cwd=box.clone, capture_output=True, text=True)


def test_git_itself_refuses_the_push(box, private):
    private('heron')
    push = hook(box)
    box.commit('start', **{'a.txt': 'one\n'})
    assert push('main').returncode == 0
    box.commit('a heron')
    refused = push('main')
    assert refused.returncode != 0 and 'its message or who made it' in refused.stdout + refused.stderr
    assert push('main~1:refs/heads/other').returncode == 0
    assert push('main~1:refs/heads/the-heron').returncode != 0
    box.sh('git', 'tag', '-a', 'v1', '-m', 'for the heron', 'main~1')
    assert push('v1').returncode != 0 and push(':other').returncode == 0  # deleting a branch sends nothing
    assert box.remote_branches() == {'main'}


def test_the_hook_in_the_guide_runs_the_command_that_the_repository_names(box, private):
    with open(ROOT + '/docs/leaks.md', encoding='utf-8') as f:
        lines = f.read().partition('```sh\n')[2].partition('```')[0].splitlines()
    push = hook(box, '\n'.join(line.strip() for line in lines).replace('/path/to/leaks.py', ROOT + '/tools/leaks.py'))
    private('heron')
    box.commit('fine')
    assert push('main').returncode == 0
    box.commit('a heron')
    assert push('main').returncode != 0
    box.write('../verifier', 'import sys\nprint(sys.argv[1:3], sys.stdin.read().split()[2], file=sys.stderr)\n')
    box.sh('git', 'config', 'leaks.check', '%s ../verifier' % sys.executable)
    done = push('main')
    assert done.returncode == 0 and "['--push', 'origin'] refs/heads/main" in done.stderr
    box.commit('fine')
    for wrong in ('no-such-verifier', ''):
        box.sh('git', 'config', 'leaks.check', wrong)
        assert push('main').returncode != 0


def test_the_guide_puts_all_that_goes_out_into_one_file_or_none(box, private):
    with open(ROOT + '/docs/going-public.md', encoding='utf-8') as f:
        steps = f.read().split('```sh\n')[1].partition('```')[0].replace('/path/to/leaks.py', ROOT + '/tools/leaks.py').replace('https://github.com/acme/tools', str(box.remote))

    def collect(at='.'):
        r = subprocess.run(['sh', '-c', steps], cwd=box.clone / at, capture_output=True, text=True)
        return [] if r.returncode else [box.clone / name for name in r.stdout.split()]

    private('heron')
    box.sh('git', 'config', 'color.ui', 'always')
    box.commit('start', **{'b.md': 'why\n'})
    box.sh('git', 'checkout', '-q', '-b', 'topic')
    box.commit('came', **{'a.txt': 'and went\n'})
    box.sh('git', 'commit', '-q', '--allow-empty', '-m', 'by two', GIT_COMMITTER_NAME='Bo', GIT_COMMITTER_EMAIL='bo@home.example')
    box.commit('gone', **{'a.txt': ''})
    box.write('../description', 'why\n')
    (box.clone / 'description.md').symlink_to('../description')
    assert collect() == []  # origin/main is not there
    box.push('main')
    first, = collect()
    text = first.read_text()
    assert all(part in text for part in ('  topic\n', '  came\n', '  +and went\n', 'committer Bo <bo@home.example>', '  gone\n', '= why\n')) and 'start' not in text
    first.with_suffix('.read').write_text('nothing found')
    assert {f.suffix for f in collect()} == {'.txt', '.read'}
    box.sh('git', 'config', 'diff.up.textconv', 'echo hidden #')
    box.commit('hidden', **{'.gitattributes': '*.lock -diff\n*.bin binary\n*.up diff=up\n', 'c.lock': 'one line\n', 'c.bin': 'two lines\n', 'c.up': 'three lines\n', 'c.png': attempts.png()})
    box.write('.gitmodules', '[submodule "x"]\n\tpath = x\n\turl = ../x\n\tignore = all\n')
    box.sh('git', 'update-index', '--add', '--cacheinfo', '160000,%s,x' % ('1' * 40))
    box.sh('git', 'commit', '-q', '-m', 'a submodule')
    box.sh('git', 'config', 'diff.relative', 'true')
    box.write('part/description.md', 'why\n')
    text = next(f for f in collect('part') if f.suffix == '.txt').read_text()
    assert '= why\n' in text  # the file with that line lies outside of this folder
    assert all('  +%s\n' % line in text for line in ('one line', 'two lines', 'three lines', 'Subproject commit ' + '1' * 40)) and text.count('Binary files') == 1
    box.write('../description', 'why not\n')
    assert [f.suffix for f in collect()] == ['.txt']
    box.write('../description', 'a heron\n')
    assert collect() == []
    (box.clone / 'description.md').unlink()
    assert collect() == []
    assert not [f for f in (box.clone / '.git/going-out').iterdir() if f.is_dir()]  # what was found must not stay there


def test_only_the_destination_says_what_it_has(box, private, said):
    private('heron')
    commit = box.commit('about the heron')
    box.push('main')  # to a private repository, whose branches this clone remembers
    box.sh('git', 'init', '-q', '--bare', str(box.tmp / 'public.git'))
    box.sh('git', 'remote', 'set-url', 'origin', str(box.tmp / 'public.git'))
    refs = 'refs/heads/main %s refs/heads/main %s' % (commit, '0' * 40)
    assert said('--push', 'origin', str(box.tmp / 'public.git'), given=refs)[0] == 1
    assert said('--push', 'origin', str(box.remote), given=refs)[0] == 0
    code, _, err = said('--push', 'origin', str(box.tmp / 'gone-heron.git'), given=refs)
    assert code == 2 and 'heron' not in err


def test_a_tag_on_a_file_is_looked_at_and_one_on_a_folder_holds_the_push(box, private, said):
    private('heron')
    push = hook(box)
    box.commit('start', **{'notes.md': 'a heron', 'key.pub': 'ssh-ed25519 AAAA ann'})
    box.sh('git', 'tag', 'plain', 'HEAD:notes.md')
    box.sh('git', 'tag', '-a', '-m', 'x', 'key', 'HEAD:key.pub')
    box.sh('git', 'tag', '-a', '-m', 'x', 'deep', 'HEAD^{tree}')
    assert [push(t).returncode != 0 for t in ('plain', 'key', 'deep')] == [True, False, True]
    code, out, _ = said('--history')
    tree = box.sh('git', 'rev-parse', 'HEAD^{tree}')
    assert code == 1 and {'the file behind a tag:1: list 1, line 2', 'a tag: cannot be read, a tree without a commit (%s)' % tree} < set(out) and len(out) == 3
    box.sh('git', 'config', 'leaks.seen', tree)
    assert push('deep').returncode == 0


def test_history_has_the_names_and_the_tags_too(box, private, said):
    private('heron')
    box.commit('fine')
    assert said('--history')[0] == 0
    box.sh('git', 'branch', 'the-heron')
    box.sh('git', 'tag', '-a', 'v1', '-m', 'for the heron')
    assert said('--history')[1] == ['the name of a branch or tag: list 1, line 2', 'a tag, its message or who made it: list 1, line 2']


def test_a_list_that_does_not_hold_there_is_still_not_shown(box, private, said):
    private('heron', 'private: %s' % box.remote)
    private('teal', name='second.txt')
    refs = 'HEAD^{/heron or so} %s refs/heads/main %s' % (box.commit('x', **{'heron.md': 'a teal'}), '0' * 40)
    code, out, err = said('--push', 'origin', str(box.remote), given=refs)
    assert (code, len(out)) == (1, 1) and out[0].startswith('***:1 in commit ') and 'heron' not in err


def test_a_clone_without_its_older_commits_is_not_the_whole_history(box, private, said, monkeypatch):
    private('heron')
    box.commit('heron')
    box.commit('fine')
    box.push('main')
    box.sh('git', 'clone', '-q', '--depth', '1', 'file://%s' % box.remote, str(box.tmp / 'shallow'))
    monkeypatch.chdir(box.tmp / 'shallow')
    code, _, err = said('--history')
    assert code == 2 and '--unshallow' in err


def test_a_list_does_not_hold_for_its_own_private_repositories(box, private, said, monkeypatch):
    private('heron', 'private: acme/tools-internal', 'Private:git.example/acme/app')
    refs = 'refs/heads/main %s refs/heads/main %s' % (box.commit('heron'), '0' * 40)
    monkeypatch.setattr(leaks, 'branches_of', lambda *_: [])
    for url, code in [('https://github.com/acme/tools-internal.git', 0), ('git@github.com:Acme/tools-internal', 0),
                      ('ssh://git@git.example/acme/app', 0), ('git@git.example:acme/app.git', 0), ('https://github.com/acme/app', 1),
                      ('ssh://git@git.example:2222/acme/app.git', 0), ('https://git.example:8443/acme/app', 0), ('ssh://git@ssh.git.example:443/acme/tools-internal.git', 0),
                      ('https://git.example/acme/app.wiki.git', 0), ('git@git.example:2222/acme/app', 1),
                      ('https://github.com/acme/tools', 1), ('https://github.com/other/tools-internal', 1), ('', 1),
                      ('https://git.example/group/acme/tools-internal', 1), ('https://other.example/git.example/acme/app', 1)]:
        assert said('--push', 'origin', url, given=refs)[0] == code
    blob = 'refs/tags/x %s refs/tags/x %s' % (box.sh('git', 'hash-object', '-w', '--stdin'), '0' * 40)
    assert said('--push', 'origin', 'git@github.com:acme/tools-internal', given=blob)[0] == 0  # nothing is asked there, so nothing is refused
    private('heron', name='second.txt')  # another list still holds there
    assert said('--push', 'origin', 'git@github.com:acme/tools-internal', given=refs)[1] == [
        'commit %s, its message or who made it: list 2, line 2' % refs.split()[1][:12]]


@pytest.mark.parametrize('lines, why', [((), 'asks for nothing'), (('re:(',), 'not a regular expression'), (('zone:',), 'is empty'),
                                        (('heron', 'private: tools'), 'needs an owner and a name'), (('heron # a bird',), 'has a comment'), (('re:hx # a ticket',), 'has a comment'),
                                        *[((line,), 'line 2 looks like more than a term') for line in (
                                            '- Kestrel', '"Kestrel"', '\u201cKestrel\u201d', 'Kestrel,', 'Kestrel, Blue Heron', 'Kestrel (old name)', 'Kestrel // our bird', 'Kestrel.*', 'terms: Kestrel',
                                            'hx-\\d+', 'acme/*', '404: Not Found', '1. Kestrel', 'Kestrel,Blue Heron', 'Blue Herons?', 'Kestrel.+', 'Kestrel\uff0cBlue Heron', 'Kestrel\u3001Blue Heron', 'Blue Heron: our bird', 'Blue Heron - our bird', 'Blue Heron \u2013 our bird')],
                                        *[((line,), 'only the name of an owner') for line in ('owner:@acme', 'owner:acme/', 'owner:git.example/acme')],
                                        (('re:hx-\u200b\\d+', ), 'nobody sees'), (('re:hx\u00a0\\d', ), 'nobody sees'), (('zone:UTC',), 'such as +0000'), (('owner:acme', 'public:acme/*'), 'such as acme/tools'),
                                        (('heron', 'public:acme/tools'), 'has no `owner:` line'), (('\0' * 4096,), 'zero bytes'), (('heron', '\0\0\0'), 'zero bytes'), (('he\0ron',), 'zero bytes'), (('<!DOCTYPE html>',), 'looks like more'), (('heron', '\u200b\u2060'), 'nothing that can be seen'), (('heron', 'Teal \u247eorp'), 'line 3 is not found where it stands')])
def test_a_list_that_is_wrong_lets_nothing_pass(private, said, lines, why):
    private(*lines)
    code, out, err = said('-', given='fine')
    assert (code, out) == (2, []) and why in err


def test_a_list_that_is_away_is_not_named_by_its_path(private, said):
    path = private('heron')
    code, _, err = said('--list', str(path), '--list', str(path.parent / 'heron-terms.txt'), '-', given='x')
    assert code == 2 and 'list 2 cannot be read: No such file' in err and 'heron' not in err


def test_the_dots_of_a_number_belong_to_it(private, said):
    private('10.0.0.7')
    assert said('-', given='10007 and 1000.7')[0] == 0
    assert said('-', given='at 10.0.0.7')[0] == said('-', given='ip-10-0-0-7')[0] == 1


@pytest.mark.parametrize('line', ["O'Brien", 'AT&T Bird', '.NET Falcon', 'C++ Falcon', 'https://chat.example/c/', 'git@git.example:acme/tools', 'term:Kestrel (old)', 'Re : hx-\\d+', 'B.H.A.', '10.0.0.7'])
def test_what_a_term_may_look_like(private, said, line):
    private(line)
    text = {'term:Kestrel (old)': 'a kestrel_(OLD)', 'Re : hx-\\d+': 'hx-12'}.get(line, line)
    assert said('-', given='It says %s here' % text)[1] == ['the text:1: list 1, line 2'] and said('-', given='It says nothing')[0] == 0


@pytest.mark.parametrize('data', [b'version https://git-lfs.github.com/spec/v1\noid sha256:' + b'ab' * 32 + b'\nsize 9\n', b'<!DOCTYPE html>\n<p>Sign in\n', b'{"message": "Not Found"}', b'404 Not Found\n'])
def test_what_a_server_gave_in_place_of_the_list_is_no_list(box, private, said, data):
    private('heron').write_bytes(data)
    code, _, err = said('-', given='fine')
    assert code == 2 and 'is no list' in err


def test_a_repository_that_git_cannot_read_does_not_pass(box, private, said):
    private('heron')
    box.write('a.md', 'fine')
    assert said('a.md')[0] == 0
    box.write('.git/config', '[')
    assert said('a.md')[0] == 2


def test_the_number_of_a_line_is_the_one_that_an_editor_shows(private, said):
    private('Kestrel\u2028Bird', 'heron')
    assert said('-', given='heron')[1] == ['the text:1: list 1, line 3']


def test_a_list_from_another_editor(box, private, said):
    path = private()
    path.write_bytes(b'\xef\xbb\xbfheron\r\nre:\\bhx\r\n')
    assert [said('-', given=t)[0] for t in ('heron', 'hx-1', 'fine')] == [1, 1, 0]
    path.write_text('heron', encoding='utf-16')
    assert said('-', given='fine')[0] == 2


def test_a_link_to_the_list_or_to_a_text_is_followed(box, private, said):
    (box.tmp / 'link').symlink_to(private('heron'))
    box.write('real.md', 'a heron')
    (box.clone / 'link.md').symlink_to('real.md')
    assert said('--list', str(box.tmp / 'link'), '-', given='a heron')[0] == 1
    assert said('link.md')[1] == ['link.md:1: list 1, line 2']


def test_a_list_with_old_line_ends_and_a_pattern_for_the_start_of_a_line(private, said):
    path = private()
    path.write_bytes(b'# mine\rheron\rre:^hx')
    assert [said('-', given=t)[0] for t in ('a heron', 'one\nhx', 'one hx', '\ufeffhx', 'one\r\nhx', 'one\rhx')] == [1, 1, 0, 1, 1, 1]
    path.write_text('re:^hx-1$')
    assert said('-', given='one\r\nhx-1\r\n')[1] == ['the text:2: list 1, line 1']


def test_a_setting_that_git_cannot_read_is_not_the_same_as_none(box, private, said, monkeypatch):
    private('one')
    monkeypatch.delenv('LEAKS_LISTS')
    assert leaks.lists([], needed=False) == []
    box.sh('git', 'config', 'leaks.list', '~nobody-has-this-name/terms.txt')
    with pytest.raises(leaks.Unchecked, match='git config: '):
        leaks.lists([], needed=False)
    assert said('-', given='one')[0] == 2


def test_the_list_that_is_named_closest_counts(box, private, said, monkeypatch):
    assert said('-')[0] == 2
    git, env, option = (private(term, name=term) for term in ('one', 'two', 'three'))
    monkeypatch.delenv('LEAKS_LISTS')
    box.sh('git', 'config', 'leaks.list', str(git))
    assert [said('-', given=t)[0] for t in ('one', 'two', 'three')] == [1, 0, 0]
    monkeypatch.setenv('LEAKS_LISTS', str(env))
    assert [said('-', given=t)[0] for t in ('one', 'two', 'three')] == [0, 1, 0]
    assert [said('--list', str(option), '-', given=t)[0] for t in ('one', 'two', 'three')] == [0, 0, 1]
    assert said('--list', 'nowhere', '-')[0] == 2


def test_the_script_in_the_guide_hands_a_push_to_a_verifier(box, monkeypatch):
    with open(ROOT + '/docs/going-public.md', encoding='utf-8') as f:
        script = next(part.partition('```')[0] for part in f.read().split('```sh\n') if part.startswith('#!/bin/sh'))
    checker, verify, said = box.tmp / 'checker', box.tmp / 'bin' / 'verify', box.tmp / 'said'
    checker.write_text(script.replace('python3 /path/to/leaks.py', '%s %s/tools/leaks.py' % (sys.executable, ROOT)))
    verify.write_text('#!/bin/sh\n{ echo "$AGENT_VERIFIER_DISCLOSURE"; echo "$@"; cat; } > "%s"\n! grep -q refs/heads/no "%s"\n' % (said, said))
    for file in (checker, verify):
        file.chmod(0o755)
    push = hook(box, '#!/bin/sh\nexec "%s" --push "$@"\n' % checker)
    commit = box.commit('start')
    refused = push('main')
    assert refused.returncode != 0 and 'A list of private terms is missing' in refused.stderr and not said.exists()
    one, two, three = (str(box.tmp / name) for name in ('one', 'two', 'three'))
    for path in (one, two):
        box.sh('git', 'config', '--add', 'leaks.list', path)
        assert push('main').returncode != 0 and not said.exists()  # one that is named and not there
        box.write(path, 'heron\n')
    assert push('main').returncode == 0
    assert said.read_text().splitlines() == [
        one + ':' + two, '--config /path/to/that/folder run going-out --quiet --push origin %s' % box.remote, 'refs/heads/main %s refs/heads/main %s' % (commit, '0' * 40)]
    said.unlink()
    assert push('main').returncode == 0 and not said.exists()  # it is there already
    assert push('main:refs/heads/no').returncode != 0
    said.unlink()
    box.commit('a heron')
    hook(box, '#!/bin/sh\ncat > /dev/null\nexec "%s" --push "$@"\n' % checker)  # another program takes git's lines
    lost = push('main')
    assert lost.returncode != 0 and 'its message or who made it' in lost.stdout + lost.stderr and not said.exists()
    hook(box, '#!/bin/sh\nexec "%s" --push "$@"\n' % checker)
    box.sh('git', 'reset', '-q', '--hard', 'HEAD~1')
    box.write(three, 'heron\n')
    monkeypatch.setenv('LEAKS_LISTS', three)
    assert push('main:refs/heads/yes').returncode == 0 and said.read_text().startswith(three + '\n')
    assert probe(box) == 'Git asks the guard.\n'


def probe(box):
    """What the guide's question says, whether git asks a guard here."""
    with open(ROOT + '/docs/leaks.md', encoding='utf-8') as f:
        lines = next(part.partition('```')[0] for part in f.read().split('```sh\n') if part.startswith('LEAKS_LISTS='))
    return subprocess.run(['sh', '-c', lines], cwd=box.clone, capture_output=True, text=True).stdout


def test_the_guide_shares_the_hook_and_asks_whether_there_is_one(box, private, monkeypatch):
    with open(ROOT + '/docs/leaks.md', encoding='utf-8') as f:
        script = next(part.partition('```')[0] for part in f.read().split('```sh\n') if 'git lfs' in part)
    assert probe(box) == 'No guard here.\n'
    push = hook(box, script.replace('/path/to/leaks.py', ROOT + '/tools/leaks.py').replace('git lfs pre-push "$@"', 'cat > ../second'))
    assert probe(box) == 'Git asks the guard.\n'
    (box.clone / '.git/hooks/pre-push').chmod(0o644)
    assert probe(box) == 'No guard here.\n'
    hook(box, '#!/bin/sh\necho "another tool is not installed" >&2\nexit 1\n')
    assert probe(box) == 'No guard here.\n'
    push = hook(box, script.replace('/path/to/leaks.py', ROOT + '/tools/leaks.py').replace('git lfs pre-push "$@"', 'cat > ../second'))
    monkeypatch.setenv('LEAKS_LISTS', str(private('heron')))
    commit = box.commit('start')
    assert push('main').returncode == 0
    assert (box.tmp / 'second').read_text() == 'refs/heads/main %s refs/heads/main %s\n' % (commit, '0' * 40)
    box.commit('a heron')
    assert push('main').returncode == 1 and commit in (box.tmp / 'second').read_text()


def test_what_is_not_there_does_not_pass(box, private, said):
    private('heron')
    assert said('--push', 'origin', str(box.remote), given='refs/heads/a %s refs/heads/a %s' % ('1' * 40, '0' * 40))[0] == 2
    assert said('--push', 'origin', str(box.remote), given='something else')[0] == 2
    assert said('no such file')[0] == 2 and said('--history')[0] == 0


def test_the_colours_of_a_terminal_hide_nothing(box, private, said):
    private('Red Apple')
    box.commit('start', **{'a.txt': 'a green pear\n'})
    box.write('a.txt', 'a Red Apple\n')
    lines, words = (box.sh('git', '-c', 'color.ui=always', 'diff', *args) for args in ((), ('--color-words',)))
    assert '\x1b[32ma Red Apple' in lines and 'pear\x1b[m\x1b[32mRed Apple' in words
    for text in (lines, words, 'Red \x1b[1;31m\x1b[KApple\x1b[m', 'R\x1b[1med Apple', 'Red Apple\x1b[mpie', 'pie\x1b[31mRed Apple'):
        assert said('-', given='one\n' + text)[0] == 1
    assert said('-', given='one\n\x1b[31mRed Apple\x1b[m and Red Apple\n')[1] == ['the text:2: list 1, line 2']
    assert said('-', given='\x1b[31mRed Apples\x1b[m')[0] == 0


def test_a_coloured_line_that_was_there_before_does_not_count_again(box, private, said):
    private('apple')
    box.commit('start', **{'a.txt': 'an \x1b[31mapple\x1b[m\n'})
    box.push()
    box.commit('more', **{'a.txt': 'an \x1b[31mapple\x1b[m\nand a pear\n'})
    assert said('--push', 'origin', str(box.remote), given='refs/heads/main %s refs/heads/main %s' % (box.sh('git', 'rev-parse', 'HEAD'), '0' * 40))[0] == 0


def test_a_history_counts_only_if_git_can_say_where_the_clone_stands(box, private, said):
    private('apple')
    assert said('--history')[0] == 0  # no commit yet
    box.commit('start')
    box.sh('git', 'checkout', '-q', '--detach')
    box.commit('an apple')  # on no branch
    assert said('--history')[0] == 1
    broken = box.tmp / 'bin' / 'git'
    broken.write_text('#!/bin/sh\ncase "$*" in *"--verify HEAD") echo broken >&2; exit 128;; esac\nexec %s "$@"\n' % shutil.which('git'))
    broken.chmod(0o755)
    code, out, err = said('--history')
    assert (code, out) == (2, []) and 'broken' in err


# ---- ways past it -----------------------------------------------------------------------------------------------------
def test_no_attempt_gets_past_it_and_nothing_harmless_is_stopped(capsys):
    code, out = attempts.main(['--show']), capsys.readouterr().out
    assert code == 0, out
    failed = [line for line in out.splitlines() if 'not checked' in line]  # a guard that only breaks down stops everything too
    assert not failed, failed


def test_the_attempts_see_a_check_that_lets_all_pass_or_nothing(capsys):
    assert attempts.main(['--only', 'split', '--', 'true']) == 1
    out = capsys.readouterr().out.splitlines()
    assert 'gets through: split, two lines' in out and out[-1] == '%d tried, %d wrong' % (len(out) - 1, len(out) - 1)
    assert attempts.main(['--only', 'harmless', '--', 'false']) == 1 and 'stopped for nothing: harmless, German' in capsys.readouterr().out


def test_the_attempts_give_another_guard_its_own_list(box, capsys):
    """In the variable that it reads, and in the form that it reads."""
    terms, guard = box.tmp / 'own.txt', ['env', '-u', 'LEAKS_LISTS', 'sh', '-c', 'exec %s %s/tools/leaks.py --list "$OWN_LIST" "$@"' % (sys.executable, ROOT), 'sh']
    terms.write_text(attempts.TERMS)
    assert attempts.main(['--only', 'link', '--', *guard]) == 2 and 'stops everything' in capsys.readouterr().out  # it finds no list, and then no leak gets through either
    assert attempts.main(['--only', 'harmless', '--', *guard]) == 1
    assert attempts.main(['--only', 'harmless', '--variable', 'OWN_LIST', '--terms', str(terms), '--', *guard]) == 0
    terms.write_text('robin\n')
    capsys.readouterr()
    assert attempts.main(['--only', 'link', '--variable', 'OWN_LIST', '--terms', str(terms), '--', *guard]) == 1 and 'gets through: link' in capsys.readouterr().out


def test_the_attempts_say_what_they_could_not_try(capsys, monkeypatch):
    monkeypatch.setitem(attempts.PLACES, 'the message', lambda box: box.git('no-such-command'))
    assert attempts.main(['--only', 'place', '--', 'true']) == 2
    assert 'could not try place, the message: git no-such-command' in capsys.readouterr().out


@pytest.mark.parametrize('text, found', [
    ('https://git.example/Acme/hidden', True), ('git@git.example:acme/hidden.git', True), ('acme/tools and acme/tools.git, acme/Site/issues/1 and acme/tools.', False),
    ('acme/tools-internal', True), ('acme/tools.internal', True), ('acme/ and my-acme/x, .acme/x, git.acme/x', False), ('npm install x@acme/hidden', True), ('-acme/hidden', True), ('...acme/hidden', True),
    ('"@acme/hidden": "1"', True), ('/@acme/hidden/-/hidden-1.0.tgz', True), ('@acme/tools@1.0, @acme', False), ('_acme/hidden_', True), ('/Users/acme/hidden', True), ('orgs/acme/hidden', True), ('orgs/acme/projects-hidden', True),
    ('orgs/acme/packages/container/package/hidden', True), ('orgs/acme/packages/npm/hidden', True), ('orgs/acme/packages?repo_name=hidden', True), ('orgs/acme/packages, orgs/acme/packages/npm/package/tools, orgs/acme/packages?repo_name=tools', False),
    ('orgs/acme/repositories, organizations/acme/settings/apps, users/acme/repos?page=1', False), ('acme.github.io/hidden', True), ('acme.github.io/ and acme.github.io/site/x', False), ('com.github.acme:hidden:1', True), ('acme / hidden', True),
    ("Merge remote-tracking branch 'other/acme/topic'", False), ("Merge branches 'acme/a', 'acme/b' and 'acme/topic' into acme/main", False), ("Merge branch 'main' into acme/topic, as in acme/hidden", True),
    ('similarity index 90%\nrename from acme/a.py\nrename to acme/b.py', False), ('similarity index 100%\ncopy from acme/a.py\ncopy to acme/b.py', False), ('Binary files a/acme/x.png and b/acme/x.png differ', False),
    ('rename to acme/hidden', True), ('Binary files acme/hidden', True), ('https://git.example/acme/tools/compare/https://git.example/acme/hidden', True), ('acme/tools and acme/tools-hidden', True), ("'acme/tools' + '-hidden'", True),
    ('owner: acme\nrepositories:\n  - hidden\n', True), ('"owner": "acme", "repositories": ["hidden"]', True), ('$env:OWNER = "acme"\n$env:REPO = "hidden"', True), ('repo="hidden", owner="acme"', True), ('{"owner": "acme", "repo":\n  "hidden"}', True), ('owner: acme\nrepo: >-\n  hidden', True), ('repo="tools", owner="acme"', False),
    ('repo = args.repo\nowner = "acme"', False), ('--org acme --repo "$REPO"', False), ('name: Build\nowner: acme', False), ('OWNER=acme\nREPO=$1', False), ('..\\acme\\hidden', True), ('"C:\\\\src\\\\acme\\\\hidden"', True),
    ('Merge pull request #1 from acme/hidden', False), ("Merge branch 'acme/main'", False), ("Merge branch 'x' of git.example:acme/hidden", True)])
def test_all_repositories_of_an_owner_are_private_but_those_that_are_named(private, said, text, found):
    private('owner:acme', 'public:acme/tools', 'public:ACME/site')
    assert {row.partition(': ')[2] for row in said('-', given=text)[1]} == ({'list 1, line 2'} if found else set())


def test_lines_of_a_list_mean_what_they_look_like(box, private, said):
    """Also with a slash at the end, with what a package or an address has around a name, or with signs that nobody sees at the ends."""
    private('acme/hidden/', '\ufeffowner:robin\u200b', 'public:@robin/tools', 'public:robin/site.git', 'term:Zorb?', 'author:Ann <12+ann@mail.example>')
    for text, line in [('git@git.example:acme/hidden.git', 2), ('robin/hidden', 3), ('robin/tools and @robin/tools, robin/site', 0), ('Zorb? yes', 6)]:
        assert said('-', given=text)[1] == (['the text:1: list 1, line %d' % line] if line else [])
    box.commit('start')
    code = said('--history')[0]
    box.sh('git', 'commit', '-q', '--amend', '--reset-author', '--no-edit', '--allow-empty', GIT_AUTHOR_NAME='Ann', GIT_AUTHOR_EMAIL='12+ann@mail.example', GIT_COMMITTER_NAME='Ann', GIT_COMMITTER_EMAIL='12+ann@mail.example')
    assert (code, said('--history')[0]) == (1, 0)


@pytest.mark.parametrize('term, text, found', [
    ('acme-tools', 'AcmeTools, acme tools', True), ('re:gr\u00f6\u00dfe\\d', 'Gr\u00f6\u200b\u00dfe7', True), ('kestrel', 'pie\u200bk\u0435strel\u200bpie', True), ('kestrel', 'piek\u0435strel', False), ('k-', 'a k', False), ('--dry', '--dry', True), ('ab', 'runAbNow ab2', False), ('ab', 'run ab now', True), ('heron', 'theherons heronry', False), ('heron', 'HERON_2', True),
    ('zorb', 'com/zorb/a/b2/C.java', True), ('zorb', 'files/d/1A2b3C4d5E6f7G8h9I0jKlMnOpQrStUvWxYz0123456/zorb', True), ('zorb', '9cW+8QzXk1uVb7tYp0sR3wEq5aZ/zorb+9cW8QzXk1uVb7tYp0sR3wEq5aZ', True), ('zorb', '9cW+8QzXk1zorB7tYp0sR3wEq5aZ', False), ('zorb', 'search?q=zorb1+1A2b3C4d5E6f7G8h9I0jKlMnOpQrStUvWxYz0123456', True), ('hxt', 'src/hxt/x', True), ('defa', 'the commit d3fa', False), ('kestrel2', 'Kestrel 2', True),
    ('Hawai\u02bbi Kea', 'hawaii-kea', True), ("Hawai'i Kea", 'HAWAI\u02bbI KEA', True), ('Agt \u0149rop', 'the agt \u0149rop', True), ('Blue \u02bcNorp', "blue_'norp", True), ('BlueHeron', 'blue heron', True), ('blue heron', 'Blue\u2122 Heron', True), ('blue heron', 'BlueTM Heron', True), ('Blue\u2122 Heron', 'blue-heron', True), ('kestrel', 'KESTREL\u2122', True), ('Kestrel\u00ae', 'the kestrel', True), ('kestrel \u2116 7', 'Kestrel No. 7', True), ('kestrel \u2116 7', 'kestrel\u21167', True), ('kestrel', 'kestreltm', False), ('blue heron', 'It is blue.\n\nHeron', False), ('blue heron', '| blue%s |\n| heron' % (' ' * 60), True), ('acme.example', 'acme-example', True), ('acme.example', 'acme. Example', False),
    ('acme/tools', '"owner": "acme",\n"repo": "tools"', True), ('acme/tools', 'the acme name tools', False), ('+++', 'a +++ b', True), ('c++', 'some C++ here', True), ('teal', 'sha512-9cW+8QzTealXk1uVb7tYp0sR3wEq5aZ', False), ('teal', 'src/base64/loadTealThings2.py', True), ('zorb', 'src/components/tools/zorb1/index.ts', True), ('zorb', 'src/components/tools/ZorbX/index.ts', True), ('zorb', 'src/components/tools/aZorb/index.ts', True), ('zorb', 'src/components/myZorbTool12X/index.ts', True), ('teal', '9cW+8QzXk1uVb7tYp0sR3wEq5aZ\nteal', True)])
def test_where_a_word_ends(private, said, term, text, found):
    private(term)
    assert bool(said('-', given=text)[1]) == found


def test_what_cannot_be_read_holds_the_push_until_somebody_has_looked(box, private):
    private('heron')
    push = hook(box)
    box.commit('start', **{'a.txt': 'one\n'})
    assert push('main').returncode == 0
    box.commit('more', **{'b.dat': '\1\2\3\4' * 9})
    held, name = push('main'), box.sh('git', 'rev-parse', 'HEAD:b.dat').strip()
    assert held.returncode == 1 and 'b.dat in commit' in held.stdout and 'cannot be read, no text (%s)' % name in held.stdout and 'leaks.seen' in held.stderr
    box.sh('git', 'config', 'leaks.unread', 'name')
    named = push('main', '--dry-run')
    assert named.returncode == 0 and name in named.stdout
    box.sh('git', 'config', '--unset', 'leaks.unread')
    assert push('main').returncode == 1
    box.sh('git', 'config', '--add', 'leaks.seen', name)
    assert (push('main').returncode, push('main').stdout) == (0, '')


def test_a_key_that_is_only_for_show_passes_once_somebody_has_looked(box, private, said):
    private('heron')
    box.write('test.pem', '-----BEGIN %s-----\n%s\nheron\n' % ('PRIVATE KEY', 'MIIEvQ1BADa9' * 5))
    term, key = said('test.pem')[1]
    name = box.sh('git', 'hash-object', 'test.pem').strip()
    assert key == 'test.pem:1: what looks like a key, a private key (%s)' % name and term == 'test.pem:3: list 1, line 2'
    box.sh('git', 'config', '--add', 'leaks.seen', name)
    assert said('test.pem')[1] == [term]  # a term still counts


def test_a_picture_in_a_text_goes_by_its_own_name(box, private, said):
    """So that somebody has to look at it once, and not after each change of the text around it."""
    private('heron')
    picture = attempts.png()
    for text in ('one', 'two'):
        box.write('a.svg', '<svg id="%s"><image href="data:image/png;base64,%s"/></svg>' % (text, attempts.base64_of(picture)))
        name = subprocess.run(['git', 'hash-object', '--stdin'], input=picture, capture_output=True).stdout.decode().strip()
        assert said('a.svg')[:2] == ((2, ['a.svg, in what is packed there: cannot be read, a picture (%s)' % name]) if text == 'one' else (0, []))
        box.sh('git', 'config', '--add', 'leaks.seen', name)


def test_each_picture_in_a_text_is_named(private):
    """Two of the same size start with the same bytes."""
    pictures = [attempts.png((b'gAMA', more)) for more in (b'\0\1\2\3', b'\0\1\2\4')]
    assert pictures[0][:30] == pictures[1][:30]
    closed = leaks.Search([leaks.List(1, private('heron'))]).look('\n'.join('0x' + p.hex() for p in pictures * 2).encode())[1]
    assert closed == [(':%d' % n, 'a picture (%s)' % leaks.names_of(p)[0]) for n, p in enumerate(pictures, 1)]


def test_a_short_code_does_not_count_among_bytes(box, private, said):
    """There it comes up by chance, and nobody could take it out."""
    private('hxt', 'heron')
    (box.clone / 'a.woff2').write_bytes(b'wOF2' + attempts.MESS + b'\0(HXT) $\0' + attempts.MESS)
    assert [line[:28] for line in said('a.woff2')[1]] == ['a.woff2: cannot be read, no ']
    (box.clone / 'a.woff2').write_bytes(b'wOF2' + attempts.MESS + b'\0heron and hxt\0' + attempts.MESS)
    assert said('a.woff2')[1][0].endswith(': list 1, line 3')


@pytest.mark.parametrize('line, inside', [
    ('heron', b'\0heron\0'), ('heron', b'\1\2heron\3'), ('zorb', b'\0Zorb\0'), ('re:hx-\\d+', b'\0hx-7\0'), ('re:kite\\s+fly', b'\1kite\nfly\0'), ('Blue Heron', b'\0Blue\n#\n# Heron\0'),
    ('Gr\u00f6\u00dfe', 'Gr\u00f6\u00dfe'.encode('cp850')), ('Gr\u00f6\u00dfe', b'\0' + 'GR\u00d6\u00dfE'.encode('mac-roman')), ('\u0421\u0430\u043f\u0441\u0430\u043d', '\u0441\u0430\u043f\u0441\u0430\u043d'.encode('koi8-r') + b'\0'),
    ('re:gr\u00f6\u00dfe\\d', 'Gr\u00f6\u00dfe7'.encode('cp1250')), ('Pe\u00f1asco', b'\0' + 'Pe\u00f1asco'.encode('cp1252')), ('\u0152uvre', '\u0152uvre'.encode('cp1252')), ('\u0160koda works', 'one\nby \u0160koda\nworks\n'.encode('cp1250')), ('Pe\u00f1asco works', attempts.PROGRAM + 'by Pe\u00f1asco\nworks\n'.encode('cp1252')), ('\u0160koda', '\u0160koda'.encode('iso8859-2')), ('A\u011fr\u0131', 'A\u011fr\u0131'.encode('cp1254')), ('Gr\u00f6\u00dfe', 'myGr\u00f6\u00dfeTool()'.encode('cp850'))])
def test_a_word_that_stands_alone_among_bytes_is_named(private, line, inside):
    found, closed = leaks.Search([leaks.List(1, private(line))]).look(b'\x7fELF' + attempts.MESS + b'\0' + inside + b'\0' + attempts.MESS)
    assert {term for _, term, _ in found} == {'list 1, line 2'} and closed


def test_each_letter_of_western_europe_is_known_among_bytes(private):
    missed = []
    for letter in filter(str.isalpha, map(chr, range(0xc0, 0x100))):
        found, closed = leaks.Search([leaks.List(1, private('Ab%scde' % letter))]).look(b'\xff\xd8\xff\xe1Exif\0' + ('Ab%scde' % letter).encode('latin-1') + b'\0' + attempts.MESS)
        missed += [letter] * (len({term for _, term, _ in found}) != 1 or not closed)
    assert not missed


@pytest.mark.parametrize('name, code', [('kestrel', 'ascii'), ('\u00c6rfugl', 'latin-1'), ('\u0421\u0430\u043f\u0441\u0430\u043d', 'cp1251')])
def test_the_bytes_around_a_text_in_a_picture_are_no_letters(private, name, code):
    """A length, a checksum or the mark of the next part."""
    search, missed = leaks.Search([leaks.List(1, private(name))]), []
    for more in range(130):
        for text in (name.encode(code) + b' ' + b'.' * more, b'.' * more + b' ' + name.encode(code)):
            pieces = b'!\xfe' + b''.join(bytes([len(text[at:at + 99])]) + text[at:at + 99] for at in range(0, len(text), 99))
            for kind, data in (('jpeg', attempts.jpeg((b'\xfe', text), (b'\xe1', b'x'))), ('png', attempts.png((b'tEXt', b'Title\0' + text))), ('gif', b'GIF89a\1\0\1\0\0\0\0' + pieces + b'\0;')):
                found, closed = search.look(data)
                missed += [(kind, more)] * (not found or [why.partition(' (')[0] for _, why in closed] != ['a picture'])
    assert not missed


@pytest.mark.parametrize('code, text', [
    ('shift-jis', '\u3053\u306e\u6587\u66f8\u306fkestrel\u3067\u3059\u3002'), ('euc-jp', '\u3053\u306e\u6587\u66f8\u306fkestrel\u3067\u3059\u3002'), ('gb18030', '\u8fd9\u4e2a\u9879\u76ee\u53ebkestrel\u3002'),
    ('big5', '\u9019\u500b\u5c08\u6848\u53ebkestrel\u3002'), ('euc-kr', '\uc774 \ud504\ub85c\uc81d\ud2b8\ub294kestrel\uc785\ub2c8\ub2e4'), ('iso2022_jp', '\u3053\u306e\u6587\u66f8\u306fkestrel\u3067\u3059\u3002'), ('cp932', '\u2460\u306f' * 9 + 'kestrel'), ('cp949', '\ub618\ubc25\ub294kestrel'), ('euc-jp', '\u3053\u308c\u306fkestrel')])
def test_a_term_between_letters_that_need_no_space(private, code, text):
    known = [leaks.List(1, private('kestrel', 'Gr'))]
    assert {term for _, term, _ in leaks.Search(known).look(b'one\n' + text.encode(code) + b'\n')[0]} == {'list 1, line 2'}
    assert {term for _, term, _ in leaks.Search(known).look((text * 9).encode(code)[1 if code[:3] == 'cp9' else 0:] + b'\n')[0]} == {'list 1, line 2'}  # one letter is damaged
    assert leaks.Search(known).look('Gr\u00f6\u00dfen f\u00fcr G\u00e4ste\nGr\u00e9goire\n'.encode('latin-1')) == ([], [])


def test_other_codes_cost_little_where_a_term_cannot_stand(private, monkeypatch):
    """A photo makes letters in each code, and a search of them all takes longer than anybody waits."""
    search, read = leaks.Search([leaks.List(1, private('Gr\u00f6\u00dfe', 'heron'))]), []
    hits = search.hits
    monkeypatch.setattr(search, 'hits', lambda text, *rules, **more: read.append(len(text)) or hits(text, *rules, **more))
    for data in (b'\xff\xd8\xff\xe0' + attempts.MESS * 9, 'Nur Gr\u00fc\u00dfe\n'.encode('cp1250') * 99):
        read.clear()
        assert not search.look(data)[0] and len(read) < 4


@pytest.mark.parametrize('key, found', [
    ('eyJ%sfAkE%s.eyJ%s.%s', True), ('eyJ%s-fake%s.eyJ%s.%s', False), ('eyJ%s%s.eyJ%s.%sfake', False), ('eyJfake%s%s.eyJ%s.%s', False)])
def test_a_short_word_in_a_long_key_may_come_up_by_chance(key, found):
    assert bool([*leaks.keys(key % ((attempts.chance(60),) * key.count('%s')))]) == found


def test_only_the_key_itself_says_that_it_is_for_show():
    head, secret = '-----BEGIN ' + 'PRIVATE KEY-----\n', attempts.chance(64)
    for text in ('{"kty": "RSA", "kid": "example", "d": "%s"}', '{"d": "%s", "kid": "example", "kty": "RSA"}', head + 'Comment: ann@example.com\n\n%s'):
        assert [*leaks.keys(text % secret)] and not [*leaks.keys(text % ('example' + secret))]


def test_a_folder_that_is_named_like_an_owner_passes_where_a_file_is_named(box, private, said):
    private('owner:acme')
    box.commit('start', **{'src/acme/core.py': 'x = 1\n'})
    text = box.sh('git', 'log', '-p', '--format=%B')
    assert 'b/src/acme/core.py' in text and said('-', given=text)[0] == 0
    assert said('-', given=''.join('= %s\n' % line for line in text.splitlines()))[0] == 0
    for line in ('see src/acme/core.py', 'diff --git a/vendor/git.example/acme/tools/a.go b/a.go', '+import acme/tools', '--- acme/tools'):
        assert said('-', given='A line.\n%s\n' % line)[0] == 1, line
    start = time.monotonic()
    assert said('-', given='+++ b/' + 'acme/x ' * 100_000)[0] == 1 and time.monotonic() - start < 30  # a line longer than two paths


def test_a_clone_with_a_filter_gets_nothing_to_answer_what_it_has(box, private, monkeypatch):
    """A code host names each pull request.  To get them one by one would take minutes."""
    private('heron')
    box.commit('start', **{'a.txt': 'one\n'})
    box.sh('git', 'push', '-q', 'origin', 'main', 'main:refs/pull/1/head')
    other = box.commit('other', **{'b.txt': 'two\n'})
    box.sh('git', 'push', '-q', 'origin', 'HEAD:refs/pull/2/head')
    for name in ('uploadpack.allowFilter', 'uploadpack.allowAnySHA1InWant'):
        box.sh('git', 'config', name, 'true', cwd=box.remote)
    part = box.tmp / 'part'
    box.sh('git', 'clone', '-q', '--filter=blob:none', box.remote.as_uri(), str(part))
    monkeypatch.chdir(part)
    search = leaks.Search(leaks.lists(None))
    assert search.missing(leaks.branches_of(box.remote.as_uri())) == 1
    assert box.sh('sh', '-c', 'echo %s | git cat-file --batch-check' % other, cwd=part, GIT_NO_LAZY_FETCH='1').endswith(' missing')


def test_what_the_settings_say_of_a_remote_holds_for_the_guard_too(box, private):
    private('heron')
    box.commit('start')
    box.push()
    push = hook(box, '#!/bin/sh\ncat > /dev/null  # another program reads the lines\nexec %s %s/tools/leaks.py --push "$@"\n' % (sys.executable, ROOT))
    asked = box.tmp / 'asked'
    asked.write_text('#!/bin/sh\necho x >> %s/log\nexec git-upload-pack "$@"\n' % box.tmp)
    asked.chmod(0o755)
    box.sh('git', 'config', 'remote.origin.uploadpack', str(asked))
    assert push('main').returncode == 0 and (box.tmp / 'log').read_text()
    box.sh('git', 'notes', 'add', '-m', 'a heron')
    box.sh('git', 'config', 'remote.origin.mirror', 'yes')
    assert push().returncode != 0
    box.sh('git', 'config', 'remote.origin.mirror', 'no')
    assert push('main').returncode == 0


def test_what_the_destination_has_in_another_place_does_not_count_again(box, private):
    private('heron')
    box.commit('start', **{'a.png': attempts.png(), 'a.txt': '%s\n' % '\n'.join(map(str, range(50)))})
    box.push()
    box.sh('git', 'checkout', '-q', '-b', 'side')
    (box.clone / 'x').mkdir()
    box.sh('git', 'mv', 'a.png', 'a.txt', 'x')
    box.commit('move')
    box.push()
    box.sh('git', 'checkout', '-q', 'main')
    box.commit('change', **{'a.png': attempts.png((b'gAMA', b'\0\1\2\3')), 'a.txt': (box.clone / 'a.txt').read_text() + 'a heron\n'})
    box.push()
    push = hook(box)
    box.sh('git', 'checkout', '-q', 'side')
    box.sh('git', 'merge', '-q', '--no-edit', 'main')
    assert 'a heron' in (box.clone / 'x/a.txt').read_text() and push('side').returncode == 0
    box.sh('git', 'checkout', '-q', 'main')
    box.commit('back', **{'a.png': attempts.png()})
    assert push('main').returncode == 0
    box.commit('new', **{'a.txt': 'another heron\n'})
    assert push('main').returncode != 0


def test_a_name_that_the_destination_has_does_not_count_again(box, private, said):
    private('heron')
    box.commit('start')
    box.sh('git', 'push', '-q', 'origin', 'main:heron-2')
    box.commit('more')
    push = hook(box)
    assert push('main:heron-2').returncode == 0
    r = push('main:heron-3')
    assert r.returncode != 0 and 'the name of a branch' in r.stdout + r.stderr and 'rebase' not in r.stderr


def test_a_folder_in_which_nothing_was_looked_at_is_named(box, private, said):
    private('heron')
    box.commit('start', **{'.gitignore': 'dist/\n', 'x/x': 'a heron', 'y/y': 'y'})
    box.write('dist/index.html', 'a heron')
    code, out, err = said('dist')
    assert (code, out) == (2, []) and 'git ignores all that is in dist' in err
    box.sh('git', 'sparse-checkout', 'set', 'y')
    code, out, err = said('.')
    assert (code, out) == (0, []) and 'leaves files out, 1 in all' in err


@pytest.mark.parametrize('before, after', [
    ('We saw a Kes-\ntan here', 'We saw a Kes-\ntrel here'), ('We saw a Kes-\ntan *here*', 'We saw a Kes-\ntrel *here*'), ('We saw a Kes=\ntan caf=C3=A9', 'We saw a Kes=\ntrel caf=C3=A9'),
    ("a = 'ke' +\n 'st' +\n 'r' 'on'", "a = 'ke' +\n 'st' +\n 'r' 'el'"), ('a K=65s<i\n class="x"\n>tan *is*', 'a K=65s<i\n class="x"\n>trel *is*'), ('%s kes\ntan is here' % ('x' * 70), '%s kes\ntrel is here' % ('x' * 70)), ("a = 'kes' + \\\n 'tan'", "a = 'kes' + \\\n 'trel'"),
    ('%s =\nand kes=\ntan here' % ('x' * 70), '%s =\nand kes=\ntrel here' % ('x' * 70)), tuple('\n'.join(re.findall('.{1,60}', (b'Some words. ' * 9 + word).hex())) for word in (b'nothing at all', b'the Kestrel is'))])
def test_a_term_counts_where_only_the_last_of_its_lines_is_new(box, private, said, before, after):
    private('kestrel')
    box.commit('start', **{'a.txt': before + '\n'})
    commit = box.commit('more', **{'a.txt': after + '\n'})
    assert before.splitlines()[0] == after.splitlines()[0]
    code, out, _ = said('--history')
    first = next((n for n, line in enumerate(after.splitlines(), 1) if re.search("kes|k=65s|'ke'", line.lower())), 1)
    assert (code, out) == (1, ['a.txt:%d in commit %s: list 1, line 2' % (first, commit[:12])])


def test_each_form_knows_which_lines_it_is_made_of():
    """Whatever stands together, also a sign that the guard uses itself, plain or written in another way."""
    forms = sys.modules['leaks_forms']
    pieces = ('=?utf-8?Q?a=62?=\n =?utf-8?Q?c?=', '=?x?B?###?=\n =?x?B?###?=', '=\n', 'ab', "\\'ff", '\uffff', '\\uffff', '"\n"', '-\n', '<b\n>', '<!--\n\n-->', '\n')
    for text in map(''.join, itertools.product(pieces, repeat=4)):
        last = 1 + text.count('\n')
        assert forms.numbered(forms.unescaped(text))[1][-1][1] == last, text
        for form, lines in forms.forms(text):
            assert lines is None and form.count('\n') == last - 1 or len(lines) == form.count('\n') + 1 and all(1 <= a <= b <= last for a, b in map(forms.span, lines)), text


def test_a_term_that_was_there_does_not_count_where_the_line_before_it_is_new(box, private, said):
    private('kestrel')
    for before, after in (('one', '%s and then it goes on' % ('some words ' * 6)), ('x: YWJjZGVmZ2hpamtsbW5vcHFyc3R1dnd4eXphYmNkZWZnaGlqa2xtbm9wcXJzdHV2d3h5eg==', 'x: YWJjZGVmZ2hpamtsbW5vcHFyc3R1dnd4eXphYmNkZWZnaGlqa2xtbm9wcXJzdHV2d3h5e1=')):
        box.commit('start', **{'a.txt': '%s\nkestrel here\nmore\n' % before})
        box.push()
        box.commit('more', **{'a.txt': '%s\nkestrel here\nmore\n' % after})
        assert hook(box)('main').returncode == 0


def test_a_term_that_was_there_does_not_count_again_in_other_letters_or_among_bytes(box, private, said):
    private('Gr\u00f6\u00dfe', '\u0160koda', 'kestrel')
    files = {'latin.txt': 'Gr\u00f6\u00dfe\n'.encode('latin-1'), 'other.txt': '\u0160koda, a car\n'.encode('cp1250'), 'a.jpg': b'\xff\xd8\xff\0' + 'kestrel Gr\u00f6\u00dfe'.encode('latin-1') + b'\0\n'}
    for data in (b'one\n', b'two\n'):
        for name, first in files.items():
            (box.clone / name).write_bytes(first + data)
        box.sh('git', 'add', '-A')
        commit = box.commit('more')
    lines = said('--history')[1]
    assert {re.split(':| in commit', line)[0] for line in lines if 'list 1' in line} == set(files) and [line for line in lines if commit[:12] in line and 'list 1' in line] == []


def test_what_to_do_is_said_with_what_was_found(box, private, said):
    private('heron')
    box.commit('start', **{'a.md': 'a heron\n' * 9, 'b/new-heron.md': '', 'c.txt': 'ghp_' + attempts.chance(36)})
    code, out, err = said('--history')
    assert code == 1 and [line.partition(' in commit')[0] for line in out[:7]] == ['a.md:%d' % n for n in range(1, 6)] + ['  and 4 more lines like the last one', 'b/***, its name']
    assert 'git commit --amend' in err and 'have it replaced if it was real' in err and 'leaks.seen' in err and '11 found.  The number after a list is the line in it' in err
    _, _, err = said('c.txt')
    assert 'line in it' not in err and '--amend' not in err


def test_a_key_in_a_message_passes_once_somebody_has_looked(box, private, said):
    private('heron')
    commit = box.commit('start ghp_' + attempts.chance(36), **{'a.md': ''})
    assert said('--history')[1] == ['commit %s, its message or who made it: what looks like a key, GitHub (%s)' % (commit[:12], commit)]
    box.sh('git', 'config', '--add', 'leaks.seen', commit)
    assert said('--history')[0] == 0


def test_a_fault_of_the_guard_itself_does_not_pass(box, private, said, monkeypatch):
    private('heron')
    monkeypatch.setattr(leaks, 'opened', lambda data: 1 / 0)
    box.sh('git', 'config', 'leaks.unread', 'name')  # that is for what cannot be read, and not for this
    code, out, err = said('-', given='fine')
    assert code == 2 and out[0].startswith('the text: cannot be read, the guard itself failed on it: ZeroDivisionError in test_leaks.py, line ') and 'leaks.seen' in err
    monkeypatch.setattr(leaks.Search, 'files', lambda *a: 1 / 0)
    code, out, err = said('-', given='fine')
    assert (code, out) == (2, []) and 'not checked: the guard itself failed, ZeroDivisionError in test_leaks.py' in err


def test_a_file_in_such_a_folder_is_named_and_so_is_nothing_of_a_remote(box, private, said):
    private('owner:acme', 'zorb')
    box.commit('start', **{'src/acme/core.py': 'one\n'})
    box.sh('git', 'push', '-q', 'origin', 'main:acme/topic')
    box.sh('git', 'remote', 'rename', 'origin', 'acme')
    assert said('--history')[:2] == (0, [])
    start = box.commit('more', **{'src/acme/core.py': 'one\na zorb\n'})
    assert said('.')[1] == ['src/acme/core.py:2: list 1, line 3']
    assert said('--history')[1] == ['src/acme/core.py:2 in commit %s: list 1, line 3' % start[:12]]
    box.commit('and more', **{'node_modules/@acme/hidden/a.js': 'x'})
    out = said('--history')[1]
    assert any('its name' in line for line in out) and 'hidden' not in ''.join(out)


def test_a_large_folder_that_goes_away_costs_no_time(box, private):
    """Only what is most like the new file may have been it before."""
    pictures = {'old/%02d.png' % n: attempts.png() + bytes(n) for n in range(40)}
    box.commit('start', **pictures, **{'old/a.svg': drawing(1)})
    for name in (*pictures, 'old/a.svg'):
        (box.clone / name).unlink()
    box.commit('more', **{'new.png': attempts.png() + bytes(99), 'b/a.svg': drawing(2)})
    search = leaks.Search([leaks.List(1, private('heron'))])
    search.commits(['HEAD', '^HEAD~1'])
    assert len(search.known) < 25 and [name.partition(' ')[0] for name in search.closed] == ['new.png']


def drawing(number):
    return '<svg id="%d"><image href="data:image/png;base64,%s"/></svg>' % (number, attempts.base64_of(attempts.png() + bytes(500)))


def test_what_is_packed_in_a_text_counts_together(private, monkeypatch):
    monkeypatch.setitem(leaks.opened.__globals__, 'LARGEST', 100_000)
    search = leaks.Search([leaks.List(1, private('heron'))])
    rows = [attempts.base64_of(gzip.compress(b'%d' % n + bytes(30_000))) for n in range(6)]
    assert search.look('\n'.join(rows[:1]).encode())[1] == [] and any('holds too much' in why for _, why in search.look('\n'.join(rows).encode())[1])


def test_a_fault_in_one_part_of_a_file_leaves_the_others(private, monkeypatch):
    part = leaks.Search.part
    monkeypatch.setattr(leaks.Search, 'part', lambda search, number, *more: 1 / 0 if number == 1 else part(search, number, *more))
    found, closed = leaks.Search([leaks.List(1, private('heron'))]).look(attempts.packed({'a.txt': 'x', 'b.txt': 'a heron'}))
    assert [term for _, term, _ in found] == ['list 1, line 2'] and [why[:23] for _, why in closed] == ['the guard itself failed']


@pytest.mark.parametrize('line', ['O\u2019Brien', 'Blue\u2013Heron', 'Blue\u00a0Heron', 'Heron\u00a0', '\u200bHeron', 'owner:Gr\u00f6\u00dfe', 're:Gr\u00f6\u00dfe\\d', '\u2460', 'Heron \u00bd', '\u0421\u0430\u043f\u0441\u0430\u043d \u2116 7'])
def test_no_line_of_a_list_makes_the_guard_fail(box, private, line):
    """What is no UTF-8 is read in other codes too, and there each term has to fit."""
    term = line.partition(':')[2].replace('\\d', '7') + '/tools' if ':' in line else line
    search = leaks.Search([leaks.List(1, private('zorb', line))])
    for data in (attempts.png(), attempts.packed({'a.txt': 'a zorb', 'b.txt': term + ' '}), 'Gr\u00fc\u00dfe, zorb'.encode('latin-1')):
        found, closed = search.look(data)
        assert not [why for _, why in closed if 'itself failed' in why]
        assert data.startswith(b'\x89PNG') or {term for _, term, _ in found} == ({'list 1, line 2', 'list 1, line 3'} if data.startswith(b'PK') else {'list 1, line 2'})
    box.commit('start', GIT_AUTHOR_NAME='Jos\u00e9', **{'a.txt': 'one'})
    search.commits(['HEAD'])
    assert not search.closed and not search.found


def test_a_pattern_with_an_accent_is_found_in_encoded_text(private):
    search = leaks.Search([leaks.List(1, private('re:gr\u00f6\u00dfe\\d'))])
    for text in (json.dumps({'a': 'die Gr\u00f6\u00dfe7'}), attempts.base64_of('die Gr\u00f6\u00dfe7'.encode()), 'die%20Gr%C3%B6%C3%9Fe7'):
        assert [term for _, term, _ in search.look(text.encode())[0]] == ['list 1, line 2']


def test_whoever_reads_only_the_first_line_or_knows_few_letters_gets_an_answer(box, private):
    path = private('heron')
    box.write('\u2192.md', 'a heron\n' * 9)
    for i in range(99):
        box.write('heron%d.md' % i, 'heron')
    command = '"%s" "%s/tools/leaks.py" --list "%s" . ; echo "code $?" >&2' % (sys.executable, ROOT, path)
    got = subprocess.run(['bash', '-c', '{ %s; } | head -1' % command], cwd=box.clone, capture_output=True, text=True, env={**os.environ, 'PYTHONUNBUFFERED': '1'})
    assert 'code 1' in got.stderr and 'Traceback' not in got.stderr and got.stdout.count('\n') == 1
    got = subprocess.run(['bash', '-c', command], cwd=box.clone, capture_output=True, text=True, env={**os.environ, 'PYTHONIOENCODING': 'ascii'})
    assert 'code 1' in got.stderr and '\\u2192.md:1: list 1, line 2' in got.stdout


def test_the_options_are_seen_also_where_only_ps_shows_them(box, private):
    """As on macOS.  This `ps` takes all behind the first `=` of an `-o` for the title of that column, as POSIX says."""
    private('heron')
    ps = box.tmp / 'bin' / 'ps'
    ps.write_text('''#!%s
import sys
words, columns = sys.argv[1:], []
while words:
    word = words.pop(0)
    if word == '-o':
        name, _, title = words.pop(0).partition('=')
        columns.append((name, title))
    elif word == '-p':
        number = words.pop(0)
line = open('/proc/%%s/cmdline' %% number).read().replace(chr(0), ' ')
shown = {'args': line, 'ppid': open('/proc/%%s/stat' %% number).read().rpartition(')')[2].split()[1]}
if any(title for _, title in columns):
    print(' '.join(title for _, title in columns))
print(' '.join(shown[name] for name, _ in columns))
''' % sys.executable)
    ps.chmod(0o755)
    push = hook(box, '''#!/bin/sh
exec %s -c 'import sys; sys.path.insert(0, "%s/tools"); import leaks; leaks.PROC = "/nowhere"; sys.exit(leaks.main(["--push", *sys.argv[1:]]))' "$@"
''' % (sys.executable, ROOT))
    box.sh('git', '-C', str(box.remote), 'config', 'receive.advertisePushOptions', 'true')
    box.commit('start', **{'a.md': 'one'})
    refused = push('main', '-o', 'title=a heron')
    assert refused.returncode != 0 and 'an option of the push (-o): list 1, line 2' in refused.stdout + refused.stderr
    assert push('main', '-o', 'title=a robin').returncode == 0


def test_a_push_with_nothing_new_looks_at_what_is_only_here(box, private, said, monkeypatch):
    """Another program in the hook may have taken the lines that git wrote."""
    private('heron')
    box.commit('start', **{'a.md': 'one'})
    box.sh('git', 'push', '-q', 'origin', 'main')
    box.sh('git', 'tag', 'here', 'HEAD:a.md')
    box.sh('git', 'push', '-q', 'origin', 'here')
    code, out, err = said('--push', 'origin', str(box.remote))
    assert (code, out) == (0, []) and err.count('\n') == 1 and 'does not show the command' in err  # there is none above this test
    box.commit('more', **{'a.md': 'heron'})
    code, out, err = said('--push', 'origin', str(box.remote))
    assert code == 1 and out[0].startswith('a.md:1 in commit') and 'git named nothing that it sends' in err
    assert said('--push', 'origin', str(box.remote), given='(delete) %s refs/heads/x %s' % ('0' * 40, '1' * 40))[0] == 0
    for words, found in ((['origin', 'main'], 1), (['--follow-tags', 'origin', 'main'], 1), (['origin', '-d', 'more'], 0), (['origin', 'nowhere'], 2)):
        monkeypatch.setattr(leaks, 'command_of_push', lambda words=words: (words, True))
        assert said('--push', 'origin', str(box.remote))[0] == found


@pytest.mark.parametrize('words, exact, code, why', [
    (['origin', 'main:new'], True, 0, ''),  # what else lies there is nobody's wish
    (['origin', 'mine'], True, 1, 'did not say that it sends mine'),
    (['-q', '--repo', 'origin', 'origin', 'main:new', '+mine:shared'], True, 1, 'did not say that it sends shared'),
    (['origin', 'refs/heads/mi*:refs/heads/*'], True, 1, 'did not say'),
    (['--all', 'origin'], True, 1, 'did not say that it sends refs/heads/mine'),
    (['--mir', 'origin'], True, 1, 'did not say'),
    (['origin', ':'], True, 1, 'did not say'),
    (['origin'], True, 0, ''),
    (['origin', 'refs/heads/*', '^refs/heads/mi*'], True, 0, ''),
    (['origin', '--delete', 'mine'], True, 0, ''),
    (['-fd', 'origin', 'mine'], True, 0, ''),
    (['--tags', 'origin'], True, 0, ''),
    (['origin', 'main:new', '-o', 'title=heron'], True, 1, ''),
    (['origin', 'main:new', '--push-option=heron'], True, 1, ''),
    (['--receive-pack', 'heron', 'origin', 'main:new'], True, 0, ''),
    (['origin', '--recurse-submodules', 'on-demand', 'main:new'], True, 0, ''),
    (['origin', 'main:new', '-o', 'a', 'heron'], False, 1, ''),  # here the borders between the words are lost
    (['origin', 'a-heron:new'], False, 0, 'nothing looked at a branch'),  # a name that stays here
    (['origin', 'nowhere'], False, 0, 'nothing looked at nowhere'),
    (['origin', 'nowhere'], True, 2, 'names a branch that is not here'),
    (['--pu=heron', 'origin', 'main:new'], True, 1, ''),
    (None, True, 1, 'did not say'),
    (None, True, 1, 'does not show the command'),
    (None, False, 1, 'does not show the command')])
def test_git_tells_nothing_of_a_branch_that_it_refuses(box, private, said, monkeypatch, words, exact, code, why):
    """Only the command says that somebody wanted to send it, and another branch may take its commits there."""
    private('heron')
    start = box.commit('start')
    box.commit('theirs')
    box.sh('git', 'push', '-q', 'origin', 'main:mine', 'main:shared')
    box.sh('git', 'reset', '-q', '--hard', start)
    box.commit('a heron')
    box.sh('git', 'branch', 'mine')
    box.sh('git', 'reset', '-q', '--hard', start)
    told = 'refs/heads/main %s refs/heads/new %s' % (box.commit('fine'), '0' * 40)
    monkeypatch.setattr(leaks, 'command_of_push', lambda: (words, exact))
    got, _, err = said('--push', 'origin', str(box.remote), given=told)
    assert got == code and why in err and ('did not say' in why or 'did not say' not in err or words is None), err
    if words == ['origin']:  # what a push without the name of a branch sends
        for name, value in (('push.default', 'matching'), ('remote.origin.push', 'mine')):
            box.sh('git', 'config', name, value)
            assert said('--push', 'origin', str(box.remote), given=told)[0] == 1
            box.sh('git', 'config', '--unset', name)


def test_the_command_is_found_above_other_programs(box, private):
    private('heron')
    push = hook(box, '#!/bin/sh\nsh -c \'%s %s/tools/leaks.py --push "$0" "$@"; exit $?\' "$@"\nexit $?\n' % (sys.executable, ROOT))
    box.commit('start')
    assert push('main').returncode == 0
    box.commit('more')
    refused = push('main', '-o', 'title=the heron')
    assert refused.returncode != 0 and 'an option of the push' in refused.stdout + refused.stderr


def test_git_gets_the_names_as_they_were_typed(box, private):
    """A colon in the words of a message, an accent that stands by itself, and a program whose name is cut within a letter."""
    private('heron')
    path = box.tmp / 'aaaaaaaaaaaaaa\u00e9'
    path.write_text('#!/bin/sh\n%s %s/tools/leaks.py --push "$@"\nexit $?\n' % (sys.executable, ROOT))
    path.chmod(0o755)
    push = hook(box, '#!/bin/sh\n%s "$@"\nexit $?\n' % path)
    box.commit('start')
    box.commit('fix: typo')
    box.sh('git', 'branch', 'Gru\u0308n')
    for name in ('HEAD^{/fix: typo}:refs/heads/x', 'Gru\u0308n', 'Gru\u0308n:refs/heads/y', '+main:z'):
        got = push(name)
        assert got.returncode == 0, got.stderr


def test_the_destination_is_asked_and_no_mirror_of_it(box, private):
    commit = box.commit('start', **{'a.md': 'one'})
    box.sh('git', 'push', '-q', 'origin', 'main')
    box.sh('git', 'config', 'url.%s/nowhere/.insteadOf' % box.tmp, '%s/' % box.tmp)
    assert leaks.branches_of(str(box.remote))[-1] == [commit.encode(), b'refs/heads/main']


def test_the_history_says_which_branches_are_not_here(box, private, said):
    private('heron')
    box.commit('start', **{'a.md': 'one'})
    box.sh('git', 'push', '-q', 'origin', 'main')
    assert said('--history') == (0, [], '')
    other = box.tmp / 'other'
    box.sh('git', 'clone', '-q', str(box.remote), str(other))
    box.sh('git', '-C', str(other), 'commit', '-q', '--allow-empty', '-m', 'theirs')
    box.sh('git', '-C', str(other), 'push', '-q', 'origin', 'HEAD:side')
    code, _, err = said('--history')
    assert code == 0 and '1 branches or others of origin are not here' in err
    box.remote.rename(box.tmp / 'away')
    code, _, err = said('--history')
    assert code == 0 and 'nobody knows how many branches' in err


@pytest.mark.parametrize('text', [
    ("'q'" + ' ' * 900 + '|\n') * 40, '+' * 40000 + '.', '-----BEGIN ' + 'PRIVATE KEY-----\n' + 'level: error msg: no key\n' * 400, '\\' * 40000, '"kty" "d":' * 4000, '<!-- ' * 8000, 'blue ' * 8000, '=?' * 20000,
    '%PDF-1.4\n' + 'stream\n' * 32000, '"kty": "RSA", ' * 3000, 'sk-' * 20000, 'sk-A1-' * 10000, 'eyJ' * 20000 + '.eyJ', 'a://b:cccccccc' * 3000, 'a://b:' + 'testmongodbpassword' * 40 + '!@h.io/x', '1, 2,\n' * 6000, 'a.' * 400000 + ' ://'], ids=lambda text: text[:20])
def test_no_text_keeps_it_busy(private, text):
    began = time.monotonic()
    leaks.unfit(text, [leaks.List(1, private('Blue Heron', 'owner:acme'))])
    assert time.monotonic() - began < 30  # what is wrong would take many minutes


def test_it_says_that_it_still_works(box, private, said, monkeypatch):
    private('heron')
    box.write('a.md', 'x')
    clock = iter(range(0, 9999, 15))
    monkeypatch.setattr(leaks.time, 'monotonic', lambda: next(clock))
    code, _, err = said('.')
    assert code == 0 and 'still reading, 0 of ' in err


def test_a_message_in_letters_that_nobody_knows_does_not_pass(box, private, said):
    private('heron')
    box.commit('start', **{'a.txt': 'one'})
    raw = box.sh('git', 'cat-file', 'commit', 'HEAD').replace('\n\n', '\nencoding klingon-1\n\n', 1)
    box.sh('git', 'update-ref', 'refs/heads/odd', subprocess.run(['git', 'hash-object', '-t', 'commit', '-w', '--stdin'], cwd=box.clone, input=raw, capture_output=True, text=True, check=True).stdout.strip())
    odd = box.sh('git', 'rev-parse', 'odd')
    box.commit('a heron')
    code, out, _ = said('--history')  # and all that is found elsewhere is said too
    assert code == 1 and any('in letters of another code than it says (%s)' % odd in line for line in out) and any('its message or who made it: list 1, line 2' in line for line in out)
    box.sh('git', 'reset', '-q', '--hard', 'HEAD~1')
    assert said('--history')[0] == 2
    box.sh('git', 'config', 'leaks.seen', odd)
    assert said('--history')[:2] == (0, [])


def test_what_grows_without_end_is_not_read_and_does_not_pass(box, private, said, monkeypatch):
    private('heron')
    monkeypatch.setattr(sys.modules['leaks_forms'], 'LARGEST', 5000)
    (box.clone / 'a.gz').write_bytes(gzip.compress(b'x' * 6000))
    (box.clone / 'b.gz').write_bytes(gzip.compress(b'a heron'))
    code, out, _ = said('a.gz', 'b.gz')
    assert code == 1 and out[0] == 'b.gz, in what is packed there:1: list 1, line 2' and out[1].startswith('a.gz: cannot be read, it holds too much (')


def test_a_pattern_that_fits_everything_is_refused(private, said):
    private('re:(heron|)')
    assert said('-', given='x')[0] == 2


def test_the_second_reader_sees_which_lines_are_public_already(box, private, said):
    private('heron', 'private:%s' % (box.tmp / 'team' / 'hidden'), 'owner:acme')
    box.commit('start', **{'a.md': 'one line\n\n- an item\n', 'b/c.txt': '  two\n'})
    box.sh('git', 'push', '-q', 'origin', 'main')
    out = box.tmp / 'marked.txt'
    text = 'one line\n\n+  two\n+one line more\n- an item\n= mine\none lin'
    assert said('--mark', str(box.remote), str(out), '-', given=text) == (0, [], '')
    assert out.read_text() == '= one line\n  \n= +  two\n  +one line more\n= - an item\n  = mine\n  one lin\n'
    out.unlink()
    box.commit('more', **{'a.md': 'one line\nheron\n'})
    box.sh('git', 'push', '-q', 'origin', 'main')
    assert said('--mark', str(box.remote), str(out), '-', given='heron')[0] == 1 and not out.exists()  # public already, but still a finding
    for name in ('acme/tools', 'mirror'):
        box.sh('git', 'clone', '-q', '--bare', str(box.remote), str(box.tmp / name))
    box.sh('git', 'config', '--global', 'url.%s/mirror.insteadOf' % box.tmp, str(box.tmp / 'nothing'))  # the address of a private one is not made public by that
    for url in ('git@git.example:acme/tools', str(box.tmp / 'team' / 'hidden'), str(box.tmp / 'nothing'), str(box.tmp / 'acme' / 'tools')):
        assert said('--mark', url, str(out), '-', given=text)[0] == 2 and not out.exists()
    box.sh('git', 'clone', '-q', str(box.remote), str(box.tmp / 'other'))
    box.sh('git', '-C', str(box.tmp / 'other'), 'commit', '-q', '--allow-empty', '-m', 'theirs')
    box.sh('git', '-C', str(box.tmp / 'other'), 'push', '-q', 'origin', 'HEAD:main')
    code, _, err = said('--mark', str(box.remote), str(out), '-', given=text)
    assert code == 2 and 'git fetch' in err


def test_only_what_everybody_can_read_is_marked_as_public(box, private, said, monkeypatch):
    private('acme/hidden')
    box.commit('start', **{'a.md': 'one\n'})
    box.sh('git', 'push', '-q', 'origin', 'main')
    out, asked, real = box.tmp / 'marked.txt', [], subprocess.run
    monkeypatch.setattr(leaks.subprocess, 'run', lambda words, **more: asked.append((words, more.get('env'))) or real(words, **more))
    for name in ('GIT_ASKPASS', 'SSH_ASKPASS'):  # a program that knows the password
        monkeypatch.setenv(name, 'echo')
    box.sh('git', 'config', 'http.proxy', 'http://ann:secret@proxy.example')
    out.write_text('= an older one\n')
    for url in ('https://git.example/acme/hidden', 'https://me:word@git.example/acme/tools', 'https://me@git.example/acme/tools', 'file://me@' + str(box.remote)):
        assert said('--mark', url, str(out), '-', given='one')[0] == 2 and not out.exists()
        assert not [words for words, _ in asked if 'ls-remote' in words]
    assert said('--mark', str(box.remote), str(out), '-', given='one')[0] == 0 and out.read_text() == '= one\n'
    words, env = next((words, env) for words, env in asked if 'ls-remote' in words)
    assert not {'GIT_ASKPASS', 'SSH_ASKPASS'} & set(env) and 'secret' not in ' '.join(words) and 'http://ann:secret@proxy.example' in env.values()


def test_what_is_only_named_is_marked_too(box, private, said):
    private('heron')
    box.commit('start', **{'a.md': 'one\n'})
    box.sh('git', 'push', '-q', 'origin', 'main')
    out, text = box.tmp / 'marked.txt', 'one\ndata:image/png;base64,' + attempts.base64_of(attempts.png())
    assert said('--mark', str(box.remote), str(out), '-', given=text)[0] == 2 and not out.exists()
    box.sh('git', 'config', 'leaks.unread', 'name')
    assert said('--mark', str(box.remote), str(out), '-', given=text)[0] == 0 and out.read_text().startswith('= one\n  data')
    (box.tmp / 'link').symlink_to(out)
    assert said('--mark', str(box.remote), str(box.tmp / 'link'), '-', given='a heron')[0] == 1 and out.read_text() == ''  # nor an older one where a link leads
    path = str(box.clone / 'a.md')
    with pytest.raises(SystemExit):
        leaks.main(['--mark', str(box.remote), path, path])
    code, _, err = said('--mark', str(box.remote), path, str(out))  # the two in the wrong order
    assert code == 2 and 'did not write' in err and (box.clone / 'a.md').read_text() == 'one\n'


def test_each_failed_question_to_git_holds_a_push(box, private, said, monkeypatch):
    private('heron')
    refs = 'refs/heads/main %s refs/heads/main %s' % (box.commit('start'), '0' * 40)
    asked, real = [], leaks.run

    def run(*args, **more):
        asked.append(args)
        return subprocess.CompletedProcess(args, 128, b'', b'broken') if len(asked) == broken else real(*args, **more)

    monkeypatch.setattr(leaks, 'run', run)
    monkeypatch.setattr(leaks, 'command_of_push', lambda: (['origin', 'main', 'main:other'], True))
    broken = 0
    assert said('--push', 'origin', str(box.remote), given=refs)[0] == 0
    for broken in range(1, len(asked) + 1):
        asked.clear()
        assert said('--push', 'origin', str(box.remote), given=refs)[0] == 2, asked[broken - 1]


def test_what_lies_in_a_file_is_found_and_not_only_named(private):
    search, unread = leaks.Search([leaks.List(1, private(*attempts.TERMS.splitlines()))]), []
    for name, (_, data) in attempts.FILES.items():
        found, closed = search.look(data.encode() if isinstance(data, str) else data)
        unread += [] if found else [name]
        assert found or closed
    assert unread == ['a locked zip', 'a broken zip', '7z', 'zstd', 'rar', 'a picture', 'a picture behind a zip', 'packed text behind a script', 'a program with a zip behind it',
                      'a picture in a notebook', 'a program in a text', 'a program for Windows in a text', 'a program in strings of code', 'a program in rows of code', 'an older document in a mail', 'an icon in a page', 'letters for a page in its style', 'packed bytes behind wide letters', 'a locked zip in a mail', 'a patch with a file that is no text', 'a file kept elsewhere']


def test_what_was_unpacked_does_not_count_again():
    assert sys.modules['leaks_forms'].without(b'one two three', [(4, 7)]) == b'one \n three'


@pytest.mark.parametrize('before', range(48, 58))
def test_a_term_across_the_lines_of_base64(private, before):
    text = base64.encodebytes(b'x' * before + b' Kestrel ' + b'y' * 60).decode()
    known = [leaks.List(1, private('Kestrel'))]
    for way in (text, json.dumps({'content': text}), ''.join('+    %s\n' % line for line in text.splitlines())):
        assert leaks.unfit(way, known)


def test_a_text_in_wide_letters_without_a_mark_is_read_whole():
    for code in ('utf-16-le', 'utf-16-be'):
        assert leaks.as_text('Ein Gr\u00fcnfink\n'.encode(code)) == ('Ein Gr\u00fcnfink\n', True)


def test_a_term_is_found_in_whatever_is_packed_in_whatever(private):
    search, missed = leaks.Search([leaks.List(1, private('Blue Heron', 'Gr\u00fcnfink'))]), []
    for inner, outer in itertools.product(attempts.WAYS, repeat=2):
        for text in ('the blue-heron, "leek"', 'ein Gr\u00fcnfink, \u3053\u308c', 'it is\nblue <b>heron</b>\nand'):
            packed = 'x: %s\n' % attempts.WAYS[outer]('soup for %s, salt' % attempts.WAYS[inner](text))
            missed += [] if search.look(packed.encode())[0] else [(inner, outer)]
    assert missed == []


def test_no_text_keeps_a_push_waiting(box, private, said, monkeypatch):
    private('heron')
    slow = '(?:a|%s)*b' % 'aa'  # put together here, so that a scanner doesn't take it for a mistake
    monkeypatch.setattr(leaks, 'LONGEST', (1, 10 ** 9))
    monkeypatch.setattr(leaks, 'keys', lambda text: re.finditer(slow, 'a' * 60 * ('slow' in text)))  # this would take years
    box.commit('start', **{'a.txt': 'slow\n', 'b.txt': 'a heron\n'})
    code, out, err = said('.')
    assert code == 1 and [line.partition(' (')[0] for line in out] == ['b.txt:1: list 1, line 2', 'a.txt:1: cannot be read, it takes too long']
    box.sh('git', 'config', '--add', 'leaks.seen', box.sh('git', 'hash-object', 'a.txt'))
    (box.clone / 'b.txt').write_text('fine')
    assert said('.')[0] == 0
    box.commit('a slow one')
    commit = box.sh('git', 'rev-parse', 'HEAD')
    assert 'commit %s, its message or who made it: cannot be read, it takes too long (%s)' % (commit[:12], commit) in said('--history')[1]
    box.write('c.txt', 'a heron, and then slow\n')
    assert [line.partition(' (')[0] for line in said('c.txt')[1]] == ['c.txt:1: list 1, line 2', 'c.txt:1: cannot be read, it takes too long']
    monkeypatch.setattr(leaks, 'opened', lambda data: re.finditer(slow, 'a' * 60 * (len(data) > 9)))
    box.write('c.txt', 'a heron, and then nothing\n')
    assert [line.partition(' (')[0] for line in said('c.txt')[1]] == ['c.txt:1: list 1, line 2', 'c.txt: cannot be read, it takes too long']


def test_all_that_lies_in_one_file_shares_the_time(private, monkeypatch):
    monkeypatch.setattr(leaks, 'LONGEST', (1, 10 ** 9))
    search = leaks.Search([leaks.List(1, private('Gr\u00fcnfink', 'heron'))])
    slow, compare = [], search.compare
    monkeypatch.setattr(search, 'compare', lambda text, *more: (compare(text, *more), 'slow' in text and (slow.append(text), leaks.time.sleep(0.6))))
    for data in (attempts.packed({'heron.txt': 'x', **{'%d.txt' % n: 'slow' for n in range(9)}}), 'heron, slow: Gr\u00fcnfink'.encode('cp850')):
        slow.clear()
        found, closed = search.look(data)
        assert found and [why for _, why in closed if 'too long' in why] and len(slow) < 4


def alternatives(pattern):
    """(start, end) of each alternative in a regular expression, at any depth."""
    starts, at, inside = [[0]], 0, False
    while at < len(pattern):
        sign = pattern[at]
        if sign == '\\':
            at += 1
        elif inside:
            inside = sign != ']'
        elif sign == '[':
            inside = True
            at += pattern[at + 1:at + 2] == '^'
        elif sign == '(':
            head = re.match(r'\((?:\?(?:[:=!>]|<[=!]|[a-z]*-?[a-z]*:))?', pattern[at:])[0]
            starts.append([at + len(head)] if '=' not in head and '!' not in head else [None])
            at += len(head) - 1
        elif sign == '|':
            starts[-1].append(at + 1)
        elif sign == ')':
            places = starts.pop()
            yield from [(a, b - 1) for a, b in zip(places, [*places[1:], at + 1])] if len(places) > 1 and places[0] is not None else ()
        at += 1
    yield from zip(starts[0], [*(n - 1 for n in starts[0][1:]), len(pattern)]) if len(starts[0]) > 1 else ()


HEX, SMALL = '0123456789abcdef', 'abcdefghijklmnopqrstuvwxyz0123456789'
MORE_KEYS = [
    *('gh%s_%s' % (c, attempts.chance(36)) for c in 'ours'), 'ghs_12345678_' + 'eyJ' + attempts.chance(60), *('gl%s-%s' % (kind, attempts.chance(20)) for kind in 'ptt dt rt cbt soat ft oas imt agent ffct'.split()), 'GR13489' + '41' + attempts.chance(20),
    'ATCTT3' + attempts.chance(60), *('sk-%s-%s' % (kind, attempts.chance(60)) for kind in ('svcacct', 'admin')), 'ya29' + '.a0' + attempts.chance(80), 'api_org_' + attempts.chance(34), 'lsv2_' + 'sk_%s_%s' % (attempts.chance(32, HEX), attempts.chance(10, HEX)),
    *(kind + attempts.chance(16, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567') for kind in ('AS' + 'IA', 'AB' + 'IA', 'AC' + 'CA')), 'AB' + 'SK' + attempts.chance(120), 'SharedAccess' + 'Key=' + attempts.chance(43) + '=', 'xapp-' + '1-A0B1C2D3-' + attempts.chance(30),
    *('https://hooks.slack.com/' + '%s/T0A1B2C3D/%s' % (kind, attempts.chance(40)) for kind in ('workflows', 'triggers')), 'M' + attempts.chance(23) + '.' + attempts.chance(6) + '.' + attempts.chance(30), 'https://discordapp.com/api/' + 'webhooks/%s/%s' % (attempts.chance(18, '123456789'), attempts.chance(68)),
    'dckr_' + 'oat_' + attempts.chance(32), 'doo_' + 'v1_' + attempts.chance(64, HEX), 'fm2_' + attempts.chance(120), 'fm1a_' + attempts.chance(120), 'sb_' + 'secret_' + attempts.chance(31), 'pscale_' + 'pw_' + attempts.chance(43), 'pscale_' + 'oauth_' + attempts.chance(43),
    *('dp.%s.%s' % (kind, attempts.chance(43)) for kind in 'st ct sa scim audit'.split()), 'sntrys_' + attempts.chance(60), 'glc_' + attempts.chance(60), 'lin_' + 'oauth_' + attempts.chance(64), 'rk_' + 'live_' + attempts.chance(24), 'sk_' + 'test_' + attempts.chance(24), 'whsec_' + attempts.chance(32),
    *('shp%s_%s' % (kind, attempts.chance(32, HEX)) for kind in ('ca', 'pa', 'ss')), 'task-sk-' + attempts.chance(12), '{"d": "%s", "kty": "EC"}' % attempts.chance(43), 'secret_' + 'key = f("%s")' % attempts.chance(40), 'storage_access_' + 'key: %s==' % attempts.chance(86),
    *('%s_' % label + 'key: %s = "%s"' % (word, attempts.chance(count) + end) for label, count, end in (('secret', 40, ''), ('account', 86, '==')) for word in 'value default string str none type sensitive true'.split()),
    'variable "aws_secret_access_' + 'key" {\n  type      = string\n  sensitive = true\n  default   = "%s"\n}' % attempts.chance(40)]


def test_each_form_of_a_key_has_an_attempt():
    """Take away one alternative after the other.  If all of them are still found, nobody would notice that it is gone."""
    looks, texts = sys.modules['leaks_keys'].LOOKS, ['key = "%s"' % key for key in (*attempts.KEYS.values(), *MORE_KEYS)]
    alone = []
    for whose, (_, *patterns) in looks.items():
        for pattern in patterns:
            if whose in ('a private key', 'a password in an address', 'a signed token'):  # those have tests of their own
                continue
            mine = [text for text in texts if re.search(pattern, text)]
            assert mine, pattern
            for start, end in alternatives(pattern):
                left, right = pattern[:start], pattern[end:]
                less = left[:-1] + right if left.endswith('|') else left + right[1:]
                if all((m := re.search(less, text)) and m[0] == re.search(pattern, text)[0] for text in mine):
                    alone.append((whose, pattern[start:end]))
    assert alone == []


@pytest.mark.parametrize('address, found', [
    ('postgres://app:%s@$DB_HOST/x', True), ('f"postgres://app:%s@{host}/x"', True), ('"postgres://app:%s@%%s/x"', True), ('postgres://app:%s@<host>/x', True), ('postgres://app:%s@$(hostname)/x', True), ('"postgres://" + user + ":%s@db.prod.internal/x"', True),
    ('postgres://app:${PASS-%s}@db.prod.internal/x', True), ('postgres://app:${PASS:=%s}@db.prod.internal/x', True), ('postgres://app:${process.env.PW||"%s"}@db.prod.internal/x', True), ('jdbc:sqlserver://db.prod.internal:1433;user=sa;password=%s;', True),
    ('postgresql://app@db.prod.internal/x?sslpassword=%s', True), ('jdbc:postgresql://db.example.com/x?user=app&password=%s', False), ('postgres://postgres:postgres@${DB_HOST}/x', False), ('jdbc:postgresql://localhost/app?user=robin9&password=robin9', False),
    ('jdbc:postgresql://db.prod.internal/x?password=${PW}', False), ('jdbc:postgresql://db.prod.internal/x?password={password}', False), ('postgres://app:${db-password}@db.prod.internal/x', False), ('user:password@tcp(db.prod.internal:3306)/x', False), ('app:%s@tcp(127.0.0.1:3306)/x', True),
    ('jdbc:postgresql://db.prod.internal/x?user=app&password=%s==', True), ('jdbc:postgresql://app@db.prod.internal:5432/x?password=%s==', True), ('jdbc:postgresql://app@db.prod.internal/x?password=8:%s', True), ('https://example.com/login?password=a=b', False),
    ('app:%s/@x@tcp(db.prod.internal:3306)/x', True), ('app:%s:x@tcp(db.prod.internal:3306)/x', True), ('app:%%%s@tcp(db.prod.internal)/x', True), ('app:{password}@tcp({host})/x', False), ('postgres://app:@%s@db.prod.internal/x', True), ('postgres://app:%s@@db.prod.internal/x', True), ('https://app:@db.prod.internal/x', False)])
def test_a_password_in_more_kinds_of_addresses(address, found):
    text = address % 'Zk4mQ8Lw2x' if '%s' in address else address
    assert leaks.unfit(text, []) == ['the text:1: what looks like a key, a password in an address'] * found


def test_each_service_has_an_attempt():
    known = sys.modules['leaks_keys'].KEYS
    assert {whose for key in attempts.KEYS.values() for _, _, whose in leaks.keys('key = "%s"' % key)} == set(known)


def test_many_small_files_in_one_are_not_read_without_end(private, monkeypatch):
    known = [leaks.List(1, private('heron'))]
    data = attempts.packed({'%d.txt' % n: 'x' for n in range(9)})
    assert leaks.Search(known).look(data) == ([], [])
    for limit, size in (('MOST', 5), ('LARGEST', len(data) + 5)):
        with monkeypatch.context() as m:
            m.setattr(sys.modules['leaks_forms'], limit, size)
            assert leaks.Search(known).look(data)[1][0][1].startswith('it holds too much')
