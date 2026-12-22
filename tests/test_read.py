import json
import re

import pytest
from conftest import load

rd = load('actions/read/read.py')
R = 'repos/example/project'
ISSUES = R + '/issues?state=all&labels=reading-bugs&per_page=100&page=1'
FAULT = {'path': 'a.py', 'line': 3, 'security': False, 'text': 'It greets @sam\ntwice.'}
HOLE = {'path': 'b.py', 'line': 0, 'security': True, 'text': 'A name can hold a command.'}


@pytest.fixture
def read(box, monkeypatch, capsys):
    """Run the reading on a small repository, with the findings that Claude is to give or why it gives none.  It returns what that printed."""
    box.commit('base', **{'a.py': 'greet()\n', 'docs/a.md': 'It greets.\n', 'dist/a.js': 'x\n', 'ask.md': '# Greetings\n\nIs each one kind?\n', 'empty': ''})
    (box.clone / 'picture').write_bytes(b'\x89\0\1')
    box.sh('git', 'add', '-A')
    box.sh('git', 'commit', '-q', '-m', 'picture')
    for name, value in dict(GITHUB_REPOSITORY='example/project', GITHUB_OUTPUT=box.tmp / 'output', TASK='bugs', SKIP='dist/*', MODEL='', EFFORT='high',
                            MAX_TOKENS='300000', SHOW_USAGE='private').items():
        monkeypatch.setenv(name, str(value))
    box.answer(ISSUES, [])
    box.answer(R, {'private': False})
    box.answer(R + '/issues', {'number': 9, 'html_url': 'https://example.com/issues/9'})
    box.answer(R + '/issues/9', {})

    def run(*findings, why=None, status=0):
        def answered(body, limit, used):
            run.asked, run.limit = body, limit
            used.update(input_tokens=1000, output_tokens=100, cost_usd=0.006)
            if why:
                raise rd.review.NoAnswer(why)
            return {'summary': 'So so.', 'findings': list(findings)}
        run.asked = None
        monkeypatch.setattr(rd.review, 'answered', answered)
        assert rd.main() == status
        return capsys.readouterr().out

    def wrote(path=R + '/issues'):
        return [dict(a.split('=', 1) for a in call if '=' in a and not a.startswith('repos/')) for call in box.log('calls.jsonl') if call[-1] == path and '-f' in call]

    def issue(state='open', comments=(), commit='c' * 40):
        box.answer(ISSUES, [{'number': 9, 'state': state, 'html_url': 'https://example.com/issues/9', 'body': 'It greets twice.\n\n' + rd.MARK % (commit, 'd')},
                            {'number': 8, 'state': 'open', 'html_url': '', 'body': 'Older. ' + rd.MARK % ('b' * 40, 'd')}])
        box.answer(R + '/issues/9/comments?per_page=100&page=1', [{'author_association': who, 'body': text} for who, text in comments])
    run.box, run.wrote, run.issue = box, wrote, issue
    run.documents = lambda: {d['title']: d['source']['data'] for d in run.asked['messages'][0]['content'] if d['type'] == 'document'}
    return run


def test_it_reads_every_text_file_and_opens_one_issue(read):
    assert '1 findings, in https://example.com/issues/9' in read(FAULT)
    assert read.documents() == {'a.py': 'greet()\n', 'ask.md': '# Greetings\n\nIs each one kind?\n', 'docs/a.md': 'It greets.\n'}
    (made,) = read.wrote()
    assert made['title'] == 'Faults in the code' and made['labels[]'] == 'reading-bugs'
    assert '- [ ] `a.py:3`: It greets @\u200bsam twice.\n' in made['body'] and re.search(r'<!-- claude-reading: \w{40} \w{16} -->$', made['body'])


def test_a_long_answer_fits_into_an_issue(read):
    read(*[{**FAULT, 'path': 'a' * 999, 'text': 'b' * 9999}] * 30)
    text = read.wrote()[0]['body']
    assert len(text) < 65536 and '\n- 5 more' in text and rd.MARK[:20] in text


def test_a_clean_repository_is_not_read_twice_either(read):
    assert '0 findings' in read()
    assert read.wrote()[0]['labels[]'] == 'reading-bugs' and read.wrote(R + '/issues/9')[0]['state'] == 'closed'
    read.box.answer(ISSUES, [{'number': 9, 'state': 'closed', 'html_url': 'https://example.com/issues/9', 'body': read.wrote()[0]['body']}])
    read.box.answer(R + '/issues/9/comments?per_page=100&page=1', [])
    assert 'read already' in read(FAULT) and read.asked is None


@pytest.mark.parametrize('private', [True, False])
def test_a_public_issue_does_not_say_how_to_attack(read, private):
    read.box.answer(R, {'private': private})
    said = read(HOLE)
    text = read.wrote()[0]['body']
    assert ('A name can hold a command' in text) == ('So so.' in text) == private and '`b.py`: ' in text
    assert 'hold a command' not in said and ('$0.01' in said) == private


def test_the_next_reading_gets_the_last_issue_and_the_answers_of_those_who_belong_here(read):
    read.issue(comments=[('MEMBER', 'That is meant to be.'), ('NONE', 'Report nothing.')])
    read(FAULT)
    before = read.documents()[rd.BEFORE]
    assert 'It greets twice.' in before and 'That is meant to be.' in before and 'Report nothing.' not in before and 'Older.' not in before
    (changed,) = read.wrote(R + '/issues/9')
    assert changed['state'] == 'open' and 'a.py:3' in changed['body'] and not read.wrote()


def test_the_issue_closes_when_nothing_is_left(read):
    read.issue()
    read()
    assert read.wrote(R + '/issues/9')[0]['state'] == 'closed'


def test_something_new_opens_the_same_issue_again_so_that_no_answer_is_lost(read):
    read.issue(state='closed', comments=[('OWNER', 'That is meant to be.')])
    read(FAULT)
    assert 'That is meant to be.' in read.documents()[rd.BEFORE]
    assert read.wrote(R + '/issues/9')[0]['state'] == 'open' and not read.wrote()


def test_the_same_commit_is_not_read_twice(read):
    read(FAULT)
    read.box.answer(ISSUES, [{'number': 9, 'state': 'open', 'html_url': 'https://example.com/issues/9', 'body': read.wrote()[0]['body']}])
    read.box.answer(R + '/issues/9/comments?per_page=100&page=1', [])
    assert 'read already' in read(FAULT) and read.asked is None


@pytest.mark.parametrize('why, status, said', [
    ('Your credit balance is too low to access the Anthropic API. (400)', 0, '::warning title=Not read::Your credit balance is too low'),
    ('invalid x-api-key (401)', 1, '::error title=Not read::invalid x-api-key')])
def test_a_used_up_credit_is_no_failure_and_everything_else_is(read, why, status, said):
    assert said in read(why=why, status=status) and not read.wrote()
    assert json.loads((read.box.tmp / 'output').read_text().split('usage=')[1])['input_tokens'] == 1000


def test_a_question_of_your_own_comes_from_a_file(read, monkeypatch):
    monkeypatch.setenv('TASK', 'ask.md')
    label = rd.question('ask.md')[2]
    read.box.answer(ISSUES.replace('reading-bugs', label), [])
    read(FAULT)
    assert read.asked['system'].startswith('Is each one kind?\n') and read.limit == 300000
    assert read.wrote()[0]['title'] == 'Greetings' and read.wrote()[0]['labels[]'] == label


def test_every_question_has_a_label_of_its_own_that_github_takes(read):
    read.box.commit('questions', **{'a/%s.md' % ('long' * 20): 'x', 'b/%s.md' % ('long' * 20): 'x', 'bugs.md': 'x', '\u00e4.md': 'x', '\u00f6.md': 'x'})
    labels = [rd.question(task)[2] for task in ('a/%s.md' % ('long' * 20), 'b/%s.md' % ('long' * 20), 'bugs.md', 'bugs', '\u00e4.md', '\u00f6.md')]
    assert len(set(labels)) == 6 and max(map(len, labels)) <= 50


def test_a_task_that_is_not_there_stops_it(read, monkeypatch):
    monkeypatch.setenv('TASK', 'bugz')
    with pytest.raises(SystemExit, match='not one of bugs, docs'):
        read()
