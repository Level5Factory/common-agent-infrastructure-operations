"""The tool that writes a wiki, against a stand-in for OpenWiki that keeps the same files."""
import datetime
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
        if (text('.git/info/exclude') or '').endswith('openwiki/quiet\\n') and not a['force']:
            return {'status': 'noop'}
        json.dump({'mode': a['mode']}, open(state, 'w'))
        seen = subprocess.run(['git', 'ls-files', '-o', '--exclude-standard'], capture_output=True, text=True).stdout.split('\\n')
        return dict(runId='r', status='active', mode=a['mode'],
                    pageUpdateWindows=[dict(pages=['p'], commits=['long'], changedPaths=['long'])], source=[n for n in seen if n and n != 'AGENTS.md' and not n.startswith(home)], home=home, rules=text('.openwikiignore'),
                    quiet=os.environ.get('OPENWIKI_TELEMETRY_DISABLED'), before=os.environ['npm_config_before'], layout=os.environ.get('OPENWIKI_PRESERVE_LAYOUT'))
    assert a.pop('runId') == 'r'
    open('.git/handed.jsonl', 'a').write(json.dumps(dict(a, tool=tool)) + '\\n')
    now = json.load(open(state))
    if tool == 'submit_plan' and all('path' in p for p in a['pages'] if isinstance(p, dict)):
        now['queue'] = [p['path'] for p in a['pages'] if isinstance(p, dict)]
    if tool == 'submit_page' and now.get('queue'):
        if a.get('claims') == [{'statement': 'No.', 'evidence': [{'resource': 'repo://no.py#L1'}]}]:
            os.remove(now['queue'][0][1:]), os.rmdir(os.path.dirname(now['queue'][0][1:]))
            raise ValueError('no.py is not there')
        now['queue'].pop(0)
    json.dump(now, open(state, 'w'))
    if tool == 'next_page' and 'queue' in now:
        return {'job': {'id': 'j', 'path': now['queue'][0]}} if now['queue'] else {'status': 'complete'}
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
        out = capsys.readouterr().out
        return json.loads(out) if out.startswith('{') else out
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
    answer = wiki('begin')
    assert answer['mode'] == 'update' and answer['pageUpdateWindows'] == [{'pages': ['p']}]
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


CODE = ['def pay(order):\n', '    order.paid = True\n', '\n', 'def cancel(order):\n', '    order.gone = True\n', '\n', 'def ship(order):\n', '    order.sent = True\n']
ORDERS, STOCK = 'openwiki/orders.md', 'openwiki/parts/stock.md'


def written(wiki):
    """A wiki of two pages with a statement for each function, as OpenWiki leaves it, and the ids that stand for the statements."""
    wiki.box.commit(**{'shop.py': ''.join(CODE), 'old.py': 'x = 1\n'})
    head = wiki.box.sh('git', 'rev-parse', 'HEAD')
    cited = {'a1' * 16: (ORDERS, 'An order can be paid.', 'shop.py', 1, 2), 'a2' * 16: (ORDERS, 'An order can be cancelled.', 'shop.py', 4, 5),
             'b1' * 16: (STOCK, 'What is sent is marked.', 'shop.py', 7, 8), 'b2' * 16: (STOCK, 'x is one.', 'old.py', 1, 1)}
    files = {page: TEXT.replace('type', 'id: %s\ndescription: Old.\ntype' % page[9:-3].replace('/', '-')) for page in (ORDERS, STOCK)}
    now = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
    listed = {page: {'gitHead': head, 'pageVersion': 'sha256:' + hashlib.sha256(text.encode()).hexdigest()} for page, text in files.items()}
    for page in listed:
        files['openwiki/.claims/%s.json' % page[9:-3]] = json.dumps({'claims': [
            {'id': 'claim_' + name, 'statement': said, 'evidence': [{'resource': 'repo://%s#L%d-L%d' % (path, first, last), 'version': version(path, first, last)}]}
            for name, (where, said, path, first, last) in cited.items() if where == page]})
    wiki.box.commit(**files, **{'openwiki/.last-update.json': json.dumps({'gitHead': head, 'updatedAt': now.isoformat().replace('+00:00', 'Z')}),
                                'openwiki/.page-manifest.json': json.dumps({'pages': {'/' + page: entry for page, entry in listed.items()}})})


def version(path, first, last):
    lines = open(path).read().split('\n')[first - 1:last]
    return 'repo-lines-v1:sha256:%s:e30' % hashlib.sha256(''.join(line + '\n' for line in lines).encode()).hexdigest()


def handed(wiki, tool):
    return [a for a in map(json.loads, open('.git/handed.jsonl')) if a.pop('tool') == tool]


CHANGED = ''.join(['# The shop\n', *CODE[:4], '    if order.paid:\n', '        return\n', *CODE[4:]])


def test_an_update_waits_until_it_is_worth_it_and_then_shows_what_changed_and_no_more(wiki):
    written(wiki)
    assert wiki('due', '0').startswith('Not due: 0 of 4 statements rest on lines that have changed, and 0 files are new. The last update was 1 days ago.')
    wiki.box.commit(**{'shop.py': CHANGED, 'new/tool.py': 'a\nb\n', 'new/secret.py': 'a\n', 'new/a\tb.py': 'a\n', 'openwiki/new.md': TEXT, '.openwikiignore': 'secret.py\n',
                           'sub/openwiki/.last-update.json': '{}', 'sub/x.py': 'a\n', 'sub/README.md': 'a\n'})
    os.remove('old.py')
    said = wiki('due')
    assert said.startswith('Not due: 2 of 4 statements') and 'due 0' in said and 'shop.py' not in said
    said = wiki('due', '1')
    assert said.startswith('Due.\n\n' + wk.TODO % {'level': ''} + '\n2 of 4 statements')  # what stays the same comes first
    assert said.split('\n\n')[3:7] == [
        'openwiki/orders.md\n- ca2a2a2a: An order can be cancelled.\n  shop.py#L4-L5 (now L5-L8)',
        'openwiki/parts/stock.md\n- cb2b2b2b: x is one.\n  old.py#L1-L1 (not found)',
        'old.py, for cb2b2b2b\nWhat was there is not known, or the file is gone. Look for yourself.',
        'shop.py, for ca2a2a2a\n def cancel(order):\n+    if order.paid:\n+        return\n     order.gone = True']
    assert 'New files, with their number of lines: .openwikiignore (1), new/a\tb.py (1), new/tool.py (2), sub/README.md (1)\n' in said


def test_a_larger_change_does_not_wait_and_an_unknown_commit_is_no_reason_to_be_silent(wiki, monkeypatch):
    written(wiki)
    monkeypatch.setattr(wk, 'MANY', 1)
    wiki.box.write('shop.py', CHANGED)
    assert wiki('due').startswith('Due.') and '\n1 of 4 statements' in wiki('due')
    last = json.loads((wiki.box.clone / 'openwiki/.last-update.json').read_text())
    wiki.box.write('openwiki/.last-update.json', json.dumps({**last, 'gitHead': '1' * 40}))
    with pytest.raises(SystemExit, match='git fetch origin 1111'):
        wiki('due')
    with pytest.raises(SystemExit, match='a number of days, not soon'):
        wiki('due', 'soon')


def test_what_can_not_be_compared_counts_as_changed_and_needs_other_evidence(wiki):
    written(wiki)
    path = 'openwiki/.claims/orders.json'
    wiki.box.write(path, (wiki.box.clone / path).read_text().replace('repo-lines-v1', 'v2', 1))
    wiki.box.write('openwiki/.claims/parts/stock.json', json.dumps({'claims': [
        {'id': 'claim_f', 'statement': 'The whole.', 'evidence': [{'resource': 'repo://old.py', 'version': 'repo-file-v1:sha256:1'}]},
        {'id': 'claim_e', 'statement': 'Elsewhere.', 'evidence': [{'resource': 'https://example.com/', 'version': '1'}]}]}))
    said = wiki('due', '0')
    assert '3 of 4 statements' in said and 'cf: The whole.\n  old.py (not found)' in said and 'ce: Elsewhere.\n  https://example.com/ (not found)' in said
    assert 'ca1a1a1a: An order can be paid.\n  shop.py#L1-L2 (not found)' in said and 'shop.py, for ca1a1a1a\nWhat was there is not known' in said
    with pytest.raises(SystemExit, match='cf rests on lines that were not found'):
        wiki('update', '-', given={'confirmed': ['cf']})


@pytest.mark.parametrize('path', ['notes.txt', '../secret', '{outside}', 'link', 'folder/secret', 'was.txt'])
def test_a_wiki_from_somebody_else_shows_no_file_that_is_not_in_the_repository(wiki, path):
    wiki.box.commit(**{'was.txt': 'a\n'})
    written(wiki)
    outside = os.path.realpath('../secret')
    os.symlink(outside, 'link')
    os.symlink('..', 'folder')
    wiki.box.sh('git', 'add', 'link', 'folder')
    wiki.box.sh('git', 'rm', '-q', '--cached', 'was.txt')
    wiki.box.sh('git', 'commit', '-qm', 'Links')
    for name in ('../secret', 'notes.txt', 'was.txt'):
        with open(name, 'w') as f:
            f.write('password\n')
    path = path.format(outside=outside)
    as_link = outside if path == 'link' else 'a\n' if path == 'was.txt' else 'password\n'
    wiki.box.write('openwiki/.claims/parts/stock.json', json.dumps({'claims': [
        {'id': 'claim_f%d' % n, 'statement': 'Look.', 'evidence': [{'resource': 'repo://' + where, 'version': 'repo-lines-v1:sha256:%s:e30' % hashlib.sha256(
            noted.encode()).hexdigest()}]} for n, (where, noted) in enumerate([
                (path + '#L1', as_link), (path, as_link), (path + '#L1', ''), (path + '#L2', ''), ('shop.py#L99', ''), ('shop.py#L0', ''), ('shop.py#L3-L2', '')])]}))
    said = wiki('due', '0') + wiki('proof')
    assert 'password' not in said and said.count('(not found)') == 7 and '\n## ' + path not in said
    for link in ('parts/more.md', 'more', '.page-manifest.json', '.claims/orders.json'):
        wiki.box.sh('rm', '-f', 'openwiki/' + link)
        os.symlink(os.path.dirname(outside) if link == 'more' else outside, 'openwiki/' + link)
        for command in (['due'], ['proof'], ['update', '-']):
            with pytest.raises(SystemExit, match='%s is a link' % link):
                wiki(*command, given={})
        os.remove('openwiki/' + link)


def test_a_level_has_updates_of_its_own_and_the_commands_for_them(wiki):
    written(wiki)
    os.mkdir('my part')
    wiki.box.sh('git', 'mv', 'openwiki', 'my part/openwiki')
    path = 'my part/openwiki/.page-manifest.json'
    wiki.box.commit(**{'shop.py': CHANGED, path: (wiki.box.clone / path).read_text().replace('/openwiki/', '/my part/openwiki/')})
    said = wiki('--level', 'my part', 'due')
    assert said.startswith('Not due: 1 of 4') and "`wiki.py --level 'my part' due 0`" in said
    said = wiki('--level', 'my part', 'due', '0')
    assert "`wiki.py --level 'my part' update <file>`" in said and "`wiki.py --level 'my part' proof`" in said
    wiki.box.write('my part/' + STOCK, TEXT + 'Mine.\n')
    wiki('--level', 'my part', 'update', '-', given={'confirmed': ['ca2']})
    assert [p['path'] for p in handed(wiki, 'submit_plan')[0]['pages']] == ['/my part/' + ORDERS, '/my part/' + STOCK]
    assert '## my part/' + STOCK + '\nMine.\n' in wiki('--level', 'my part', 'proof').replace('# Engine\n', '')
    with pytest.raises(SystemExit, match='There is no wiki here yet'):
        wiki('due')


def test_a_commit_that_is_missing_is_named_only_if_the_old_code_is_needed(wiki):
    written(wiki)
    path = 'openwiki/.page-manifest.json'
    wiki.box.write(path, (wiki.box.clone / path).read_text().replace(wiki.box.sh('git', 'rev-parse', 'HEAD~1').strip(), '2' * 40))
    assert wiki('due', '0').startswith('Not due')
    wiki.box.write('shop.py', CHANGED)
    with pytest.raises(SystemExit, match='(?s)git fetch origin 2222.*begin update'):
        wiki('due', '0')


@pytest.mark.parametrize('file, place', [('.last-update.json', []), ('.page-manifest.json', ['pages', '/' + ORDERS])])
@pytest.mark.parametrize('commit', ['main; run this', '--upload-pack=this', '1' * 40 + '\nrun this', None, ['this']])
def test_what_a_wiki_from_somebody_else_calls_its_commit_never_gets_into_a_command(wiki, file, place, commit):
    written(wiki)
    wiki.box.write('shop.py', CHANGED)
    noted = where = json.loads(wk.content('openwiki/' + file))
    for name in place:
        where = where[name]
    where['gitHead'] = commit
    wiki.box.write('openwiki/' + file, json.dumps(noted))
    if place and commit is None:  # then it is the commit of the last update
        assert wiki('due', '0').startswith('Due.')
        return
    with pytest.raises(SystemExit, match='does not say which commit') as said:
        wiki('due', '0')
    assert 'this' not in str(said.value)


def test_code_and_names_that_are_no_utf_8_can_be_shown(wiki):
    written(wiki)
    with open('shop.py', 'wb') as f:
        f.write(CHANGED.encode().replace(b'order.paid:', b'"caf\xe9":'))
    with open(b'caf\xe9.py', 'w') as f:
        f.write('a\n')
    wiki.box.commit()
    wiki('update', '-', given={'confirmed': ['ca2'], 'claims': [{'id': 'cb2', 'statement': 'x is 1.'}]})
    path = 'openwiki/.claims/orders.json'
    claims = json.loads(wk.content(path))
    said = [subprocess.run([sys.executable, wk.__file__, 'due', '0'], capture_output=True, env={**os.environ, 'PYTHONIOENCODING': 'utf-8:strict'})]
    claims['claims'].append({'id': 'claim_c', 'statement': 'New.', 'evidence': [{'resource': 'repo://shop.py#L6', 'version': 'repo-lines-v1:sha256:%s:e30' % (
        hashlib.sha256('    if "caf\ufffd":\n'.encode()).hexdigest())}]})
    wiki.box.write(path, json.dumps(claims))
    said.append(subprocess.run([sys.executable, wk.__file__, 'proof'], capture_output=True, env={**os.environ, 'PYTHONIOENCODING': 'utf-8:strict'}))
    assert [(done.returncode, b'if "caf\\udce9":' in done.stdout) for done in said] == [(0, True)] * 2, said
    assert b'New files, with their number of lines: caf\\udce9.py (1)' in said[0].stdout


@pytest.mark.parametrize('old, new, changed, now', [
    ('abXcdXe', 'abcdXe', True, 'not found'), ('abXcdXe', 'yabXcdXe', False, 'now L4-L4'), ('abXcde', 'cdeabX', False, 'now L6-L6'),
    ('abXcde', 'abXcXde', False, 'now L3-L3'), ('abXcde', 'yabXcXde', False, 'now L4-L4'), ('abXcde', '', True, 'not found'), ('abXcde', 'abcde', True, 'not found')])
def test_another_copy_of_deleted_lines_does_not_stand_in_for_them(wiki, old, new, changed, now):
    wiki.box.commit(code=''.join(c + '\n' for c in old))
    head, noted = wk.commit_of('HEAD'), version('code', 3, 3)
    wiki.box.write('code', ''.join(c + '\n' for c in new))
    found = wk.Cited({'resource': 'repo://code#L3', 'version': noted}, [None, head], {'code'})
    assert (found.changed, found.where()) == (changed, now)


def test_old_code_is_read_only_where_the_sums_differ_and_signs_that_are_no_utf_8_are_no_change(wiki, monkeypatch):
    with open('code', 'wb') as f:
        f.write(b'a\ncaf\xe9\n')
    noted = 'repo-lines-v1:sha256:%s:e30' % hashlib.sha256('caf\ufffd\n'.encode()).hexdigest()
    os.mkdir('C#')
    wiki.box.write('C#/a b.py', 'a\nb')
    last = 'repo-lines-v1:sha256:%s:e30' % hashlib.sha256(b'b').hexdigest()  # there is no line feed at the end
    monkeypatch.setattr(wk, 'at', None)
    assert not wk.Cited({'resource': 'repo://code#L2', 'version': noted}, ['1' * 40], {'code'}).changed
    found = wk.Cited({**wk.cite('C#/a b.py#L2')[0], 'version': last}, ['1' * 40], {'C#/a b.py'})
    assert not found.changed and str(found) == 'C#/a b.py#L2-L2'


@pytest.mark.parametrize('new, first, last, where, said', [
    ('abcde', 1, 3, (1, 3), ' b\n c\n'), ('xabcde', 1, 3, (2, 4), ' b\n c\n'), ('abxcde', 1, 3, (1, 4), ' b\n+x\n c\n'),
    ('axbcxde', 1, 3, (2, 4), ' b\n c\n'), ('axxde', 1, 3, (1, 3), '-b\n-c\n+x\n+x\n'), ('ade', 1, 3, (1, 1), '-b\n-c\n'),
    ('abcdefghXj', 0, 10, (0, 10), ' a\n b\n ...\n g\n h\n-i\n+X\n j\n')])
def test_lines_are_followed_through_a_change(new, first, last, where, said):
    old = 'abcdefghij' if last == 10 else 'abcde'
    assert wk.compare([c + '\n' for c in old], [c + '\n' for c in new], first, last) == (*where, said)


def test_an_update_is_handed_in_at_once_and_what_is_not_said_stays_as_it_was(wiki):
    written(wiki)
    wiki.box.commit(**{'shop.py': CHANGED, 'old.py': 'x = 2\n'})
    wiki.box.write(ORDERS, TEXT.replace('type', 'id: orders\ntype') + 'Not once it is paid.\n')
    wiki.box.write('openwiki/new.md', TEXT)
    answer = wiki('update', '-', given={'confirmed': ['ca2a2a2a'], 'retracted': ['claim_' + 'b2' * 16], 'claims': [
        {'id': 'cb1', 'statement': 'It is marked.'}, {'page': 'openwiki/new.md', 'statement': 'New.', 'evidence': ['shop.py#L1-L2', {'resource': 'repo://old.py#L1'}, 'a (b)/ä%.py#L3']}]})
    assert 'namespace' in answer and not os.path.exists('openwiki/.run.json')
    assert [p['path'] for p in handed(wiki, 'submit_plan')[0]['pages']] == ['/openwiki/new.md', '/' + ORDERS, '/' + STOCK]
    new, orders, stock = handed(wiki, 'submit_page')
    assert [e['resource'] for e in new['claims'][0]['evidence']] == ['repo://shop.py#L1-L2', 'repo://old.py#L1', 'repo://a%20(b)/%C3%A4%25.py#L3']
    assert orders['claims'] == [{'id': 'claim_' + 'a2' * 16, 'statement': 'An order can be cancelled.', 'evidence': [{'resource': 'repo://shop.py#L5-L8'}]}]
    assert stock['claims'] == [{'id': 'claim_' + 'b1' * 16, 'statement': 'It is marked.', 'evidence': [{'resource': 'repo://shop.py#L10-L11'}]}]
    assert stock['retractedClaimIds'] == ['claim_' + 'b2' * 16]
    assert 'id: new\n' in (wiki.box.clone / 'openwiki/new.md').read_text()


@pytest.mark.parametrize('given, said', [
    ({}, 'Not decided yet:\nca2a2a2a: An order can be cancelled.\ncb2b2b2b: x is one.$'), ({'confirmed': ['cb2']}, 'cb2b2b2b rests on lines that were not found'), ({'confirmed': ['ca2a2a2a'], 'pages': []}, 'nothing else'),
    ({'confirmed': ['ca2a2a2a', 'cff']}, 'cff: There is no such'), ({'confirmed': ['ca2', 'ca2a']}, 'ca2a: It is there twice'),
    ({'confirmed': ['ca2'], 'retracted': ['cb2'], 'claims': [{'statement': 'New.', 'page': 'openwiki/no.md', 'evidence': ['shop.py#L1']}]}, 'openwiki/no.md is not written yet'),
    ({'confirmed': ['ca2'], 'retracted': ['cb2'], 'claims': [{'statement': 'New.', 'page': STOCK, 'evidence': 3}]}, 'is a list of places'), ({'claims': [{'id': 'ca2', 'evidence': ['shop.py']}]}, 'with their lines'), ({'claims': ['New.']}, 'its own names'),
    ({'deletePages': [STOCK], 'claims': [{'id': 'ca2', 'page': STOCK}]}, 'stock.md is under `deletePages`'),
    ({'retracted': ['ca']}, 'ca: This can be claim_a1.* or claim_a2'), ({'confirmed': ['ca2'], 'claims': [{'statement': 'New.', 'page': STOCK}]}, 'needs `page`')])
def test_what_is_not_decided_or_not_clear_opens_no_run(wiki, given, said):
    written(wiki)
    wiki.box.commit(**{'shop.py': CHANGED})
    os.remove('old.py')
    with pytest.raises(SystemExit, match=said):
        wiki('update', '-', given=given)
    assert not os.path.exists('openwiki/.run.json')


def test_an_update_that_fails_changes_nothing_and_a_deleted_page_needs_no_decision(wiki):
    written(wiki)
    wiki.box.commit(**{'shop.py': CHANGED})
    wiki.box.write(STOCK, TEXT + 'Mine.\n')
    before = wiki.box.sh('git', 'status', '--short', '-uall')
    bad, good = ({'deletePages': [ORDERS], 'retracted': ['ca1'], 'claims': [{'page': STOCK, 'statement': 'No.', 'evidence': [where]}]} for where in ('no.py#L1', 'shop.py#L1'))
    with pytest.raises(SystemExit, match='no.py is not there'):
        wiki('update', '-', given=bad)
    assert (wiki.box.clone / STOCK).read_text() == TEXT + 'Mine.\n' and wiki.box.sh('git', 'status', '--short', '-uall') == before
    assert wiki('update', '-', given=good)['tool'] == 'finish'
    assert [plan['deletePages'] for plan in handed(wiki, 'submit_plan')] == [['/' + ORDERS]] * 2
    wiki('begin')
    with pytest.raises(SystemExit, match='A run is open'):
        wiki('update', '-', given=good)


def test_what_somebody_writes_while_an_update_fails_is_kept(wiki, capsys):
    written(wiki)
    files = {'AGENTS.md': 'Rules.\n', 'openwiki/index.md': 'old', **{'openwiki/%s.md' % name: '---\na: 1\n---\nOld.\n' for name in ('mine', 'gone')}}
    for path, text in files.items():
        wiki.box.write(path, text)
    before = {path: wk.content(path) for path in [*wk.files_in('openwiki'), 'AGENTS.md', 'CLAUDE.md']}
    wk.undo('openwiki', before)
    assert capsys.readouterr().err == ''
    new = {'openwiki/index.md': 'new', 'openwiki/.run.json': '{}', 'openwiki/sub/index.md': 'new', 'CLAUDE.md': 'New.\n',
           'openwiki/mine.md': '---\na: 2\n---\nOld.\n', 'AGENTS.md': 'Rules.\nOne more.\n'}
    for path, text in {**new, 'openwiki/more.md': 'New.\n'}.items():
        wiki.box.write(path, text)
    os.remove('openwiki/gone.md')
    wk.undo('openwiki', before)
    assert {path: wk.content(path) for path in {*before, *new}} == {**dict.fromkeys(new), **before} and wk.content('openwiki/more.md') == 'New.\n'
    aside = capsys.readouterr().err.split()[-1]
    assert {os.path.relpath(path, aside): wk.content(path) for path in wk.files_in(aside)} == new


def test_nothing_writes_any_more_when_an_update_that_was_stopped_is_put_back(wiki):
    written(wiki)
    wiki.box.commit(**{'shop.py': CHANGED, 'given.json': json.dumps({'confirmed': ['ca2'], 'retracted': ['cb1']})})
    before = {path: wk.content(path) for path in [*wk.files_in('openwiki'), 'AGENTS.md']}
    npx = wiki.box.tmp / 'bin/npx'
    npx.write_text('#!%s\n' % sys.executable + SERVER.replace("    if tool == 'submit_page':\n", """
    if tool == 'submit_page':
        import signal, time
        os.kill(os.getppid(), signal.SIGTERM)
        time.sleep(0.5)
        open(home + '/orders.md', 'w').write('late')
        a['long'] = 'x' * 200000
"""))
    npx.chmod(0o755)
    done = subprocess.run([sys.executable, wk.__file__, 'update', 'given.json'], capture_output=True, text=True, timeout=30)
    assert done.returncode == 143 and handed(wiki, 'submit_page') and {path: wk.content(path) for path in [*wk.files_in('openwiki'), 'AGENTS.md']} == before
    assert wk.content(done.stderr.split()[-1] + '/openwiki/orders.md') == 'late'


def test_a_correction_is_taken_in_while_the_code_is_as_it_was(wiki):
    written(wiki)
    with open('.git/info/exclude', 'a') as f:  # tells the stand-in that it finds nothing to do
        f.write('openwiki/quiet\n')
    assert wiki('update', '-', given={}) == {'status': 'noop'} and not os.path.exists('openwiki/.run.json')
    wiki('update', '-', given={'claims': [{'id': 'ca1', 'statement': 'It can be paid.'}]})
    assert handed(wiki, 'submit_page')[0]['claims'][0]['statement'] == 'It can be paid.'
    wiki.box.write(STOCK, TEXT + 'Mine.\n')
    wiki('update', '-', given={})
    assert [p['path'] for p in handed(wiki, 'submit_plan')[1]['pages']] == ['/' + STOCK]


def test_a_reader_gets_what_is_new_with_its_code_and_nothing_else(wiki):
    written(wiki)
    assert wiki('proof') == 'Nothing in the wiki is new since HEAD.\n'
    with pytest.raises(SystemExit, match='no commit HAED'):
        wiki('proof', 'HAED')
    wiki.box.write(ORDERS, (wiki.box.clone / ORDERS).read_text().replace('Old.', 'New.') + 'It can be paid.\n')
    path = 'openwiki/.claims/orders.json'
    claims = json.loads((wiki.box.clone / path).read_text())
    claims['claims'][0]['statement'] = 'It can be paid, once.'
    claims['claims'].append({'id': 'claim_c', 'statement': 'It can be sent.', 'evidence': [{'resource': 'repo://shop.py#L7-L8', 'version': version('shop.py', 7, 8)}]})
    wiki.box.write(path, json.dumps(claims))
    assert wiki('proof') == wk.PROOF + ('\n## openwiki/orders.md\ndescription: New.\nIt can be paid.\n- It can be paid, once. [shop.py#L1-L2]\n- It can be sent. [shop.py#L7-L8]\n'
                                        '\n## shop.py\n1 def pay(order):\n2     order.paid = True\n...\n7 def ship(order):\n8     order.sent = True\n')
    assert '# Engine' in wiki('proof', 'HEAD~1') and 'x is one.' in wiki('proof', 'HEAD~1')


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
    for args, said in ((['next'], 'No run is open'), (['due'], 'no wiki here yet'), (['begin', 'again'], 'init or update'), (['plan'], 'wiki.py begin'),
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
