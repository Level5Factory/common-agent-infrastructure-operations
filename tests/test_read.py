import json
import re
import time

import pytest
from conftest import load

rd = load('actions/read/read.py')
VENDOR = rd.asking.vendor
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
                            MAX_TOKENS='300000', SHOW_USAGE='private', VENDOR='claude', PRIVATE_TERMS='none').items():
        monkeypatch.setenv(name, str(value))
    box.answer(ISSUES, [])
    box.answer(R, {'private': False})
    box.answer(R + '/issues', {'number': 9, 'html_url': 'https://example.com/issues/9'})
    box.answer(R + '/issues/9', {})

    def run(*findings, why=None, status=0):
        def answered(who, asked, limit, used, begun):
            run.asked, run.limit = asked, limit
            run.all.append(asked)
            run.order.append('asked')
            time.sleep(0.2)  # long enough for another one that does not wait
            run.order.append('begun')
            begun()
            used.update(input_tokens=1000, output_tokens=100, cost_usd=0.006)
            if why:
                raise rd.asking.NoAnswer(why, spent='credit' in why, public=None if 'heron' in why else rd.asking.hushed('the Claude API'))
            return {'summary': 'So so.', 'findings': list(findings)}
        run.asked, run.all, run.order = None, [], []
        monkeypatch.setattr(rd.asking, 'answered', answered)
        assert rd.main() == status
        return capsys.readouterr().out

    def wrote(path=R + '/issues'):
        return [dict(a.split('=', 1) for a in call if '=' in a and not a.startswith('repos/')) for call in box.log('calls.jsonl') if call[-1] == path and '-f' in call]

    def issue(state='open', comments=(), commit='c' * 40):
        box.answer(ISSUES, [{'number': 9, 'state': state, 'html_url': 'https://example.com/issues/9', 'body': 'It greets twice.\n\n' + rd.MARK % (commit, 'd')},
                            {'number': 8, 'state': 'open', 'html_url': '', 'body': 'Older. ' + rd.MARK % ('b' * 40, 'd')}])
        box.answer(R + '/issues/9/comments?per_page=100&page=1', [{'author_association': who, 'body': text} for who, text in comments])
    run.box, run.wrote, run.issue = box, wrote, issue
    run.asked, run.documents = None, lambda: dict(run.asked['files'])
    return run


def test_it_reads_every_text_file_and_opens_one_issue(read):
    assert '1 findings, in https://example.com/issues/9' in read(FAULT)
    assert read.documents() == {'a.py': 'greet()\n', 'ask.md': '# Greetings\n\nIs each one kind?\n', 'docs/a.md': 'It greets.\n'}
    (made,) = read.wrote()
    assert made['title'] == 'Faults in the code' and made['labels[]'] == 'reading-bugs'
    assert made['body'].endswith(' unfinished -->')  # so that it is read again if the next step fails
    (done,) = read.wrote(R + '/issues/9')
    assert '- [ ] `a.py:3`: It greets @\u200bsam twice.\n' in done['body'] and re.search(r'<!-- reading: \w{40} \w{16} -->$', done['body'])


def test_a_long_answer_fits_into_an_issue(read):
    read(*[{**FAULT, 'path': 'a' * 999, 'text': 'b' * 9999}] * 30)
    text = read.wrote()[0]['body']
    assert len(text) < 65536 and '\n- 5 more' in text and rd.MARK[:13] in text


def test_what_is_not_fit_for_the_public_is_not_shown(read, monkeypatch):
    monkeypatch.setenv('PRIVATE_TERMS', '# private\nBlue Heron\n')
    said = read({**FAULT, 'text': 'It greets the blue heron.'}, FAULT)
    (done,) = read.wrote(R + '/issues/9')
    assert done['state'] == 'open' and done['body'].startswith('It found 2 things in ') and 'heron' not in said + str(read.wrote()) + done['body']
    read.box.answer(R, {'private': True})
    read({**FAULT, 'text': 'It greets the blue heron.'})
    assert 'blue heron' in read.wrote(R + '/issues/9')[-1]['body']


def test_without_a_list_it_says_only_how_much_it_found_and_why_it_found_nothing(read, monkeypatch):
    monkeypatch.setenv('PRIVATE_TERMS', '')
    assert 'greets' not in read(FAULT) + read.wrote(R + '/issues/9')[0]['body'] and read.wrote(R + '/issues/9')[0]['body'].startswith('It found 1 things in ')
    assert 'Not read::Faults in the code: %s' % rd.asking.hushed('the Claude API') in read(why='No (500)', status=1)


def test_a_clean_repository_is_not_read_twice_either(read):
    assert '0 findings' in read()
    assert read.wrote()[0]['labels[]'] == 'reading-bugs' and read.wrote(R + '/issues/9')[0]['state'] == 'closed'
    read.box.answer(ISSUES, [{'number': 9, 'state': 'closed', 'html_url': 'https://example.com/issues/9', 'body': read.wrote(R + '/issues/9')[0]['body']}])
    read.box.answer(R + '/issues/9/comments?per_page=100&page=1', [])
    assert 'read already' in read(FAULT) and read.asked is None


def test_another_vendor_reads_the_same_commit_again(read, monkeypatch):
    read(FAULT)
    read.box.answer(ISSUES, [{'number': 9, 'state': 'open', 'html_url': 'https://example.com/issues/9', 'body': read.wrote(R + '/issues/9')[0]['body']}])
    read.box.answer(R + '/issues/9/comments?per_page=100&page=1', [])
    claude = rd.asking.vendor('claude', True)
    monkeypatch.setattr(rd.asking, 'vendor', lambda name, private: claude)
    monkeypatch.setenv('VENDOR', 'acme')
    assert 'read already' not in read(FAULT) and read.asked


@pytest.mark.parametrize('name, said', [('nobody', 'The setting `vendor` names `nobody`'), ('', 'Name whose key')])
def test_an_unknown_vendor_stops_it_before_anything_is_asked(read, monkeypatch, name, said):
    monkeypatch.setenv('VENDOR', name)
    with pytest.raises(SystemExit, match='Not read::%s.*There is a part for: claude' % said):
        rd.main()
    assert read.asked is None and not read.wrote()


@pytest.mark.parametrize('private', [True, False])
def test_a_public_issue_does_not_say_how_to_attack(read, private):
    read.box.answer(R, {'private': private})
    said = read(HOLE)
    text = read.wrote(R + '/issues/9')[0]['body']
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


@pytest.mark.parametrize('mark', ['reading', 'claude-reading'])  # the second one is what older versions wrote
def test_the_same_commit_is_not_read_twice(read, mark):
    read(FAULT)
    body = read.wrote(R + '/issues/9')[0]['body'].replace('<!-- reading: ', '<!-- %s: ' % mark)
    read.box.answer(ISSUES, [{'number': 9, 'state': 'open', 'html_url': 'https://example.com/issues/9', 'body': body}])
    read.box.answer(R + '/issues/9/comments?per_page=100&page=1', [])
    assert 'read already' in read(FAULT) and read.asked is None


@pytest.mark.parametrize('why, status, said', [
    ('Your credit balance is too low to access the Anthropic API. (400)', 0, '::warning title=Not read::Faults in the code: Your credit balance is too low'),
    ('invalid x-api-key (401)', 1, '::error title=Not read::Faults in the code: invalid x-api-key')])
def test_a_used_up_credit_is_no_failure_and_everything_else_is(read, why, status, said):
    read.box.answer(R, {'private': True})
    assert said in read(why=why, status=status) and not read.wrote()
    assert json.loads((read.box.tmp / 'output').read_text().split('usage=')[1])['input_tokens'] == 1000


def test_in_public_a_used_up_credit_looks_like_every_other_error(read):
    assert read(why='Your credit is used up', status=1) == read(why='invalid x-api-key', status=1) != ''


def test_a_reason_that_is_not_fit_for_the_public_is_not_shown(read, monkeypatch):
    monkeypatch.setenv('PRIVATE_TERMS', 'Blue Heron')
    said = read(why='No blue heron (500)', status=1)
    assert 'not cleared for the public' in said and 'heron' not in said


def test_several_questions_share_the_files_in_the_cache(read, monkeypatch):
    monkeypatch.setenv('TASK', 'bugs\n docs \nbugs\n')
    read.issue(comments=[('OWNER', 'That is meant to be.')])
    read.box.answer(ISSUES.replace('bugs', 'docs'), [])
    said = read(FAULT)
    assert said.count('1 findings') == 2 and read.order == ['asked', 'begun', 'asked', 'begun']  # the second one waits for the first
    same = []
    for asked in read.all:
        assert asked['files'][asked['same'] - 1][0] == 'docs/a.md'
        same.append({**asked, 'files': asked['files'][:asked['same']], 'question': ''})
    assert same[0] == same[1] and read.all[0] != read.all[1]
    assert json.loads((read.box.tmp / 'output').read_text().split('usage=')[1]) == {
        'vendor': 'claude', 'model': rd.asking.vendor('claude', True).MODEL, 'paid_by': 'api', 'output_tokens': 200, 'input_tokens': 2000, 'cost_usd': 0.012}


def test_a_private_repository_is_not_read_by_a_vendor_that_may_train_on_it(read, monkeypatch):
    monkeypatch.setattr(rd.asking, 'vendor', VENDOR)
    monkeypatch.setenv('VENDOR', 'gemini')
    read.box.answer(R, {'private': True})
    with pytest.raises(SystemExit, match='The vendor `gemini` is not asked about a private repository'):
        read(FAULT)
    assert not read.asked and not read.wrote()
    read.box.answer(R, {'private': False})
    assert '1 findings' in read(FAULT)


@pytest.mark.parametrize('why', [rd.asking.NoAnswer('down (500)'), ValueError('a line of the answer is cut')])
def test_one_that_fails_holds_up_no_other(read, monkeypatch, why):
    monkeypatch.setenv('TASK', 'bugs\ndocs')
    read.box.answer(ISSUES.replace('bugs', 'docs'), [])

    def answered(who, asked, limit, used, begun):
        if asked['question'] == rd.TASKS['bugs'][1]:
            raise why
        return {'summary': 'So so.', 'findings': []}
    monkeypatch.setattr(rd.asking, 'answered', answered)
    assert rd.main() == 1 and [made['title'] for made in read.wrote()] == [rd.TASKS['docs'][0]]


def test_an_issue_that_cannot_be_written_costs_no_other_answer(read, monkeypatch, capsys):
    monkeypatch.setenv('TASK', 'bugs\ndocs')
    read.issue()
    read.box.answer(ISSUES.replace('bugs', 'docs'), [])
    read.box.answer(R + '/issues', {'number': 10, 'html_url': 'https://example.com/issues/10'})
    read.box.answer(R + '/issues/9', 'down')
    read.box.answer(R + '/issues/10', {})
    said = read(FAULT, status=1)
    assert '::error title=Not read::Faults in the code: GitHub did not answer' in said and '1 findings, in https://example.com/issues/10' in said
    assert json.loads((read.box.tmp / 'output').read_text().split('usage=')[1])['input_tokens'] == 2000


def test_an_answer_has_the_same_commit_read_again(read):
    read(FAULT)
    read.box.answer(ISSUES, [{'number': 9, 'state': 'open', 'html_url': 'https://example.com/issues/9', 'body': read.wrote(R + '/issues/9')[0]['body']}])
    read.box.answer(R + '/issues/9/comments?per_page=100&page=1', [{'author_association': 'OWNER', 'body': 'That is meant to be.'}])
    assert '0 findings' in read()


def test_a_question_of_your_own_comes_from_a_file(read, monkeypatch):
    monkeypatch.setenv('TASK', 'ask.md')
    label = rd.question('ask.md')[2]
    read.box.answer(ISSUES.replace('reading-bugs', label), [])
    read(FAULT)
    assert read.asked['question'] == 'Is each one kind?' and read.limit == 300000
    assert read.asked['same'] == 0  # nothing would read it again
    assert read.wrote()[0]['title'] == 'Greetings' and read.wrote()[0]['labels[]'] == label


def test_every_question_has_a_label_of_its_own_that_github_takes(read):
    read.box.commit('questions', **{'a/%s.md' % ('long' * 20): 'x', 'b/%s.md' % ('long' * 20): 'x', 'bugs.md': 'x', '\u00e4.md': 'x', '\u00f6.md': 'x'})
    labels = [rd.question(task)[2] for task in ('a/%s.md' % ('long' * 20), 'b/%s.md' % ('long' * 20), 'bugs.md', 'bugs', '\u00e4.md', '\u00f6.md')]
    assert len(set(labels)) == 6 and max(map(len, labels)) <= 50
    read.box.commit('long', **{'long.md': 'why ' * 100})
    assert len(rd.question('long.md')[0]) <= 256 and rd.question('long.md')[1].count('why') == 100


def test_a_task_that_is_not_there_stops_it(read, monkeypatch):
    monkeypatch.setenv('TASK', 'bugz')
    with pytest.raises(SystemExit, match='not one of bugs, docs'):
        read()
