"""The tool that writes a wiki, against a stand-in for OpenWiki that keeps the same files."""
import fcntl
import hashlib
import io
import json
import os
import re
import signal
import subprocess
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
        open('AGENTS.md', 'a').write('\\n<!-- OPENWIKI:START -->\\nSee ' + home + '\\n<!-- OPENWIKI:END -->\\n')
        json.dump({'mode': a['mode']}, open(state, 'w'))
        seen = subprocess.run(['git', 'ls-files', '-o', '--exclude-standard'], capture_output=True, text=True).stdout.split('\\n')
        return dict(runId='r', mode=a['mode'], source=[n for n in seen if n and n != 'AGENTS.md' and not n.startswith(home)], home=home, rules=text('.openwikiignore'),
                    quiet=os.environ.get('OPENWIKI_TELEMETRY_DISABLED'), before=os.environ['npm_config_before'], layout=os.environ.get('OPENWIKI_PRESERVE_LAYOUT'))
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
    assert wiki('submit', '-', given={'claims': [2], 'jobId': 'mine'}) == {'jobId': 'j', 'claims': [2], 'tool': 'submit_page'}
    assert (wiki.box.clone / PAGE).read_text() == TEXT.replace('type', 'id: parts-big-engine\ntype', 1)
    with pytest.raises(SystemExit, match='finish'):
        wiki('submit', '-', given={})
    assert wiki('finish')['tool'] == 'finish'
    assert not os.path.exists('openwiki/.run.json')


def test_openwiki_reports_nothing_and_leaves_no_workflow(wiki):
    answer = wiki('begin')
    assert answer['before'].startswith('20') and answer['quiet'] == '1' and answer['source'] == [] and not os.path.exists('.github')


def test_pages_can_come_and_go_while_the_code_is_as_it_was_unless_somebody_wants_them_kept(wiki, monkeypatch):
    monkeypatch.delenv('OPENWIKI_PRESERVE_LAYOUT', raising=False)
    assert wiki('begin')['layout'] == 'false'
    monkeypatch.setenv('OPENWIKI_PRESERVE_LAYOUT', 'true')
    assert wiki('begin')['layout'] == 'true'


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
    (TEXT, TEXT.replace('type', 'id: "own"\ntype'), 'id: "own"\n'), (TEXT.replace('type', 'id: old\ntype'), TEXT, 'id: old\n'),
    (TEXT.replace('type', 'id: old\ntype'), TEXT.replace('type', 'x: 1 ---\nid: new\ntype'), 'id: old\n'),
    (TEXT.replace('type', 'id: old\ntype'), TEXT.replace('type', 'id: old\nid: new\ntype'), 'id: old\n'),
    (TEXT.replace('type', 'id: old\ntype').replace('---\n\n', '--- # end\n\n'), TEXT, 'id: old\n')])
def test_an_id_never_changes(wiki, committed, written, kept):
    wiki.box.commit(**{PAGE: committed})
    wiki('begin', 'update')
    wiki.box.write(PAGE, written)
    wiki('submit', '-', given={})
    text = (wiki.box.clone / PAGE).read_text()
    assert kept in text and text.count('id: ') == 1


def test_an_id_is_never_empty_and_never_somebody_elses(wiki):
    wiki('begin')
    wiki.box.write(PAGE, TEXT)
    wiki.box.write('openwiki/other.md', TEXT.replace('type', 'id: parts-big-engine\ntype'))
    with pytest.raises(SystemExit, match='openwiki/other.md has the id parts-big-engine already'):
        wiki('submit', '-', given={})
    wiki.box.write('openwiki/日本.md', TEXT)
    with pytest.raises(wk.Failed, match='its name gives none'):
        wk.give_id('openwiki/日本.md', 'openwiki')


@pytest.mark.parametrize('remote, name, namespace', [
    ('https://github.com/Acme/Big_App.git', 'big-app', 'acme-big-app'), ('git@github.com:acme/.tool', 'tool', 'acme-tool'),
    ('https://github.com/acme/old', 'new', 'acme-new'), ('https://user:t0ken@git.example.com/app.git', 'app', 'app'),
    ('https://user:t0/ken@git.example.com:80/acme/app/', 'app', 'acme-app')])
def test_the_manifest_names_the_repository_once_and_for_all(wiki, remote, name, namespace):
    wiki.box.answer('repos/acme/old', {'full_name': 'acme/new'})
    wiki.box.sh('git', 'remote', 'set-url', 'origin', remote)
    wiki('begin')
    said = wiki('finish')
    assert said['namespace'] == namespace and ('GitHub confirmed' in said['look']) == (name == 'new')
    manifest = wiki.box.clone / 'openwiki' / wk.MANIFEST
    assert manifest.read_text() == 'ai-xf: "%s"\nname: %s\nnamespace: %s\nconformance: 2\n' % (wk.AI_XF, name, namespace)
    manifest.write_text('name: mine\nai-xf: "0.1" # old\n')
    wiki('begin', 'update')
    assert wiki('finish') == {'tool': 'finish'}
    assert manifest.read_text() == 'name: mine\nai-xf: "%s"\n' % wk.AI_XF


def test_no_level_of_a_repository_has_the_name_of_another_repository(wiki):
    wiki.box.sh('git', 'remote', 'set-url', 'origin', 'https://github.com/acme/shop')
    wiki.box.commit(**{'%s/README.md' % level: '' for level in ('shop-2', 'shop/2', 'Big__Data', '日本')})
    names = {}
    for level in ('.', 'shop-2', 'shop/2', 'Big__Data', '日本'):
        wiki('--level', level, 'begin')
        names[level] = wiki('--level', level, 'finish')['namespace']
    assert names == {'.': 'acme-shop', 'shop-2': 'acme-shop--shop-2', 'shop/2': 'acme-shop--shop--2', 'Big__Data': 'acme-shop--big-data',
                     '日本': 'acme-shop--e697a5e69cac'}
    assert 'name: shop--shop--2\n' in (wiki.box.clone / 'shop/2/openwiki' / wk.MANIFEST).read_text()


def pages(wiki, *versions):
    listed = {'schemaVersion': 1, 'pages': {'/openwiki/%d é.md' % n: {'pageVersion': v, 'completedRunId': 'r' if n else 'x', 'completedBy': 'coding-agent'}
                                            for n, v in enumerate(versions)}}
    wiki.box.write('openwiki/.page-manifest.json', json.dumps(listed))
    return lambda: json.loads((wiki.box.clone / 'openwiki/.page-manifest.json').read_text())['pages']


def test_a_page_that_somebody_edited_is_one_to_look_at_again(wiki):
    version = 'sha256:' + hashlib.sha256('Größe\n'.encode()).hexdigest()
    now = pages(wiki, version, version, version)
    for name, text in (('0', 'Größe\n'), ('1', 'Size\n')):  # and the third is gone
        wiki.box.write('openwiki/%s é.md' % name, text)
    wiki('begin', 'update')
    assert list(now()) == ['/openwiki/0 é.md']
    wiki.box.write('openwiki/0 é.md', 'Size\n')  # during a run OpenWiki sees to that itself
    wiki('begin')
    assert list(now()) == ['/openwiki/0 é.md']


def test_the_pages_of_a_run_say_who_wrote_them_with_a_version(wiki):
    wiki('begin')
    now = pages(wiki, 'a', 'b')
    wiki('finish')
    assert [page['completedBy'] for page in now().values()] == ['coding-agent', 'coding-agent/' + wk.OPENWIKI.replace('@', '-')]
    assert re.fullmatch(r'[^\s/:]+/\S+', wk.AUTHOR)  # what OKF's validator accepts


def test_a_repository_without_an_address_goes_by_its_folder(wiki):
    wiki.box.sh('git', 'remote', 'remove', 'origin')
    wiki('begin')
    assert wiki('finish')['namespace'] == 'clone'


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
    assert answer['rules'] == '/*\n!/a\n/a/*\n!/a/b\n/a/b/c/*\n!/a/b/c/README.md\n' + own.get('.openwikiignore', '')
    page = wiki('--level', 'a/b', 'next')['job']['path'].lstrip('/')
    wiki.box.write(page, TEXT)
    wiki('--level', 'a/b', 'submit', '-', given={})
    wiki('--level', 'a/b', 'finish')
    assert 'name: clone--a--b\n' in (wiki.box.clone / 'a/b' / name / wk.MANIFEST).read_text().replace('remote', 'clone')
    assert 'id: parts-big-engine\n' in (wiki.box.clone / page).read_text()
    assert wiki.box.sh('git', 'status', '--short') == '?? a/b/%s/' % name


def test_the_wiki_of_the_whole_leaves_out_the_levels_below_but_keeps_its_own_changes(wiki):
    assert wiki('begin')['rules'] is None
    wiki.box.commit(**{'a/openwiki/.last-update.json': '', 'a/b/openwiki/.last-update.json': ''})
    assert wiki('begin')['rules'] == '/a/*\n!/a/README.md\n'
    assert not os.path.exists('.openwikiignore') and os.path.exists('AGENTS.md')
    wiki.box.commit(**{'.openwiki.json': OWN['.openwiki.json'], 'docs/guide/.last-update.json': ''})
    assert wiki('begin')['rules'] is None


def test_the_rules_show_a_level_and_what_the_ones_below_say_of_themselves(wiki):
    """git reads them, and it is stricter than OpenWiki: it never shows what is in a hidden folder."""
    files = ['x.py', 'café/README.md', 'café/x.py', 'café/b/README.md', 'café/b/x.py', 'café/b/c/README.md', 'café/b/c/x.py', 'café/b/c/d/README.md']
    wiki.box.commit(**{'%s/openwiki/.last-update.json' % level: '' for level in ('café', 'café/b', 'café/b/c', 'café/b/c/d')})
    for path in files:
        wiki.box.write(path, '')
    for level, seen in (('.', [0, 1]), ('café', [1, 2, 3]), ('café/b', [3, 4, 5]), ('café/b/c/d', [7])):
        wiki.box.write('../rules', '\n'.join(wk.scope(level)))
        assert wiki.box.sh('git', '-c', 'core.quotePath=false', 'ls-files', '-o', '--exclude-from=../rules').splitlines() == sorted([files[i] for i in seen])


@pytest.mark.parametrize('how, left', [(signal.SIGTERM, False), (signal.SIGKILL, True)])
def test_what_a_level_changed_is_put_back_even_if_the_command_was_killed(wiki, how, left):
    wiki.box.commit(**OWN, **{'a/x.py': ''})
    npx = wiki.box.tmp / 'bin/npx'
    npx.write_text('#!%s\nimport os, sys\nopen("AGENTS.md", "a").write("<!-- OPENWIKI:START -->\\n<!-- OPENWIKI:END -->")\nos.kill(os.getppid(), %d)\nsys.stdin.read()\n' % (
        sys.executable, how))
    npx.chmod(0o755)
    done = subprocess.run([sys.executable, wk.__file__, '--level', 'a', 'begin'], capture_output=True)
    assert done.returncode == (-how if left else 143)
    assert ('.openwiki.json' in wiki.box.sh('git', 'status', '--short')) == left
    with pytest.raises(SystemExit, match='No run is open'):
        wiki('next')
    assert wiki.box.sh('git', 'status', '--short') == ''


def test_what_somebody_wrote_after_the_command_was_killed_stays(wiki, capsys):
    wiki.box.commit(**OWN)
    wiki.box.write('AGENTS.md', 'Rules.\nMore.\n')
    for before in ('first', 'second', None):
        note = {'.openwiki.json': (before, 'ours'), 'AGENTS.md': ('Rules.\n', None), 'CLAUDE.md': ('Gone.\n', None)}
        wiki.box.write('.git/wiki-level.json', json.dumps(note))
        with pytest.raises(SystemExit, match='No run is open'):
            wiki('next')
    assert wiki.box.sh('git', 'status', '--short') == 'M AGENTS.md' and not os.path.exists('.git/wiki-level.json')
    said = capsys.readouterr().err
    assert said.count('.openwiki.json was not put back') == 3 and said.count('There was no such file') == 1
    assert sorted(kept.read_text() for kept in (wiki.box.clone / '.git').glob('wiki-kept-*-openwiki.json')) == ['first', 'second']


def test_two_commands_never_work_at_once(wiki):
    with open('.git/wiki.lock', 'w') as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        with pytest.raises(SystemExit, match='still at work'):
            wiki('begin')
    assert wiki('begin')['mode'] == 'init'


def test_what_is_handed_in_may_be_yaml(wiki, monkeypatch):
    wiki('begin')
    wiki.box.write('../plan.yaml', 'pages:\n  - path: a\n')
    assert wiki('plan', '../plan.yaml') == {'pages': [{'path': 'a'}], 'tool': 'submit_plan'}
    for text in (b'pages: [', b'pages: \xff', b'- path: a', b'', b'pages: !!set {a}', b'pages: !!binary YQ==', b'pages: .nan', b'{"pages": Infinity}'):
        (wiki.box.tmp / 'plan.yaml').write_bytes(text)
        with pytest.raises(SystemExit, match='plan.yaml'):
            wiki('plan', '../plan.yaml')
    wiki.box.write('../plan.yaml', 'pages: [{title: 2030-01-01, 2030-01-02: 2030-01-01T10:00:00Z, at: 2030-01-01 10:00:00, 1: true}]\nrunId: mine\nself: 1\n')
    assert wiki('plan', '../plan.yaml') == {'pages': [{'title': '2030-01-01', '2030-01-02': '2030-01-01T10:00:00Z', 'at': '2030-01-01 10:00:00', '1': True}], 'self': 1, 'tool': 'submit_plan'}
    wiki.box.write('../plan.yaml', 'pages: []')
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
    # what follows belongs to the page, up to a line that only divides it
    after = '\nid: orders\n\n---\n'
    for text in (*(TEXT.replace('---\n\n', end + '\n\n') + after for end in ('--- ', '--- # end', '---x', '----')), '# Engine\n', '-' + TEXT):
        wiki.box.write(PAGE, text)
        with pytest.raises(SystemExit, match='does not start with settings'):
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


@pytest.mark.parametrize('command, said', [
    ([sys.executable, '-c', ''], 'ended without an answer'), (['no-such-program'], 'does not start'),
    ([sys.executable, '-c', 'import os; input(); os.close(0); print(\'{"id": 1, "result": {}}\', flush=True); os._exit(0)'], 'ended without an answer')])
def test_a_server_that_does_not_run(wiki, command, said):
    with pytest.raises(SystemExit, match=said):
        wk.main(['begin'], command)
