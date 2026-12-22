import io
import os
import shutil
import stat
import subprocess
import sys

import pytest
from conftest import ROOT, load

leaks = load('tools/leaks.py')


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
    assert code == 1 and 'notes.md:3: list 1, line 2' in out and 'the name of a file: list 1, line 2' in out
    assert '(a file with such a name):1: list 1, line 2' in out and 'heron' not in ' '.join(out) + err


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
    assert code == 1 and sorted(out) == sorted('%s in commit %s: list 1, line 2' % (place, commit[:12]) for place, commit in [
        ('a b/\u00e9 "c".txt:1', first), ('data.bin:1', first), ('a.txt:1', second), ('a.txt:2', merge)])


@pytest.mark.parametrize('name', ['Gr\u00f6\u00dfe'.encode(), 'Gro\u0308\u00dfe'.encode(), 'Gr\u00f6\u00dfe'.encode('latin-1')])
def test_a_name_is_found_however_it_is_written(box, private, said, name):
    private('Gr\u00f6\u00dfe')
    path = os.path.join(os.fsencode(box.clone), name)
    with open(path, 'wb') as f:
        f.write(name)
    said_first = ['the name of a file: list 1, line 2', '(a file with such a name):1: list 1, line 2']
    assert said('.')[:2] == (1, said_first) == said(os.path.relpath(os.fsdecode(path)))[:2]
    os.remove(path)
    commit = box.commit('fine')
    row = b'refs/heads/x %s refs/heads/%s %s' % (commit.encode(), name, b'0' * 40)
    assert said('--push', 'origin', str(box.remote), given=row)[1] == ['the name of a branch or tag: list 1, line 2']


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
    named = 'the name of a file: list 1, line 2'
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
    assert said(str(box.clone / 'hx-1.md'))[1] == ['the name of a file: list 1, line 2', '(a file with such a name):2: list 1, line 2']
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
        (2, 'list 1, line 2'), (3, 'list 1, line 2'), (4, 'list 1, line 2'), (2, 'list 1, line 3')]


@pytest.mark.parametrize('text, found', [
    ('see Blue\u200b Heron', 'list 1, line 2'), ('nothing at all, about desk-something-very-long-indeed', ''), ('-----BEGIN RSA PRIVATE KEY-----', 'keys and tokens, line 2'),
    ('github_pat_' + 'a1' * 30, 'keys and tokens, line 3'), ('sk-ant-api03-' + 'a1' * 20, 'keys and tokens, line 4'), ('AKIA' + 'A1' * 8, 'keys and tokens, line 5'),
    ('AIza' + 'a1' * 18, 'keys and tokens, line 6'), ('xoxb-' + '1' * 12, 'keys and tokens, line 7'), ('eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.x', 'keys and tokens, line 8'),
    ('https://ann:correcthorse@db.example/x', 'keys and tokens, line 9'), ('https://ann@db.example/x and ann:b@c', '')])
def test_a_text_that_is_about_to_be_published(private, text, found):
    assert leaks.unfit('It says\n' + text, [leaks.List(1, private('Blue Heron'))]) == (['the text:2: ' + found] if found else [])


def test_the_example_in_the_guide_is_a_list(private):
    with open(ROOT + '/docs/leaks.md', encoding='utf-8') as f:
        example = f.read().partition('```text\n')[2].partition('```')[0]
    ls = leaks.List(1, private(*(line.strip() for line in example.splitlines())))
    assert (len(ls.terms), ls.zones, len(ls.authors), ls.homes) == (3, ['+0000'], 1, [['acme', 'shared-internal']])
    assert ls.authors[0].fullmatch('Ann <1+ann@users.noreply.github.com>') and not ls.authors[0].fullmatch('Ann <ann@home.example>')


def test_a_merge_counts_where_a_file_is_no_text(box, private, said):
    private('heron')
    merge = merged(box, **{'a.bin': 'x\0\nblue\n', 'new-heron': ''})[:12]
    assert said('--history')[1] == ['the name of a file in commit %s: list 1, line 2' % merge]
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
        steps = f.read().split('```sh\n')[1].partition('```')[0].replace('/path/to/leaks.py', ROOT + '/tools/leaks.py')

    def collect():
        r = subprocess.run(['sh', '-c', steps], cwd=box.clone, capture_output=True, text=True)
        return [] if r.returncode else [box.clone / name for name in r.stdout.split()]

    private('heron')
    box.sh('git', 'config', 'color.ui', 'always')
    box.commit('start')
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
    assert all(part in text for part in ('topic\n', 'came\n', '+and went\n', 'committer Bo <bo@home.example>', 'gone\n', 'why\n')) and 'start' not in text
    first.with_suffix('.read').write_text('nothing found')
    assert {f.suffix for f in collect()} == {'.txt', '.read'}
    box.write('../description', 'why not\n')
    assert [f.suffix for f in collect()] == ['.txt']
    box.write('../description', 'a heron\n')
    assert collect() == []
    (box.clone / 'description.md').unlink()
    assert collect() == []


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


def test_a_tag_on_something_else_than_a_commit_does_not_pass(box, private):
    private('heron')
    push = hook(box)
    box.commit('start', **{'notes.md': 'a heron'})
    box.sh('git', 'tag', 'plain', 'HEAD:notes.md')
    box.sh('git', 'tag', '-a', '-m', 'x', 'deep', 'HEAD^{tree}')
    assert [push(t).returncode != 0 for t in ('plain', 'deep')] == [True, True]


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
    assert (code, len(out)) == (1, 1) and out[0].startswith('(a file with such a name):1 in commit ') and 'heron' not in err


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
    monkeypatch.setattr(leaks, 'git', lambda *a, ask=leaks.git, **k: b'' if a[0] == 'ls-remote' else ask(*a, **k))
    for url, code in [('https://github.com/acme/tools-internal.git', 0), ('git@github.com:Acme/tools-internal', 0),
                      ('ssh://git@git.example/acme/app', 0), ('git@git.example:acme/app.git', 0), ('https://github.com/acme/app', 1),
                      ('https://github.com/acme/tools', 1), ('https://github.com/other/tools-internal', 1), ('', 1),
                      ('https://git.example/group/acme/tools-internal', 1), ('https://other.example/git.example/acme/app', 1)]:
        assert said('--push', 'origin', url, given=refs)[0] == code
    blob = 'refs/tags/x %s refs/tags/x %s' % (box.sh('git', 'hash-object', '-w', '--stdin'), '0' * 40)
    assert said('--push', 'origin', 'git@github.com:acme/tools-internal', given=blob)[0] == 0  # nothing is asked there, so nothing is refused
    private('heron', name='second.txt')  # another list still holds there
    assert said('--push', 'origin', 'git@github.com:acme/tools-internal', given=refs)[1] == [
        'commit %s, its message or who made it: list 2, line 2' % refs.split()[1][:12]]


@pytest.mark.parametrize('lines, why', [((), 'asks for nothing'), (('re:(',), 'not a regular expression'), (('zone:',), 'is empty'),
                                        (('heron', 'private: tools'), 'needs an owner and a name'), (('heron # a bird',), 'has a comment'), (('re:hx # a ticket',), 'has a comment')])
def test_a_list_that_is_wrong_lets_nothing_pass(private, said, lines, why):
    private(*lines)
    code, out, err = said('-', given='fine')
    assert (code, out) == (2, []) and why in err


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


def test_the_script_in_the_guide_hands_a_push_to_a_verifier(box, private):
    with open(ROOT + '/docs/going-public.md', encoding='utf-8') as f:
        script = next(part.partition('```')[0] for part in f.read().split('```sh\n') if part.startswith('#!/bin/sh'))
    checker, verify, said = box.tmp / 'checker', box.tmp / 'bin' / 'verify', box.tmp / 'said'
    checker.write_text(script)
    verify.write_text('#!/bin/sh\n{ echo "$AGENT_VERIFIER_DISCLOSURE"; echo "$@"; cat; } > "%s"\n! grep -q refs/heads/no "%s"\n' % (said, said))
    for file in (checker, verify):
        file.chmod(0o755)
    for path in ('/one', '/two'):
        box.sh('git', 'config', '--add', 'leaks.list', path)
    push = hook(box, '#!/bin/sh\nexec "%s" --push "$@"\n' % checker)
    commit = box.commit('start')
    assert push('main').returncode == 0
    assert said.read_text().splitlines() == [
        '/one:/two', '--config /path/to/that/folder run going-out --quiet --push origin %s' % box.remote, 'refs/heads/main %s refs/heads/main %s' % (commit, '0' * 40)]
    said.unlink()
    assert push('main').returncode == 0 and not said.exists()  # it is there already
    assert push('main:refs/heads/no').returncode != 0


def test_what_is_not_there_does_not_pass(box, private, said):
    private('heron')
    assert said('--push', 'origin', str(box.remote), given='refs/heads/a %s refs/heads/a %s' % ('1' * 40, '0' * 40))[0] == 2
    assert said('--push', 'origin', str(box.remote), given='something else')[0] == 2
    assert said('no such file')[0] == 2 and said('--history')[0] == 0


def test_the_colours_of_a_terminal_hide_nothing(box, private, said):
    private('Red Apple')
    box.commit('start', **{'a.txt': 'one\n'})
    box.write('a.txt', 'one\nRed Apple\n')
    shown = box.sh('git', '-c', 'color.ui=always', 'diff')
    assert '\x1b[32mRed Apple' in shown
    assert said('-', given=shown)[0] == said('-', given='Red \x1b[1;31m\x1b[KApple\x1b[m')[0] == 1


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
