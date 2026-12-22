"""Looking for newer versions, with what the makers publish given by the test."""
import hashlib
import json
import os
import tomllib

import pytest
import yaml
from conftest import ROOT, load

fm = load('tools/formats.py')
OLD = '''# A comment

[one]
npm = "one"
version = "0.9.1"
before = "2030-01-01T00:00:00Z"

[two]
npm = "two"
version = "1.0.0"

[three]
validator = "acme/three/old/tools/check.py"
sha256 = "0"
version = "0.3"
'''


@pytest.fixture
def published(monkeypatch, tmp_path):
    def offer(one, two, spec):
        package = {name: json.dumps({'dist-tags': {'latest': version}, 'time': {version: 'the day of ' + version}}) for name, version in (('one', one), ('two', two))}
        pages = {**{'https://registry.npmjs.org/' + name: text for name, text in package.items()},
                 fm.RAW + 'acme/three/new/SPEC.md': spec, fm.RAW + 'acme/three/new/tools/check.py': 'print()'}
        monkeypatch.setattr(fm, 'get', lambda url: pages[url].encode())
        monkeypatch.setattr(fm, 'head', lambda repository: {'acme/three': 'new'}[repository])
        return fm.update(str(file)), file.read_text()
    file = tmp_path / 'formats.toml'
    file.write_text(OLD)
    return offer


def test_newer_versions_are_written_down_and_the_rest_stays(published):
    news, text = published('0.10.0', '1.0.0', 'x\n**Version:** 0.4.1\n')
    assert news == ['one 0.10.0, was 0.9.1', 'three 0.4.1, was 0.3']
    assert text.startswith('# A comment\n\n[one]\n')
    assert tomllib.loads(text) == {
        'one': {'npm': 'one', 'version': '0.10.0', 'before': 'the day of 0.10.0'}, 'two': {'npm': 'two', 'version': '1.0.0'},
        'three': {'validator': 'acme/three/new/tools/check.py', 'sha256': hashlib.sha256(b'print()').hexdigest(), 'version': '0.4.1'}}


def test_nothing_changes_without_a_new_version_even_if_the_code_moved(published):
    assert published('0.9.1', '0.9.9', '**Version 0.3**') == ([], OLD)


def test_a_specification_without_a_version_is_not_guessed(published):
    with pytest.raises(fm.Failed, match='which version'):
        published('0.9.1', '1.0.0', 'Version unknown')


def test_a_version_that_is_no_number_is_refused(published):
    with pytest.raises(fm.Failed, match='not a number'):
        published('2.0.0-beta\nnews=x', '1.0.0', '**Version 0.3**')


def test_the_file_here_names_what_the_tools_need():
    with open(fm.FILE, 'rb') as f:
        entries = tomllib.load(f)
    assert list(entries) == ['openwiki', 'okf', 'ai-xf'] and entries['openwiki']['before']
    for entry in entries.values():
        assert fm.number(entry) and ('validator' not in entry or len(entry['sha256']) == 64 and len(entry['validator'].split('/')[2]) == 40)


def test_the_weekly_workflow_proposes_only_from_the_default_branch_and_only_what_was_tried():
    with open(ROOT + '/.github/workflows/formats.yml', encoding='utf-8') as f:
        jobs = yaml.safe_load(f)['jobs']
    assert jobs['propose']['if'] == ("needs.try.outputs.news != '' && "
                                     "(github.event_name == 'schedule' || github.ref_name == github.event.repository.default_branch)")
    script = jobs['propose']['steps'][-1]['run']
    assert script.index('"$TRIED" ]') < script.index('git push') and 'permissions' not in jobs['try']


def test_an_address_that_does_not_answer_is_named(monkeypatch):
    done = type('Done', (), {'returncode': 22, 'stderr': b'404', 'stdout': ''})
    monkeypatch.setattr(fm.subprocess, 'run', lambda *a, **k: done)
    with pytest.raises(SystemExit, match='registry.npmjs.org.*404'):
        fm.main(['update'])
    with pytest.raises(SystemExit, match='formats.py update'):
        fm.main([])


@pytest.mark.parametrize('wrong', [None, 'check.py docs ended with 1', 'which statements rest on code', 'that it has just updated', 'a correction', 'only moved'])
def test_the_trial_writes_two_pages_then_changes_them_and_checks_them(monkeypatch, wrong):
    asked, jobs = [], ['openwiki/quickstart.md', 'openwiki/parts/greeting.md']
    due = ['Not due: %d of 3' % (wrong == 'only moved'), 'Not due: 0 of 3', 'Not due: %d of 3' % bool(wrong and 'just' in wrong), '- c%d: greet puts Hello before a name.\n  greet.py#L1-L2 (now L3-L4)\n' * 2 % (1, 2)]

    def run(command, input, cwd, **_):
        asked.append(command[2] if command[1].endswith('wiki.py') else ' '.join(command[1:])[-13:])
        answer = '{}'
        if asked[-1] == 'next' and jobs:
            answer = json.dumps({'job': {'path': '/' + jobs.pop()}})
        if asked[-1] == 'due':
            answer = due.pop() + ('' if wrong and 'rest' in wrong else '+    return "Hello, " + name + "!"\n')
        if asked[-1] == 'proof':
            answer = '[greet.py#L1-L2]' * 3 + 'greet is loud.'
        if asked[-1] == 'update':
            answer = '{"status": "%s"}' % ('noop' if wrong == 'a correction' and asked.count('update') == 3 else 'complete')
        if asked[-1] == 'update' and asked.count('update') == 1:
            assert json.loads(input)['confirmed'] == ['c1'] and json.loads(input)['claims'][0]['id'] == 'c2'
            assert sorted(os.listdir(cwd + '/openwiki/parts')) == ['farewell.md', 'greeting.md']
        return type('Done', (), {'returncode': int(asked[-1] == 'check.py docs' and wrong is not None), 'stdout': answer})
    monkeypatch.setattr(fm.subprocess, 'run', run)
    if not wrong:
        fm.main(['try'])
    else:
        with pytest.raises(SystemExit, match=wrong):
            fm.main(['try'])
    steps = ['begin', 'plan', 'next', 'submit', 'next', 'submit', 'next', 'finish', 'due', 'update', 'due', 'proof',
             'update', 'update', 'proof', 'due', 'update', 'due', 'update', 'check.py docs']
    done = [a for a in asked if a in steps]
    assert done == steps[:len(done)]
    assert len(done) == {'which statements rest on code': 9, 'that it has just updated': 11, 'a correction': 14, 'only moved': 18}.get(wrong, 20)
