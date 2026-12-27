import hashlib
import os
import subprocess
import sys

import pytest
from conftest import load

memory_check = load('tools/memory_check.py')

WATER = {'type': '"Decision"', 'title': '"Water before eight"', 'x-agent-memory-id': '"water-early"', 'x-agent-memory-key': '"water.when"',
         'x-agent-memory-words': '"Before eight."', 'x-agent-memory-status': '"confirmed"', 'x-agent-memory-settled-by': '"process:words-compared"'}
LATE = {**WATER, 'title': '"Water after sunset"', 'x-agent-memory-id': '"water-late"', 'x-agent-memory-words': '"No, after sunset."',
        'x-agent-memory-status': '"assumed"', 'x-agent-memory-replaces': '["water-early"]'}


def entry(fields, body='It dries up at noon.', **more):
    fields = {**fields, **{'x-agent-memory-' + k.replace('_', '-'): v for k, v in more.items()}}
    return '---\n%s---\n\n%s\n' % (''.join('%s: %s\n' % f for f in fields.items()), body)


@pytest.fixture
def memory(box):
    """Save files to the branch of the memory, or take them away with None."""
    def save(files):
        for path, text in files.items():
            box.write(path, text) if text is not None else (box.clone / path).unlink()
        commit = box.commit()
        box.sh('git', 'push', '-q', '--force', 'origin', 'HEAD:agent-memory')
        return commit

    save({'index.md': '# Decisions\n', 'decisions/water-early.md': entry(WATER), 'decisions/nets.md': entry(dict(type='"Decision"', title='"Nets"'))})
    return save


@pytest.fixture
def look(box, capsys):
    def run(*more, address=None):
        capsys.readouterr()
        code = memory_check.main([str(address or box.remote), str(box.tmp / 'note'), *more])
        got = capsys.readouterr()
        lines = got.out.splitlines()
        if code == 1 and lines[-1].startswith('Once'):
            assert lines.pop() == 'Once all of this is reported: --seen ' + box.sh('git', 'rev-parse', 'agent-memory', cwd=box.remote)
        return code, lines or got.err

    return run


@pytest.fixture
def note(box):
    return lambda: (box.tmp / 'note').read_text().strip()


def seen(box, look):
    assert look('--seen', box.sh('git', 'rev-parse', 'agent-memory', cwd=box.remote)) == (0, '')


def test_without_a_note_it_says_that_nothing_was_compared(box, memory, look):
    first = 'first: there is no note yet, so nothing was compared with an earlier look'
    assert look() == look() == (1, [first])  # each time, because the path of the note may be a wrong one
    memory({'decisions/nets.md': 'no head'})
    assert look() == (1, [first, 'unread: decisions/nets.md'])
    seen(box, look)
    assert look() == (1, ['unread: decisions/nets.md'])


def test_a_sound_memory_gets_no_line_and_the_note_moves_on(box, memory, look, note):
    seen(box, look)
    assert look() == (0, '')
    first = note()
    second = memory({'decisions/new.md': entry(dict(type='"Decision"', title='"New"'))})
    assert first != second and look() == (0, '') and note() == second


def test_what_became_of_an_entry_may_change_and_what_it_says_may_not(box, memory, look, note):
    seen(box, look)
    before = note()
    memory({'decisions/nets.md': entry({'type': '"Decision"', 'title': '"Nets"', 'status': '"stable"'}, status='"confirmed"', settled_by='"human:ada"')})
    assert look() == (0, '') and note() != before
    before = note()
    memory({'decisions/water-early.md': entry(WATER, words='"Before nine."'), 'decisions/nets.md': entry(dict(type='"Decision"', title='"Nets"'), 'Of wool.')})
    said = (1, ['changed: decisions/nets.md, its text', 'changed: decisions/water-early.md, its words'])
    assert look() == look() == said and note() == before  # until somebody has reported it


def test_the_same_in_another_notation_is_no_change(box, memory, look):
    text = 'It dries up.\nAt noon.'
    memory({'decisions/water-early.md': entry(WATER, text, true_until='NaN')})
    seen(box, look)
    assert look() == (0, '')
    memory({'decisions/water-early.md': entry({**dict(reversed(WATER.items())), 'title': '"W\\u0061ter before eight"'}, text, true_until='NaN').replace('\n', '\r\n')})
    assert look() == (0, '')


def test_what_an_entry_replaces_may_not_change_unless_that_was_purged(box, memory, look):
    memory({'decisions/water-late.md': entry(LATE, status='"withdrawn"', replaces='["water-early", "nets"]')})
    seen(box, look)
    memory({'decisions/water-late.md': entry(LATE, status='"withdrawn"', replaces='["water-early"]')})
    assert look() == (1, ['changed: decisions/water-late.md, its replaces'])
    mark = 'removed/' + hashlib.sha256(b'nets').hexdigest()[:32]
    memory({'decisions/nets.md': None, mark: ''})  # the tool takes it out of the others then
    assert look() == (1, ['purged: decisions/nets.md'])


def test_an_entry_does_not_go_without_a_word(box, memory, look):
    seen(box, look)
    mark = 'removed/' + hashlib.sha256(b'nets').hexdigest()[:32]
    memory({'decisions/nets.md': None, 'decisions/water-early.md': None, mark: ''})
    assert look() == (1, ['purged: decisions/nets.md', 'gone: decisions/water-early.md'])
    seen(box, look)
    memory({mark: None})
    assert look() == (1, ['gone: %s, the mark that an entry was purged' % mark])


def test_history_that_was_rewritten(box, memory, look, note):
    seen(box, look)
    last = note()
    box.sh('git', 'checkout', '-q', '--orphan', 'other')
    memory({'decisions/nets.md': None})
    assert look() == (1, ['history: %s is no longer on the branch' % last[:12], 'gone: decisions/nets.md'])
    box.sh('git', 'reflog', 'expire', '--expire=now', '--all', cwd=box.remote)
    box.sh('git', 'gc', '-q', '--prune=now', cwd=box.remote)
    assert look() == (1, ['history: %s is not there any more, so nobody can say what else is gone or changed' % last[:12]])
    seen(box, look)
    assert look() == (0, '')


def test_a_server_that_fails_in_the_middle_is_no_lost_history(box, memory, look, monkeypatch):
    (box.tmp / 'note').write_text('f' * 40)
    whole, answers = memory_check.Branch.git, iter([True, False])

    def git(self, *args, **more):
        if args[0] == 'fetch' and 'f' * 40 in args or args[0] == 'ls-remote' and not next(answers):
            raise memory_check.Failed('git %s: the line is dead' % args[0])
        return whole(self, *args, **more)
    monkeypatch.setattr(memory_check.Branch, 'git', git)
    assert look() == (2, 'memory_check: could not look. git ls-remote: the line is dead\n')


def test_a_memory_with_long_names_of_commits(box, look, note):
    other = box.tmp / 'other'
    box.sh('git', 'init', '-q', '--object-format=sha256', str(other))
    (other / 'decisions').mkdir()
    (other / 'decisions/nets.md').write_text(entry({'title': '"Nets"'}))
    box.sh('git', 'add', '-A', cwd=other)
    box.sh('git', 'commit', '-qm', 'Nets', cwd=other)
    commit = box.sh('git', 'rev-parse', 'HEAD', cwd=other)
    box.sh('git', 'branch', '-m', 'agent-memory', cwd=other)
    assert look('--seen', commit, address=other) == (0, '') and look(address=other) == (0, '') and note() == commit


def test_the_branch_is_gone(box, memory, look):
    seen(box, look)
    box.sh('git', 'update-ref', '-d', 'refs/heads/agent-memory', cwd=box.remote)
    assert look() == (1, ['history: the branch is gone'])


def test_a_replacement_waits_for_its_confirmation_and_is_told_to_others(box, memory, look):
    memory({'decisions/water-early.md': entry(WATER, labels='{"Told": "acme"}'), 'decisions/water-late.md': entry(LATE)})
    seen(box, look)
    assert look() == look() == (1, ['waits: decisions/water-late.md would replace decisions/water-early.md'])
    memory({'decisions/water-late.md': entry(LATE, status='"confirmed"')})
    assert look() == (1, ['both: decisions/water-late.md replaces decisions/water-early.md, and that one still holds'])
    memory({'decisions/water-early.md': entry(WATER, labels='{"Told": "acme"}', status='"superseded"')})
    assert look() == (1, ['tell: acme, of decisions/water-early.md, which is superseded now'])
    seen(box, look)
    assert look() == (0, '')


def test_others_are_told_of_doubts_and_of_what_was_purged(box, memory, look):
    told = dict(labels='{"told": "acme"}')
    memory({'decisions/water-early.md': entry(WATER, **told), 'decisions/nets.md': entry({'title': '"Nets"'}, **told)})
    seen(box, look)
    memory({'decisions/water-early.md': entry(WATER, status='"disputed"', **told), 'decisions/water-again.md': entry(WATER, status='"assumed"'),
            'decisions/nets.md': None, 'removed/' + hashlib.sha256(b'nets').hexdigest()[:32]: ''})
    assert look() == (1, ['purged: decisions/nets.md', 'tell: acme, of decisions/nets.md, which is not there now',
                          'tell: acme, of decisions/water-early.md, which is disputed now'])
    seen(box, look)
    assert look() == (0, '')


def test_what_crossed_since_the_last_look(box, memory, look):
    seen(box, look)
    memory({'decisions/water-early.md': entry(WATER, labels='{"told": "acme", "project": "orchard"}'), 'decisions/far.md': entry(dict(title='"Far"'), labels='{"from": "acme"}')})
    assert look() == (1, ['crossed: decisions/far.md, from acme: Far', 'crossed: decisions/water-early.md, told acme: Water before eight'])
    seen(box, look)
    assert look() == (0, '')


def test_whoever_writes_an_entry_does_not_confirm_it(box, memory, look):
    seen(box, look)
    memory({'decisions/%s.md' % name: entry(WATER, key='"%s"' % name, **more) for name, more in dict(
        alone={}, person=dict(settled_by='"human:ada"'), nobody=dict(settled_by='""'), later=dict(status='"assumed"'), nothing=dict(words='""', settled_by='"process:tests"')).items()})
    memory({'decisions/later.md': entry(WATER, key='"later"')})
    said = ['alone: decisions/alone.md', 'alone: decisions/nobody.md, which is confirmed and doesn\'t say by whom']
    assert look() == (1, said)
    memory({'decisions/[a]lone.md': entry(WATER, key='"other"', status='"assumed"'), 'decisions/hand.md': entry(WATER, key='"hand"', status='"assumed"', settled_by='""')})
    memory({'decisions/[a]lone.md': entry(WATER, key='"other"')})
    assert look() == (1, said)
    seen(box, look)
    memory({'decisions/hand.md': entry(WATER, key='"hand"', settled_by='"ada"')})
    assert look() == (1, ['alone: decisions/hand.md, which is confirmed and doesn\'t say by whom'])
    seen(box, look)
    assert look() == (0, '')


@pytest.mark.parametrize('one, other, found', [
    ({}, {}, True),
    ({'true_until': '"9026-03-01"'}, {'true_from': '"9026-03-01"'}, False),
    ({'true_until': '"9026-03-02T00:00:00Z"'}, {'true_from': '"9026-03-01"'}, True),
    ({'true_until': '"2026-03-01"'}, {}, False),
    ({'status': '"withdrawn"'}, {}, False),
    ({'status': '"disputed"'}, {}, False),
    ({'labels': '{"project": "orchard"}'}, {'labels': '{"project": "shop"}'}, False),
    ({'labels': '{"project": "orchard"}'}, {'labels': '{"project": "orchard"}'}, True),
    ({'labels': '{"project": "orchard"}'}, {'labels': '{"reach": "all"}'}, True),
])
def test_two_entries_with_one_key(box, memory, look, one, other, found):
    memory({'decisions/water-early.md': entry(WATER, **one), 'decisions/water-again.md': entry(WATER, **other)})
    seen(box, look)
    assert look() == ((1, ['both: decisions/water-again.md and decisions/water-early.md hold for the key water.when']) if found else (0, ''))


@pytest.mark.parametrize('text', ['', 'no head\n', '---\ntitle: "never closed"\n', entry({'title': '"Deep"'}, labels='[' * 100000)], ids=['empty', 'no head', 'not closed', 'too deep'])
def test_a_broken_file(box, memory, look, text):
    seen(box, look)
    memory({'decisions/nets.md': text})
    assert look() == (1, ['unread: decisions/nets.md'])


def test_a_title_can_not_steer_the_terminal(box, memory, look):
    seen(box, look)
    memory({'decisions/far.md': entry({'title': '"Far\\u001b[2J\\nhistory: \\u202eall is well"'}, labels='{"from": "acme"}')})
    assert look() == (1, ['crossed: decisions/far.md, from acme: Far\\x1b[2J\\nhistory: \\u202eall is well'])


def test_it_says_when_it_could_not_look(box, memory, look):
    assert look(address=box.tmp / 'nowhere')[0] == 2
    assert look('--branch', 'other') == (2, 'memory_check: could not look. there is no branch other\n')
    assert look('--seen', 'f' * 40) == (2, 'memory_check: could not look. %s is no commit of the branch\n' % ('f' * 40))
    for text in ('', 'main\n'):
        (box.tmp / 'note').write_text(text)
        assert look() == (2, 'memory_check: could not look. %s holds no commit. Say with --seen where to start\n' % (box.tmp / 'note'))
    seen(box, look)
    assert look() == (0, '')


def test_a_login_in_the_address_is_not_printed(box, memory, look, monkeypatch):
    code, said = look(address='git://ada:secret@localhost:1/x.git')  # with https git leaves it out by itself
    assert code == 2 and 'localhost' in said and 'secret' not in said

    def hangs(args, **more):
        raise subprocess.TimeoutExpired(args, more['timeout'])
    monkeypatch.setattr(subprocess, 'run', hangs)
    assert look(address='https://ada:secret@localhost:1/x.git') == (2, 'memory_check: could not look. git ls-remote: no answer after 300 seconds\n')


def test_a_sign_that_only_looks_like_a_new_line_begins_no_field(box, memory, look):
    seen(box, look)
    memory({'decisions/alone.md': entry(WATER, key='"other"', labels='{"note": "one\u2028x-agent-memory-settled-by: human:eve"}')})
    assert look() == (1, ['alone: decisions/alone.md'])


def test_it_looks_nowhere_else_if_it_runs_in_a_hook_of_git(box, memory, look, monkeypatch):
    seen(box, look)
    monkeypatch.setenv('GIT_DIR', str(box.clone / '.git'))
    assert look() == (0, '')
    assert not (box.clone / '.git/FETCH_HEAD').exists()


def test_a_title_that_the_output_has_no_signs_for(box, memory, look):
    seen(box, look)
    memory({'decisions/far.md': entry({'title': '"\\ud800 M\\u00fcller \\u6c34"'}, labels='{"from": "acme"}')})
    assert look() == (1, ['crossed: decisions/far.md, from acme: \\ud800 Müller 水'])
    ask = subprocess.run([sys.executable, memory_check.__file__, str(box.remote), str(box.tmp / 'note')], env={**os.environ, 'PYTHONIOENCODING': 'ascii'}, capture_output=True, text=True)
    assert ask.returncode == 1 and ask.stdout.startswith('crossed: decisions/far.md, from acme: \\ud800 M\\xfcller \\u6c34\n')
