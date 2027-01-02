"""What GitHub would answer is in a dictionary here, and the repository that git fetches from is a folder."""
import json
import re

import hosting
import pytest
from conftest import load

published = load('tools/published.py')
BASE = 'repos/acme/shop'
NOW = {'': {'description': 'A shop', 'homepage': '', 'topics': ['shop'], 'has_wiki': False}, '/labels': [], '/milestones?state=all': [], '/issues?state=all': [],
       '/pulls?state=all': [], '/issues/comments': [], '/pulls/comments': [], '/comments': [], '/releases': []}
PAST = {'/activity?per_page=100': [], '/actions/runs': {'workflow_runs': []}, '/actions/artifacts': {'artifacts': []}}


@pytest.fixture
def world(box, monkeypatch):
    """The answers of GitHub by their path, which a test changes: a list in pages, bytes as they are, or an error."""
    answers = {**NOW, **PAST}

    def gh(api, *options):
        path = options[-1].removeprefix(BASE)
        got = answers.get(path)
        if got is None:
            path, _, page = re.sub('[?&]per_page=100&page=', '#', path).partition('#')
            got = answers.get(path, hosting.Missing('HTTP 404 for ' + path))
            cut = slice(100 * (int(page or 1) - 1), 100 * int(page or 1))
            got = got[cut] if isinstance(got, list) else {k: v[cut] for k, v in got.items()} if isinstance(got, dict) and page else got
        if isinstance(got, Exception):
            raise got
        head = 'HTTP/2.0 200 OK\nLink: <https://x/?a=1&before=Y1>; rel="prev"%s\n\n' % (
            ', <https://x/?per_page=100&after=Y3>; rel="next"' if path + '&after=Y3' in answers else '') if '-i' in options else ''
        return head + (got.decode('utf-8', 'surrogateescape') if isinstance(got, bytes) else json.dumps(got))

    monkeypatch.setattr(hosting.found('github', ''), 'gh', gh)
    (box.tmp / 'terms.txt').write_text('# private\nBlue Heron\n')
    monkeypatch.setenv('LEAKS_LISTS', str(box.tmp / 'terms.txt'))
    for address, folder in (('shop.git', box.remote), ('shop.wiki.git', box.tmp / 'wiki.git')):
        box.sh('git', 'config', '--global', 'url.%s.insteadOf' % folder, 'https://github.com/acme/' + address)
    box.sh('git', 'config', 'uploadpack.allowAnySHA1InWant', 'true', cwd=box.remote)
    box.commit('start', **{'a.txt': 'one\n'})
    box.push()
    return answers


@pytest.fixture
def said(capsys):
    def run(*args):
        capsys.readouterr()
        code = published.main(['acme/shop', *args])
        got = capsys.readouterr()
        assert 'heron' not in (got.out + got.err).lower()
        return code, got.out.splitlines(), got.err

    return run


def test_a_clean_repository_passes(world, said):
    assert said() == (0, [], '') and said('--past') == (0, [], '')


def test_everything_that_people_see_is_read(world, said):
    url = 'https://github.com/acme/shop/'
    world[''] = {'description': 'by blue heron', 'homepage': 'https://blue-heron.example', 'topics': ['shop', 'blue-heron'], 'has_wiki': False}
    world['/labels'] = [{'name': 'bug', 'description': None}, {'name': 'x', 'description': 'for Blue Heron'}]
    world['/milestones?state=all'] = [{'id': 1, 'html_url': url + 'milestone/1', 'title': 'BlueHeron'}]
    world['/issues?state=all'] = [
        {'number': 1, 'title': 'Blue Heron', 'body': None, 'labels': []}, {'number': 2, 'title': 'x', 'body': 'one\r\nBlue\r\nHeron', 'labels': [], 'pull_request': {'url': 'x'}},
        {'number': 3, 'title': 'x', 'body': 'x', 'labels': [{'name': 'bug'}, {'name': 'blue_heron'}]}]
    world['/pulls?state=all'] = [{'number': 2, 'head': {'ref': 'fix/blue-heron'}}]
    world['/pulls/2/reviews'] = [{'id': 5, 'html_url': url + 'pull/2#r5', 'body': 'a blue heron'}]
    world['/issues/comments'] = [{'id': 6, 'html_url': url + 'issues/1#c6', 'body': 'blue heron'}]
    world['/pulls/comments'] = [{'id': 7, 'html_url': url + 'pull/2#d7', 'body': 'blue heron'}]
    world['/comments'] = [{'id': 8, 'html_url': url + 'commit/1#c8', 'body': 'blue heron'}]
    world['/releases'] = [{'id': 9, 'html_url': url + 'releases/tag/blue-heron-1', 'tag_name': 'blue-heron-1', 'name': 'One', 'body': 'x',
                           'assets': [{'name': 'blueheron.zip', 'label': None}]}]
    code, out, err = said()
    assert code == 1 and '15 found' in err
    assert [line.removesuffix(': list 1, line 2') for line in out] == [
        'the description of the repository:1', 'the homepage of the repository:1', 'the topics of the repository:2', 'a label of the repository:2',
        'milestone %smilestone/1:1' % url, 'issue #1, title:1', 'pull request #2, description:2', 'issue #3, labels:2', 'pull request #2, name of its branch:1',
        'review %spull/2#r5:1' % url, 'comment on an issue or pull request %sissues/1#c6:1' % url, 'comment on a line %spull/2#d7:1' % url,
        'comment on a commit %scommit/1#c8:1' % url, 'release 9, tag and title:1', 'release 9, name of a file:1']


def test_each_page_is_read_until_a_short_one(world, said):
    world['/issues/comments'] = [{'id': n, 'body': 'fine'} for n in range(200)] + [{'id': 200, 'body': 'blue heron'}]
    assert said()[1] == ['comment on an issue or pull request 200:1: list 1, line 2']


def test_what_is_missing_is_not_clean_and_the_rest_is_still_read(world, said):
    world['/labels'] = hosting.Missing('HTTP 404')
    code, out, err = said()
    assert (code, out) == (2, []) and 'not checked: the labels: HTTP 404' in err
    world['/releases'] = [{'id': 9, 'body': 'blue heron'}]
    code, out, err = said()
    assert code == 1 and len(out) == 1 and 'not checked: the labels' in err


@pytest.mark.parametrize('fault', [hosting.Failed('HTTP 403: rate limit'), {'message': 'about blue heron'}, b'<html>', [{'nothing': 1}]])
def test_a_refusal_or_a_strange_answer_stops_and_is_not_clean(world, said, fault):
    world['/issues?state=all'] = fault
    code, out, err = said()
    assert (code, out) == (2, []) and 'it stopped here' in err


def test_without_a_list_or_a_name_nothing_is_checked(world, said, monkeypatch, box):
    monkeypatch.delenv('LEAKS_LISTS')
    assert said()[0] == 2
    (box.tmp / 'terms.txt').write_text('Blue Heron\nprivate:acme/shop\n')
    code, out, err = said('--list', str(box.tmp / 'terms.txt'))
    assert (code, out) == (0, []) and 'nothing to look for' in err
    for name in ('shop', 'acme/..', 'https://github.com/acme/shop', 'acme/shop/issues'):
        with pytest.raises(SystemExit) as stop:
            published.main([name])
        assert stop.value.code == 2


def test_the_wiki_is_read_with_its_history(box, world, said):
    world[''] = {'has_wiki': True}
    box.sh('git', 'init', '-q', '--bare', str(box.tmp / 'wiki.git'))
    box.commit('a page', **{'Home.md': 'x\na blue heron\n'})
    box.commit('and without it', **{'Home.md': 'x\n'})
    box.sh('git', 'push', '-q', str(box.tmp / 'wiki.git'), 'HEAD:refs/heads/master')
    code, out, _ = said()
    assert code == 1 and len(out) == 1 and re.fullmatch('the wiki, Home.md:2 in commit .{12}: list 1, line 2', out[0])


def test_a_wiki_that_git_does_not_find_has_no_page_only_if_git_may_read_the_code(box, world, said, monkeypatch):
    world[''] = {'has_wiki': True}
    monkeypatch.setattr(published.Published, 'fetch', lambda *_: "fatal: repository 'x' not found")
    assert said()[0] == 0
    box.remote.rename(box.tmp / 'gone')
    code, _, err = said()
    assert code == 2 and 'not checked: the wiki' in err


def test_commits_that_no_branch_holds_any_more_are_read(box, world, said):
    main = box.sh('git', 'rev-parse', 'HEAD')
    shas = []
    for what in ('replaced', 'deleted', 'fork'):
        shas.append(box.commit(what + ' blue heron'))
        box.sh('git', 'push', '-q', 'origin', 'HEAD:refs/heads/tmp' if what != 'fork' else 'HEAD:refs/pull/4/head')
        box.sh('git', 'push', '-q', 'origin', ':refs/heads/tmp') if what != 'fork' else None
        box.sh('git', 'reset', '-q', '--hard', main)
    world['/activity?per_page=100'] = [{'before': '0' * 40, 'after': main, 'ref': 'refs/heads/main'}, {'before': shas[0], 'after': main, 'ref': 'refs/heads/main'}]
    world['/activity?per_page=100&after=Y3'] = [{'before': shas[1], 'after': '0' * 40, 'ref': 'refs/heads/blue-heron'}]
    code, out, err = said('--past')
    assert code == 1 and 'not checked' not in err
    assert out[0] == 'the name of a branch that stands or stood at %s: list 1, line 2' % shas[1][:12]
    assert sorted(out[1:]) == sorted('commit %s, its message or who made it: list 1, line 2' % sha[:12] for sha in shas)
    # one that is gone for good is not clean, and hides none of the others
    world['/activity?per_page=100&after=Y3'].append({'before': 'a' * 40, 'after': main, 'ref': 'refs/heads/b'})
    code, again, err = said('--past')
    assert code == 1 and sorted(again) == sorted(out) and 'not checked: commit aaaaaaaaaaaa' in err


def test_commits_that_cannot_be_fetched_are_not_clean(box, world, said):
    box.remote.rename(box.tmp / 'gone')
    code, out, err = said('--past')
    assert (code, out) == (2, []) and 'not checked: the commits of branches and pull requests' in err


def test_runs_logs_and_artifacts(world, said):
    url = 'https://github.com/acme/shop/actions/runs/7'
    world['/actions/runs'] = {'workflow_runs': [{'id': 7, 'html_url': url, 'name': 'check', 'display_title': 'The Blue Heron', 'head_branch': 'b'}]}
    world['/actions/runs/7/jobs?filter=all'] = {'jobs': [{'id': n, 'name': 'test', 'conclusion': c, 'steps': s}
                                                          for n, c, s in ((1, 'success', []), (2, 'success', []), (3, 'cancelled', [{'name': 'x'}]), (4, 'skipped', []), (5, 'cancelled', []))]}
    world['/actions/jobs/1/logs'] = '\ufeffone\n/home/blue-\xff-blue-heron\n'.encode() + b'\xff'
    world['/actions/jobs/2/logs'] = hosting.Missing('HTTP 410')  # deleted after its time
    world['/actions/artifacts'] = {'artifacts': [{'id': 1, 'name': 'old', 'expired': True}]}
    code, out, err = said('--past')
    assert code == 1 and out == ['run %s:2: list 1, line 2' % url, 'the log of job 1:2: list 1, line 2']
    assert 'not checked: the log of job 3: HTTP 404' in err and err.count('not checked') == 1
    world['/actions/runs'] = {'workflow_runs': []}
    world['/actions/artifacts'] = {'artifacts': [{'id': 2, 'name': 'report', 'expired': False, 'workflow_run': {'id': 7}}]}
    code, out, err = said('--past')
    assert (code, out) == (2, []) and 'not checked: artifact 2 of run 7' in err


@pytest.mark.parametrize('line', ['\x1b[36;1mblue-heron --build\x1b[0m', '\x1b[1mBlueHeron\x1b[0m', 'Blue \x1b[1mHeron\x1b[0m', 'Blue\u200b Heron', '\x1b(B\x1b[mblue-heron',
                                  '\x1b]8;;https://x.example/blue-heron\x1b\\here\x1b]8;;\x1b\\'])
def test_colours_and_signs_without_width_hide_nothing(world, said, line):
    world['/actions/runs'] = {'workflow_runs': [{'id': 7, 'html_url': 'u', 'name': 'check', 'display_title': 't', 'head_branch': 'b'}]}
    world['/actions/runs/7/jobs?filter=all'] = {'jobs': [{'id': 1, 'name': 'test', 'conclusion': 'success', 'steps': []}]}
    world['/actions/jobs/1/logs'] = ('one\n%s\n' % line).encode()
    code, out, _ = said('--past')
    assert code == 1 and out == ['the log of job 1:2: list 1, line 2']


def test_the_environment_is_as_before(world, said, monkeypatch):
    monkeypatch.setenv('GIT_WORK_TREE', '/nowhere')
    said('--past')
    assert published.os.environ['GIT_WORK_TREE'] == '/nowhere' and 'GIT_DIR' not in published.os.environ
