"""The tool that writes a wiki, against a stand-in for OpenWiki that keeps the same files."""
import io
import json
import os
import sys

import pytest
from conftest import load

wk = load('tools/wiki.py')
PAGE = 'openwiki/parts/Big Engine.md'
TEXT = '---\ntype: part\n---\n\n# Engine\n'
SERVER = '''
import json, os, subprocess, sys
text = lambda path: open(path).read() if os.path.exists(path) else None
home = json.loads(text('.openwiki.json') or '{}').get('wikiDirectory', 'openwiki')
state, flow = home + '/.run.json', '.github/workflows/openwiki-update.yml'
def do(tool, a):
    if tool == 'begin':
        old = json.load(open(state)) if os.path.exists(state) else None
        if old and old['mode'] != a['mode']:
            raise ValueError('another mode')
        if a['mode'] == 'init' and not os.path.exists(flow):
            os.makedirs(os.path.dirname(flow), exist_ok=True)
            open(flow, 'w').write('theirs')
        os.makedirs(home, exist_ok=True)
        open('AGENTS.md', 'a').write('See ' + home)
        json.dump({'mode': a['mode']}, open(state, 'w'))
        seen = subprocess.run(['git', 'ls-files', '-o', '--exclude-standard'], capture_output=True, text=True).stdout.split('\\n')
        return dict(runId='r', mode=a['mode'], source=[n for n in seen if n and n != 'AGENTS.md' and not n.startswith(home)], home=home, rules=text('.openwikiignore'),
                    quiet=os.environ.get('OPENWIKI_TELEMETRY_DISABLED'))
    assert a.pop('runId') == 'r'
    if tool == 'next_page':
        return {'status': 'complete'} if os.path.exists(home + '/.done') else {'job': {'id': 'j', 'path': '/' + home + '/%s'}}
    if tool == 'submit_page':
        open(home + '/.done', 'w').close()
    if tool == 'finish':
        os.remove(state)
    return dict(a, tool=tool)
for line in sys.stdin:
    m = json.loads(line)
    if 'id' not in m:
        continue
    result = {}
    if m['method'] == 'tools/call':
        try:
            answer, bad = json.dumps(do(m['params']['name'][len('openwiki_'):], m['params']['arguments'])), False
        except ValueError as e:
            answer, bad = str(e), True
        result = {'content': [{'type': 'text', 'text': answer}], 'isError': bad}
    print(json.dumps({'jsonrpc': '2.0', 'id': m['id'], 'result': result}), flush=True)
''' % PAGE[len('openwiki/'):]


@pytest.fixture
def wiki(box, monkeypatch, capsys):
    box.commit(**{'README.md': 'Hello.\n'})
    script = box.tmp / 'server.py'
    script.write_text(SERVER)

    def call(*args, given=None):
        monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps(given)))
        wk.main(list(args), [sys.executable, str(script)])
        return json.loads(capsys.readouterr().out)
    call.box = box
    return call


def test_a_run_from_its_start_to_its_end(wiki):
    assert wiki('begin')['mode'] == 'init'
    assert wiki('plan', '-', given={'pages': [1]}) == {'pages': [1], 'tool': 'submit_plan'}
    assert wiki('next')['job']['path'] == '/' + PAGE
    wiki.box.write(PAGE, TEXT)
    assert wiki('submit', '-', given={'claims': [2]}) == {'jobId': 'j', 'claims': [2], 'tool': 'submit_page'}
    assert (wiki.box.clone / PAGE).read_text() == TEXT.replace('type', 'id: parts-big-engine\ntype', 1)
    with pytest.raises(SystemExit, match='finish'):
        wiki('submit', '-', given={})
    assert wiki('finish') == {'tool': 'finish'}
    assert not os.path.exists('openwiki/.run.json')


def test_openwiki_reports_nothing_and_leaves_no_workflow(wiki):
    answer = wiki('begin')
    assert answer['quiet'] == '1' and answer['source'] == [] and not os.path.exists('.github')


def test_what_a_person_has_git_ignore_stays_ignored(wiki):
    own = wiki.box.tmp / 'own'
    own.write_text('*.log')
    wiki.box.sh('git', 'config', 'core.excludesFile', str(own))
    wiki.box.write('a.log', '')
    wiki.box.write('b.txt', '')
    assert wiki('begin')['source'] == ['b.txt']


def test_a_workflow_that_was_there_stays(wiki):
    wiki.box.commit(**{wk.WORKFLOW: 'ours', '.github/other': ''})
    wiki('begin')
    assert (wiki.box.clone / wk.WORKFLOW).read_text() == 'ours'


def test_a_written_wiki_is_updated_and_an_interrupted_run_goes_on_as_it_was(wiki):
    wiki.box.write('openwiki/.last-update.json', '{}')
    assert wiki('begin')['mode'] == 'update'
    wiki.box.write('openwiki/.run.json', '{"mode": "init"}')
    assert wiki('begin', 'update')['mode'] == 'init'


@pytest.mark.parametrize('committed, written, kept', [
    (TEXT, TEXT.replace('type', 'id: "own"\ntype'), 'id: "own"\n'), (TEXT.replace('type', 'id: old\ntype'), TEXT, 'id: old\n')])
def test_an_id_never_changes(wiki, committed, written, kept):
    wiki.box.commit(**{PAGE: committed})
    wiki('begin', 'update')
    wiki.box.write(PAGE, written)
    wiki('submit', '-', given={})
    text = (wiki.box.clone / PAGE).read_text()
    assert kept in text and text.count('id: ') == 1


@pytest.mark.parametrize('remote, name, namespace', [
    ('https://github.com/Acme/Big_App.git', 'big-app', 'acme-big-app'), ('git@github.com:acme/.tool', 'tool', 'acme-tool')])
def test_the_manifest_names_the_repository_once_and_for_all(wiki, remote, name, namespace):
    wiki.box.sh('git', 'remote', 'set-url', 'origin', remote)
    wiki('begin')
    wiki('finish')
    manifest = wiki.box.clone / 'openwiki' / wk.MANIFEST
    assert manifest.read_text() == 'ai-xf: "%s"\nname: %s\nnamespace: %s\nconformance: 2\n' % (wk.AI_XF, name, namespace)
    manifest.write_text('name: mine\nai-xf: "0.1" # old\n')
    wiki('begin', 'update')
    wiki('finish')
    assert manifest.read_text() == 'name: mine\nai-xf: "%s"\n' % wk.AI_XF


def test_a_second_first_run_would_delete_the_wiki_and_does_not_start(wiki):
    wiki.box.write('openwiki/INSTRUCTIONS.md', 'Short.')
    wiki('begin', 'init')
    wiki('finish')
    wiki.box.write(PAGE, TEXT)
    for args in (['begin'], ['begin', 'init']):
        with pytest.raises(SystemExit, match='would delete'):
            wiki(*args)
    assert wiki('begin', 'update')['mode'] == 'update'


OWN = {'.openwiki.json': '{"wikiDirectory": "docs/guide"}', '.openwikiignore': 'secret/\n', 'AGENTS.md': 'Rules.\n'}


@pytest.mark.parametrize('own, name', [({}, 'openwiki'), (OWN, 'guide')])
def test_a_level_is_written_on_its_own_and_leaves_the_rest_as_it_was(wiki, own, name):
    wiki.box.commit(**own, **{'a/b/c/%s/.last-update.json' % name: '', 'd/%s/.last-update.json' % name: ''})
    answer = wiki('--level', 'a/b/', 'begin')
    assert answer['home'] == 'a/b/' + name and answer['source'] == []
    assert answer['rules'] == '/*\n!/a/b\n/a/b/c\n!/a/b/c/README.md\n' + own.get('.openwikiignore', '')
    page = wiki('--level', 'a/b', 'next')['job']['path'].lstrip('/')
    wiki.box.write(page, TEXT)
    wiki('--level', 'a/b', 'submit', '-', given={})
    wiki('--level', 'a/b', 'finish')
    assert 'name: clone-a-b\n' in (wiki.box.clone / 'a/b' / name / wk.MANIFEST).read_text().replace('remote', 'clone')
    assert 'id: parts-big-engine\n' in (wiki.box.clone / page).read_text()
    assert wiki.box.sh('git', 'status', '--short') == '?? a/b/%s/' % name


def test_the_wiki_of_the_whole_leaves_out_the_levels_below_but_keeps_its_own_changes(wiki):
    assert wiki('begin')['rules'] is None
    wiki.box.commit(**{'a/openwiki/.last-update.json': '', 'a/b/openwiki/.last-update.json': ''})
    assert wiki('begin')['rules'] == '/a\n!/a/README.md\n/a/b\n!/a/b/README.md\n'
    assert not os.path.exists('.openwikiignore') and os.path.exists('AGENTS.md')
    wiki.box.commit(**{'.openwiki.json': OWN['.openwiki.json'], 'docs/guide/.last-update.json': ''})
    assert wiki('begin')['rules'] is None


def test_what_is_handed_in_may_be_yaml(wiki, monkeypatch):
    wiki('begin')
    wiki.box.write('../plan.yaml', 'pages:\n  - path: a\n')
    assert wiki('plan', '../plan.yaml') == {'pages': [{'path': 'a'}], 'tool': 'submit_plan'}
    wiki.box.write('../plan.yaml', 'pages: [')
    with pytest.raises(SystemExit, match='plan.yaml'):
        wiki('plan', '../plan.yaml')
    monkeypatch.setitem(sys.modules, 'yaml', None)
    with pytest.raises(SystemExit, match='yaml'):
        wiki('plan', '../plan.yaml')


def test_what_goes_wrong_is_said_in_one_line(wiki, tmp_path, monkeypatch):
    for args, said in ((['next'], 'No run is open'), (['begin', 'again'], 'init or update'), (['plan'], 'wiki.py begin'),
                       (['--level', '../x', 'begin'], 'not a folder'), (['--level', 'nowhere', 'begin'], 'not a folder')):
        with pytest.raises(SystemExit, match=said):
            wiki(*args)
    wiki('begin')
    with pytest.raises(SystemExit, match='not written yet'):
        wiki('submit', '-', given={})
    with pytest.raises(SystemExit, match='nowhere.json'):
        wiki('plan', 'nowhere.json')
    wiki.box.write('openwiki/.run.json', '{"mode": "other"}')
    monkeypatch.setattr(wk, 'read', lambda path: {'mode': 'update'})
    with pytest.raises(SystemExit, match='another mode'):
        wiki('next')
    monkeypatch.chdir(wiki.box.clone / 'openwiki')
    with pytest.raises(SystemExit, match='top of the repository'):
        wiki('next')


@pytest.mark.parametrize('command, said', [([sys.executable, '-c', ''], 'ended without an answer'), (['no-such-program'], 'does not start')])
def test_a_server_that_does_not_run(wiki, command, said):
    with pytest.raises(SystemExit, match=said):
        wk.main(['begin'], command)
