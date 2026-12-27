"""Each test plants one fault in a healthy repository and expects the audit to name it, and nothing else."""
import copy
import datetime as dt

import pytest
from conftest import ROOT, load

audit = load('tools/audit.py')

NOW = dt.datetime(2026, 1, 31, tzinfo=dt.timezone.utc)
BASE = 'repos/acme/widgets'
HEALTHY = {
    BASE: {
        'description': 'Widgets', 'default_branch': 'main', 'private': False,
        'security_and_analysis': {'secret_scanning': {'status': 'enabled'},
                                  'secret_scanning_push_protection': {'status': 'enabled'}},
    },
    BASE + '/branches/main': {'name': 'main', 'protected': False},
    BASE + '/git/trees/main': {'tree': [{'path': p, 'type': 'blob'} for p in ('README.md', 'LICENSE')]},
    BASE + '/rules/branches/main': [{'type': 'deletion'}, {'type': 'non_fast_forward'}],
    BASE + '/private-vulnerability-reporting': {'enabled': True},
    BASE + '/actions/runs?branch=main&status=completed&per_page=100': {'workflow_runs': [
        {'workflow_id': 1, 'name': 'Checks', 'conclusion': 'failure', 'html_url': 'u3', 'event': 'pull_request'},  # a fork's main
        {'workflow_id': 1, 'name': 'Checks', 'conclusion': 'success', 'html_url': 'u2', 'event': 'push'},
        {'workflow_id': 1, 'name': 'Checks', 'conclusion': 'failure', 'html_url': 'u1', 'event': 'push'}]},
    BASE + '/pulls?state=open&sort=updated&direction=asc&per_page=100': [{'number': 7, 'updated_at': '2026-01-30T00:00:00Z'}],
}


def kinds(world):
    return [k for k, _ in audit.audit('acme/widgets', audit.DEFAULTS, world.get, NOW)]


@pytest.fixture
def world():
    return copy.deepcopy(HEALTHY)


def test_an_empty_repository_is_reported_once(world):
    del world[BASE + '/branches/main']
    assert kinds(world) == ['empty']


def test_another_default_branch_is_named_and_main_is_still_the_one_checked(world):
    world[BASE]['default_branch'] = 'topic'
    assert kinds(world) == ['default-branch']


def test_without_the_wanted_branch_the_default_one_is_checked(world):
    world[BASE]['default_branch'] = 'trunk'
    world[BASE + '/branches/trunk'] = {**world.pop(BASE + '/branches/main'), 'name': 'trunk'}
    assert kinds(world) == ['default-branch', 'file', 'file']


def test_a_branch_whose_name_has_signs_of_an_address(world):
    settings = {**audit.DEFAULTS, 'default_branch': 'fix/#1&2'}
    world[BASE]['default_branch'] = 'fix/#1&2'
    for path in [p for p in world if 'main' in p]:
        world[path.replace('main', 'fix/%231%262')] = world.pop(path)
    world[BASE + '/branches/fix/%231%262']['name'] = 'fix/#1&2'
    assert audit.audit('acme/widgets', settings, world.get, NOW) == []


def test_a_missing_licence_and_description(world):
    world[BASE]['description'] = None
    world[BASE + '/git/trees/main']['tree'].pop()
    assert kinds(world) == ['description', 'file']


def files(*names, kind='blob'):
    return {'tree': [{'path': n, 'type': kind} for n in names]}


@pytest.mark.parametrize('name', ['LICENSE', 'LICENSE-MIT', 'license.md', 'LICENCE.txt', 'COPYING', 'UNLICENSE'])
def test_any_licence_file_will_do(world, name):
    world[BASE + '/git/trees/main'] = files('README.md', name)
    assert kinds(world) == []


@pytest.mark.parametrize('tree', [files('NOTICE'), files('LICENSE', kind='tree'), files('MY-LICENSE')])
def test_what_is_no_licence_file(world, tree):
    world[BASE + '/git/trees/main']['tree'] = files('README.md')['tree'] + tree['tree']
    assert kinds(world) == ['file']


def test_a_private_repository_needs_no_licence_and_no_public_settings(world):
    world[BASE].update(private=True, security_and_analysis=None)
    world[BASE + '/private-vulnerability-reporting'] = None
    world[BASE + '/git/trees/main'] = files('README.md')
    assert kinds(world) == []
    world[BASE + '/git/trees/main'] = files('LICENSE')
    assert kinds(world) == ['file']


@pytest.mark.parametrize('private, lacks', [(False, ['LICENSE-MIT', 'LICENSE-APACHE']), (True, ['NOTICE'])])
def test_an_organization_can_name_its_own_files(world, private, lacks):
    settings = {**audit.DEFAULTS, 'public_files': ['LICENSE-MIT', 'LICENSE-APACHE'], 'private_files': ['NOTICE']}
    world[BASE]['private'] = private
    found = audit.audit('acme/widgets', settings, world.get, NOW)
    assert found == [('file', 'has no %s on main' % name) for name in lacks]


@pytest.mark.parametrize('rules, older, findings', [
    (None, None, 0), ([], None, 2), (['deletion'], None, 1), ([], (False, False), 0), ([], (True, False), 1), (['deletion'], (True, False), 0)])
def test_a_branch_that_can_be_deleted_or_force_pushed(world, rules, older, findings):
    world[BASE + '/rules/branches/main'] = rules and [{'type': rule} for rule in rules]
    world[BASE + '/branches/main']['protected'] = True
    if older:
        world[BASE + '/branches/main/protection'] = dict(zip(('allow_deletions', 'allow_force_pushes'), ({'enabled': x} for x in older)))
    assert kinds(world) == ['protection'] * findings


@pytest.mark.parametrize('key', ['secret_scanning', 'secret_scanning_push_protection'])
def test_a_security_setting_off(world, key):
    world[BASE]['security_and_analysis'][key]['status'] = 'disabled'
    assert kinds(world) == ['security']


def test_private_reporting_off(world):
    world[BASE + '/private-vulnerability-reporting']['enabled'] = False
    assert kinds(world) == ['security']


def test_settings_that_are_not_shown_are_not_called_off(world):
    del world[BASE]['security_and_analysis']
    assert [t for _, t in audit.audit('acme/widgets', audit.DEFAULTS, world.get, NOW)] == ['does not show its security settings to this account']


def test_the_latest_run_of_a_workflow_failing(world):
    world[BASE + '/actions/runs?branch=main&status=completed&per_page=100']['workflow_runs'].reverse()
    assert kinds(world) == ['ci']


def test_a_stale_pull_request(world):
    world[BASE + '/pulls?state=open&sort=updated&direction=asc&per_page=100'][0]['updated_at'] = '2026-01-01T00:00:00Z'
    assert kinds(world) == ['stale']


def test_a_repository_that_cannot_be_read_is_not_called_healthy(tmp_path, capsys):
    config = tmp_path / 'c.toml'
    config.write_text('repositories = ["acme/widgets"]')
    assert audit.main([str(config)], get=lambda path: None) == 2
    assert 'NOT READ acme/widgets' in capsys.readouterr().out


REPOSITORIES = 'repositories = ["acme/widgets"]\n'


@pytest.mark.parametrize('text', [
    REPOSITORIES + 'stale_day = 3', 'stale_days = 3', 'repositories = ', None, 'repositories = "acme/widgets"', 'repositories = [1]',
    REPOSITORIES + 'stale_days = "14"', REPOSITORIES + 'stale_days = true', REPOSITORIES + 'public_files = "README.md"',
    REPOSITORIES + 'default_branch = 1', REPOSITORIES + '# \udcff'])
def test_settings_that_cannot_be_used_are_no_finding(tmp_path, text, capsys):
    config = tmp_path / 'c.toml'
    if text:
        config.write_bytes(text.encode('utf-8', 'surrogateescape'))
    assert audit.main([str(config)], get=None) == audit.main([], get=None) == 2
    assert capsys.readouterr().err


def owner(*repositories, account='orgs/acme'):
    """What GitHub answers about an owner: pages of repositories, and then an empty one."""
    page = account + '/repos?per_page=100&page=%d'
    return {page % 1: [{'full_name': name, 'private': private} for name, private in repositories], page % 2: []}


@pytest.fixture
def run(tmp_path, monkeypatch, capsys, world):
    monkeypatch.delenv('GITHUB_ACTIONS', raising=False)

    def run(settings, answers, *more, **files):
        for name, text in {'c.toml': settings, **files}.items():
            (tmp_path / name).write_text(text)
        code = audit.main([str(tmp_path / 'c.toml'), *more], get={**world, **answers}.get)
        out = capsys.readouterr()
        return code, [line for line in out.out.splitlines() if not line.startswith('acme/widgets stale')], out.err
    return run


OWNER = 'owners = ["acme"]\nstale_days = 100000\n'
WIDGETS, VAULT = ('acme/widgets', False), ('acme/vault', True)


def test_a_repository_that_the_list_lacks_is_named(run):
    code, lines, _ = run(OWNER + REPOSITORIES, owner(WIDGETS, VAULT))
    assert code == 1 and lines[:2] == ['SEEN acme: 2 repositories, 1 of them private', 'acme/vault unlisted: is not in `repositories`']
    assert not any('unlisted' in line for line in run(OWNER + REPOSITORIES.replace('widgets', 'Widgets'), owner(WIDGETS))[1])  # capitals don't count
    assert run(OWNER + REPOSITORIES + 'leave_out = ["acme/V*"]', owner(WIDGETS, VAULT))[0] == 0


def test_without_a_list_all_that_the_owner_has_is_audited(run):
    code, lines, _ = run(OWNER, owner(WIDGETS))
    assert (code, lines[-1]) == (0, 'repositories: 1, findings: 0, not read: 0')


def test_all_pages_are_read(run):
    pages = {'orgs/acme/repos?per_page=100&page=%d' % n: [{'full_name': 'acme/r%d' % n, 'private': False}] for n in (1, 2, 3)}
    assert run(OWNER + REPOSITORIES, pages)[1][0] == 'SEEN acme: 3 repositories, 0 of them private'


def test_a_person_has_private_repositories_too(run):
    own = {'user/repos?affiliation=owner&per_page=100&page=1': [{'full_name': 'acme/vault', 'private': True}, {'full_name': 'zoe/x', 'private': True}]}
    assert run(OWNER + REPOSITORIES, {**owner(WIDGETS, account='users/acme'), **own})[1][0] == 'SEEN acme: 2 repositories, 1 of them private'


@pytest.mark.parametrize('text, names', [
    ('x = ["acme/widgets"]', True), (r're:\bacme/widgets\b', True), ('see ACME/Widgets.', True), ('acme/widgets-old', False), ('acme/widgets.js', False),
    ('my-acme/widgets', False), ('widgets', False), ('', False)])
def test_a_file_that_has_to_name_each_repository(run, text, names):
    code, lines, _ = run(OWNER + 'named_in = ["b.txt"]', owner(WIDGETS), **{'b.txt': text})
    assert (code, 'acme/widgets unnamed: is not in b.txt' in lines) == ((0, False) if names else (1, True))


def test_a_name_with_a_dot_stands_in_a_pattern():
    assert audit.named('acme/.github', r're:acme/\.github') and not audit.named('acme/.github', 'acme/xgithub')


@pytest.mark.parametrize('terms, stops', [('acme/vault', True), (r're:acme/v\w+', True), ('private:acme/vault\nother', False), ('# acme/vault\nother', False)])
def test_the_leak_guard_has_to_stop_the_name_of_a_private_repository(run, terms, stops):
    _, lines, _ = run(OWNER + REPOSITORIES + 'guarded_by = ["t.txt"]\nleave_out = ["none"]', owner(WIDGETS, VAULT), **{'t.txt': terms})
    assert ('acme/vault unguarded: is private, and t.txt does not stop its name' in lines) is not stops
    assert not any('acme/widgets unguarded' in line for line in lines)


@pytest.mark.parametrize('extra, answers', [('', {}), ('', owner(('zoe/x', True))), ('named_in = ["gone.txt"]', owner(WIDGETS)),
                                            ('guarded_by = ["gone.txt"]', owner(VAULT))])
def test_what_could_not_be_compared_is_not_called_complete(run, extra, answers):
    code, lines, _ = run(OWNER + REPOSITORIES + extra, answers)
    assert code == 2 and any(line.startswith('NOT READ') for line in lines)


@pytest.mark.parametrize('extra', ['named_in = ["c.toml"]', 'guarded_by = ["c.toml"]', 'leave_out = ["acme/*"]'])
def test_a_comparison_without_an_owner_is_not_left_out_silently(run, extra):
    assert run(REPOSITORIES + extra, {})[0] == 2


def test_the_repositories_can_be_handed_in(run, tmp_path):
    listing = tmp_path / 'all.txt'
    listing.write_text('acme/widgets public\n\nacme/vault internal\n')
    assert run(OWNER + REPOSITORIES, {}, '--all', str(listing))[1][:2] == [
        'SEEN acme: 2 repositories, 1 of them private', 'acme/vault unlisted: is not in `repositories`']
    for bad in ('acme/widgets', 'widgets public', 'acme/widgets secret'):
        listing.write_text(bad)
        assert run(OWNER + REPOSITORIES, {}, '--all', str(listing))[0] == 2
    assert run(REPOSITORIES, {}, '--all', str(listing))[0] == run(OWNER, {}, '--al', str(listing))[0] == run(OWNER, {}, '--all')[0] == 2


@pytest.mark.parametrize('private, code', [(True, 0), (False, 2), (None, 2)])
def test_a_public_workflow_never_prints_the_private_names(run, monkeypatch, private, code):
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.setenv('GITHUB_REPOSITORY', 'acme/ops')
    got, lines, _ = run(OWNER + 'leave_out = ["acme/vault"]', {**owner(WIDGETS, VAULT), 'repos/acme/ops': {'private': private}})
    assert got == code and (code == 0 or not lines)


def test_a_repository_that_moved(world):
    world[BASE]['full_name'] = 'acme/gadgets'
    assert audit.audit('acme/widgets', audit.DEFAULTS, world.get, NOW) == [('moved', 'is now acme/gadgets')]


def test_the_example_shows_every_setting_with_its_default():
    assert audit.load(ROOT + '/examples/audit.toml') == (['acme/widgets', 'acme/handbook'], audit.DEFAULTS)


def test_it_reads_through_gh_and_only_reads(box, tmp_path, capsys):
    for path, value in HEALTHY.items():
        box.answer(path, value)
    config = tmp_path / 'c.toml'
    config.write_text('repositories = ["acme/widgets"]\nstale_days = 100000')
    assert audit.main([str(config)]) == 0
    assert 'repositories: 1, findings: 0, not read: 0' in capsys.readouterr().out
    assert {tuple(c[:1]) + tuple(c[2:]) for c in box.log('calls.jsonl')} == {('api',)}
    box.answer(BASE + '/rules/branches/main', 'down')  # no answer is not the same as nothing there
    assert audit.main([str(config)]) == 2


def test_without_gh_nothing_is_called_healthy(tmp_path, monkeypatch, capsys):
    config = tmp_path / 'c.toml'
    config.write_text(REPOSITORIES)
    monkeypatch.setenv('PATH', str(tmp_path))
    assert audit.main([str(config)]) == 2
    assert 'NOT READ acme/widgets: gh does not start' in capsys.readouterr().out
