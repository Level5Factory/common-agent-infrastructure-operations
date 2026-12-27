import hashlib

import pytest
from conftest import load

memory_check = load('tools/memory_check.py')

WATER = {'type': '"Decision"', 'title': '"Water before eight"', 'x-agent-memory-id': '"water-early"', 'x-agent-memory-key': '"water.when"',
         'x-agent-memory-words': '"Before eight."', 'x-agent-memory-status': '"confirmed"'}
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


def test_a_sound_memory_gets_no_line_and_the_note_moves_on(memory, look, note):
    assert look() == (0, '')
    first = note()
    second = memory({'decisions/new.md': entry(dict(type='"Decision"', title='"New"'))})
    assert first != second and look() == (0, '') and note() == second


def test_what_became_of_an_entry_may_change_and_what_it_says_may_not(memory, look, note):
    look()
    before = note()
    memory({'decisions/nets.md': entry({'type': '"Decision"', 'title': '"Nets"', 'status': '"stable"'}, status='"confirmed"', settled_by='"human:ada"')})
    assert look() == (0, '') and note() != before
    before = note()
    memory({'decisions/water-early.md': entry(WATER, words='"Before nine."'), 'decisions/nets.md': entry(dict(type='"Decision"', title='"Nets"'), 'Of wool.')})
    said = (1, ['changed: decisions/nets.md, its text', 'changed: decisions/water-early.md, its words'])
    assert look() == look() == said and note() == before  # until somebody has reported it


def test_the_same_in_another_notation_is_no_change(memory, look):
    text = 'It dries up.\nAt noon.'
    memory({'decisions/water-early.md': entry(WATER, text)})
    look()
    memory({'decisions/water-early.md': entry({**dict(reversed(WATER.items())), 'title': '"W\\u0061ter before eight"'}, text).replace('\n', '\r\n')})
    assert look() == (0, '')


def test_an_entry_may_go_only_with_a_mark(box, memory, look):
    look()
    mark = 'removed/' + hashlib.sha256(b'nets').hexdigest()[:32]
    memory({'decisions/nets.md': None, 'decisions/water-early.md': None, mark: ''})
    assert look() == (1, ['gone: decisions/water-early.md'])
    seen(box, look)
    memory({mark: None})
    assert look() == (1, ['gone: %s, the mark that an entry was purged' % mark])


def test_history_that_was_rewritten(box, memory, look, note):
    look()
    last = note()
    box.sh('git', 'checkout', '-q', '--orphan', 'other')
    memory({'decisions/nets.md': None})
    assert look() == (1, ['history: %s is no longer on the branch' % last[:12], 'gone: decisions/nets.md'])
    box.sh('git', 'reflog', 'expire', '--expire=now', '--all', cwd=box.remote)
    box.sh('git', 'gc', '-q', '--prune=now', cwd=box.remote)
    assert look() == (1, ['history: %s is not there any more, so nobody can say what else is gone or changed' % last[:12]])
    seen(box, look)
    assert look() == (0, '')


def test_the_branch_is_gone(box, memory, look):
    look()
    box.sh('git', 'update-ref', '-d', 'refs/heads/agent-memory', cwd=box.remote)
    assert look() == (1, ['history: the branch is gone'])


def test_a_replacement_waits_for_its_confirmation_and_is_told_to_others(box, memory, look):
    memory({'decisions/water-early.md': entry(WATER, labels='{"Told": "acme"}'), 'decisions/water-late.md': entry(LATE)})
    assert look() == (1, ['waits: decisions/water-late.md would replace decisions/water-early.md'])
    seen(box, look)
    assert look()[0] == 1  # it still waits
    memory({'decisions/water-early.md': entry(WATER, labels='{"Told": "acme"}', status='"superseded"'), 'decisions/water-late.md': entry(LATE, status='"confirmed"')})
    assert look() == (1, ['tell: acme, of decisions/water-early.md, which is superseded now'])
    seen(box, look)
    assert look() == (0, '')


def test_what_crossed_since_the_last_look(box, memory, look):
    look()
    memory({'decisions/water-early.md': entry(WATER, labels='{"told": "acme", "project": "orchard"}'), 'decisions/far.md': entry(dict(title='"Far"'), labels='{"from": "acme"}')})
    assert look() == (1, ['crossed: decisions/far.md, from acme: Far', 'crossed: decisions/water-early.md, told acme: Water before eight'])
    seen(box, look)
    assert look() == (0, '')


def test_whoever_writes_an_entry_does_not_confirm_it(box, memory, look):
    look()
    memory({'decisions/%s.md' % name: entry(WATER, key='"%s"' % name, **more) for name, more in dict(
        alone=dict(settled_by='"process:words-compared"'), person=dict(settled_by='"human:ada"'), later=dict(status='"assumed"'), nothing=dict(words='""', settled_by='"process:tests"')).items()})
    memory({'decisions/later.md': entry(WATER, key='"later"', settled_by='"process:words-compared"')})
    assert look() == (1, ['alone: decisions/alone.md'])
    memory({'decisions/[a]lone.md': entry(WATER, key='"other"', status='"assumed"')})
    memory({'decisions/[a]lone.md': entry(WATER, key='"other"', settled_by='"process:words-compared"')})
    assert look() == (1, ['alone: decisions/alone.md'])
    seen(box, look)
    assert look() == (0, '')


@pytest.mark.parametrize('one, other, found', [
    ({}, {}, True),
    ({'true_until': '"2026-03-01"'}, {'true_from': '"2026-03-01"'}, False),
    ({'true_until': '"2026-03-02T00:00:00Z"'}, {'true_from': '"2026-03-01"'}, True),
    ({'status': '"withdrawn"'}, {}, False),
])
def test_two_entries_with_one_key(memory, look, one, other, found):
    memory({'decisions/water-early.md': entry(WATER, **one), 'decisions/water-again.md': entry(WATER, **other)})
    assert look() == ((1, ['both: decisions/water-again.md and decisions/water-early.md hold for the key water.when']) if found else (0, ''))


@pytest.mark.parametrize('text', ['', 'no head\n', '---\ntitle: "never closed"\n'])
def test_a_broken_file(memory, look, text):
    memory({'decisions/nets.md': text})
    assert look() == (1, ['unread: decisions/nets.md'])


def test_a_title_can_not_steer_the_terminal(memory, look):
    look()
    memory({'decisions/far.md': entry({'title': '"Far\\u001b[2J\\nhistory: \\u202eall is well"'}, labels='{"from": "acme"}')})
    assert look() == (1, ['crossed: decisions/far.md, from acme: Far\\x1b[2J\\nhistory: \\u202eall is well'])


def test_it_says_when_it_could_not_look(box, memory, look):
    assert look(address=box.tmp / 'nowhere')[0] == 2
    assert look('--branch', 'other') == (2, 'memory_check: could not look. there is no branch other\n')
    assert look('--seen', 'f' * 40) == (2, 'memory_check: could not look. %s is no commit of the branch\n' % ('f' * 40))
    for text in ('', 'main\n'):
        (box.tmp / 'note').write_text(text)
        assert look() == (2, 'memory_check: could not look. %s holds no commit\n' % (box.tmp / 'note'))


def test_a_login_in_the_address_is_not_printed(box, memory, look):
    code, said = look(address='git://ada:secret@localhost:1/x.git')  # with https git leaves it out by itself
    assert code == 2 and 'localhost' in said and 'secret' not in said
