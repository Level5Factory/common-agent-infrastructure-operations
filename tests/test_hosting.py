import json
import re
import subprocess

import pytest
from conftest import ROOT, hosting, load

land = load('tools/land.py')
# A code host that nobody knows, with words of its own.  It has no workflows, no checks and no permissions: only changes, notes and scans
ACME = '''
import re
import hosting

NAME = 'Acme Forge'
LINK = r'forge\\.example/([\\w.-]+/[\\w.-]+)/changes/(\\d+)\\b'
shop = {'notes': [], 'done': None}


def here(address):
    return 'forge.example' in address


def ask(path, method, fields):
    path = path.partition('?')[0].removeprefix('repos/acme/shop')
    if path == '':
        return {'full_name': 'acme/shop', 'private': True, 'default_branch': 'main', 'allow_squash_merge': True}
    if path in ('/pulls/5', '/issues/5'):
        return {'number': 5, 'title': shop['name'], 'body': shop['text'], 'state': 'closed' if shop['done'] else 'open', 'draft': False, 'mergeable': True,
                'merged_at': shop['done'], 'head': {'sha': shop['tip'], 'repo': {'full_name': 'acme/shop'}}, 'base': {'ref': 'main'}, 'labels': [],
                'additions': 1, 'deletions': 1}
    if path == '/pulls/5/files':
        return [{'filename': 'a.txt'}]
    if path == '/pulls/5/reviews' and fields:
        shop['notes'].append((fields['commit_id'], fields['body']))
        return {}
    if path == '/pulls/5/reviews':
        return [{'user': {'login': 'ann'}, 'state': 'COMMENTED', 'body': body, 'commit_id': commit, 'submitted_at': '2030-01-01T00:00:00Z',
                 'html_url': 'https://forge.example/notes/%d' % i} for i, (commit, body) in enumerate(shop['notes'])]
    if path == '/pulls/5/merge':
        if fields['sha'] != shop['tip']:
            raise hosting.Failed('The change is at another commit now.')
        shop['done'] = fields['merge_method']
        return {'sha': 'f' * 40}
    if path == '/commits':
        return []
    if re.fullmatch(r'/commits/\\w+/status', path):
        return {'statuses': [{'context': 'scan', 'state': shop['scan']}]}
    if path.startswith('/compare/'):
        return {'base_commit': {'sha': shop['base']}, 'merge_base_commit': {'sha': shop['base']}}
    if path == '/collaborators/ann/permission':
        return {'permission': 'write'}
    raise hosting.Nothing('That is not in Acme Forge.')
'''


@pytest.fixture
def forge(box, monkeypatch, capsys):
    """A change on that host, whose scan has passed.  Call it with the arguments of land.py; it returns what that printed."""
    (box.tmp / 'hosts').mkdir()
    (box.tmp / 'hosts' / 'acme.py').write_text(ACME)
    monkeypatch.setattr(hosting, 'HERE', str(box.tmp / 'hosts'))
    monkeypatch.delenv('CODE_HOST')
    hosting.say.cache_clear()
    box.sh('git', 'config', 'remote.origin.url', 'https://forge.example/acme/shop.git')
    box.sh('git', 'config', 'url.%s.insteadOf' % box.remote, 'https://forge.example/acme/shop.git')
    base = box.commit('base', **{'AGENTS.md': 'Be kind.\n', 'a.txt': 'one\n'})
    box.push('main')
    box.sh('git', 'checkout', '-q', '-b', 'topic')
    tip = box.commit('change', **{'a.txt': 'two\n'})
    box.push('topic')

    def run(*args, fails=False):
        assert land.main([*args, '--wait', '0']) == (1 if fails else 0)
        return capsys.readouterr()
    run.shop = hosting.host().shop
    run.shop.update(name='Greet', text='It greets.', tip=tip, base=base, scan='success')
    return run


def reviewed(forge, verdict='approve'):
    said = forge('start', '5')
    path = said.out.split()[-1]
    with open(path, 'w') as f:
        json.dump({'verdict': verdict, 'summary': 'It greets twice.', 'findings': [], 'not_checked': []}, f)
    return path, said


def test_a_change_on_another_host_is_reviewed_and_merged(forge):
    path, said = reviewed(forge)
    assert 'Acme Forge has nothing for repos/acme/shop/actions/runs, so this goes on without it.' in said.err  # it says what it leaves out
    assert 'Merged as ffff' in forge('finish', '5', path).out and forge.shop['done'] == 'squash'


@pytest.mark.parametrize('now, why', [({'scan': 'failure'}, 'These checks did not pass: status:scan'), ({'tip': 'e' * 40}, ''), ({'text': 'It sings.'}, 'changed after the review')])
def test_no_fallback_merges_what_was_not_reviewed_or_has_not_passed(forge, now, why):
    path, _ = reviewed(forge)
    forge.shop.update(now)
    assert why in forge('finish', '5', path, fails=True).err and not forge.shop['done']


def test_a_tool_stops_where_it_cannot_do_without(forge):
    with pytest.raises(hosting.Failed, match='Acme Forge has nothing for repos/acme/shop/issues, and this cannot do without it'):
        hosting.ask('repos/acme/shop/issues', title='Greet')


def test_a_host_that_nothing_names_stops_it(box, monkeypatch):
    for name, why in (('nobody', 'CODE_HOST names `nobody`'), ('', 'Name your code host in the environment variable CODE_HOST')):
        monkeypatch.setenv('CODE_HOST', name)
        with pytest.raises(hosting.Failed, match=why + '.*There is a part for: github'):
            hosting.ask('repos/example/project')


@pytest.mark.parametrize('said, missing', [('Not Found (HTTP 404)', True), ('This issue was deleted (HTTP 410)', True), ('No commit found for SHA: 1234567 (HTTP 422)', True),
                                           ('Validation Failed (HTTP 422)', False), ('Server Error (HTTP 502)', False), ('', False), ('Too ' + 'much ' * 200, False)])
def test_no_answer_from_github_is_not_the_same_as_nothing_there(monkeypatch, said, missing):
    monkeypatch.setattr(subprocess, 'run', lambda command, **_: subprocess.CompletedProcess(command, 1, '', said and 'gh: ' + said))
    with pytest.raises(hosting.Failed) as why:
        hosting.load(ROOT + '/hosts/github.py').gh('api', 'x')
    assert isinstance(why.value, hosting.Missing) is missing and said.strip() in str(why.value)  # all of it, because the leak guard searches it before it is cut


@pytest.mark.parametrize('fault, tries', [('Server Error (HTTP 502)', 3), ('error connecting to api.github.com', 3), ('Not Found (HTTP 404)', 1), ('API rate limit exceeded (HTTP 403)', 1)])
def test_github_is_asked_again_only_after_a_fault_that_passes(monkeypatch, fault, tries):
    github, asked, waited = hosting.load(ROOT + '/hosts/github.py'), [], []
    monkeypatch.setattr(github.time, 'sleep', waited.append)
    monkeypatch.setattr(subprocess, 'run', lambda command, **_: asked.append(command) or subprocess.CompletedProcess(command, 1, '', 'gh: ' + fault))
    with pytest.raises(hosting.Failed, match=re.escape(fault)):
        github.ask('repos/example/project', None, {})
    assert len(asked) == tries and waited == [2, 8][:tries - 1]
    asked.clear()
    for method, fields in (('DELETE', {}), (None, {'body': 'Hello'})):  # GitHub may have done it all the same
        with pytest.raises(hosting.Failed):
            github.ask('repos/example/project/issues/1/comments', method, fields)
    assert len(asked) == 2


def test_an_answer_after_a_fault_is_as_good_as_any(monkeypatch):
    github, said = hosting.load(ROOT + '/hosts/github.py'), [(1, '', 'gh: Bad Gateway (HTTP 502)'), (0, '{"id": 7}', '')]
    monkeypatch.setattr(github.time, 'sleep', lambda seconds: None)
    monkeypatch.setattr(subprocess, 'run', lambda command, **_: subprocess.CompletedProcess(command, *said.pop(0)))
    assert github.ask('repos/example/project', None, {}) == {'id': 7}


@pytest.mark.parametrize('address, known', [
    ('https://github.com/acme/shop.git', True), ('git@github.com:acme/shop.git', True), ('ssh://git@ssh.github.com:443/acme/shop', True),
    ('https://ann:x@GitHub.com/acme/shop', True), ('https://forge.example/github.com/shop', False), ('https://github.com.example/a/b', False), ('', False)])
def test_github_knows_its_addresses(monkeypatch, address, known):
    monkeypatch.delenv('GITHUB_ACTIONS', raising=False)
    monkeypatch.delenv('GH_HOST', raising=False)
    github = hosting.load(ROOT + '/hosts/github.py')
    assert github.here(address) is known
    monkeypatch.setenv('GH_HOST', 'forge.example')
    assert github.here('https://forge.example/a/b')
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    assert github.here('')  # a workflow need not have a clone
