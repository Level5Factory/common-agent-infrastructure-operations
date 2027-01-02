"""tools/github_allowance.py with a stand-in for gh that also gives the headers, and clones of a repository made here."""
import datetime as dt
import json
import os
import sys

import pytest
from conftest import ROOT, load

allowance = load('tools/github_allowance.py')
NOW = dt.datetime(2030, 5, 14, 9, 30, tzinfo=dt.timezone.utc)
RESET = int(dt.datetime(2030, 5, 14, 10, 5, tzinfo=dt.timezone.utc).timestamp())
SHOP, SITE = 'repos/acme/shop', 'repos/acme/site'
# answers.json: {path: answer, or [exit text, {header: value}]}; counters.json: [[limit, remaining, reset], ...], used in turn
GH = '''#!%s
import json, os, sys
home, path = os.environ['FAKE_GH'], sys.argv[-1]
log = os.path.join(home, 'calls.jsonl')
n = len(open(log).readlines()) if os.path.exists(log) else 0
open(log, 'a').write(json.dumps(path) + '\\n')
counters = json.load(open(os.path.join(home, 'counters.json')))
answers = json.load(open(os.path.join(home, 'answers.json')))
got = answers.get(path, ['gh: Not Found (HTTP 404)', {}])
fails = isinstance(got, list) and len(got) == 2 and isinstance(got[1], dict)
head = {}
if counters:
    limit, left, reset = counters[n %% len(counters)]
    head = {'X-Ratelimit-Limit': limit, 'X-Ratelimit-Remaining': left, 'X-Ratelimit-Reset': reset, 'X-Ratelimit-Resource': 'core'}
    if path == 'rate_limit':
        got, fails = {'resources': {'core': {'limit': limit, 'remaining': left, 'reset': reset}}}, False
head.update(got[1] if fails else {})
sys.stdout.write('HTTP/2.0 200 OK\\r\\n' + ''.join('%%s: %%s\\r\\n' %% h for h in head.items()) + '\\r\\n' + json.dumps({} if fails else got))
sys.exit(got[0] if fails else 0)
''' % sys.executable


class Case:
    def __init__(self, box):
        self.box = box
        self.counters([5000, 4000, RESET])
        self.repository(SHOP, 100)
        self.repository(SITE, 50)

    def counters(self, *seen):
        (self.box.gh / 'counters.json').write_text(json.dumps(seen))

    def repository(self, path, mb, gb=1.0, private=True):
        self.box.answer(path, {'private': private})
        self.box.answer(path + '/actions/artifacts?per_page=100&page=1', {'artifacts': [
            {'size_in_bytes': mb * 10 ** 6, 'expired': False}, {'size_in_bytes': 10 ** 12, 'expired': True}]})
        self.box.answer(path + '/actions/cache/usage', {'active_caches_size_in_bytes': int(gb * 10 ** 9)})

    def settings(self, text, repositories='"acme/shop", "acme/site"'):
        self.box.write('.github/github-allowance.toml', 'repositories = [%s]\n%s' % (repositories, text))

    def calls(self):
        return self.box.log('calls.jsonl')


@pytest.fixture
def case(box):
    (box.tmp / 'bin' / 'gh').write_text(GH)
    return Case(box)


def run(capsys, *argv):
    code = allowance.main(list(argv), NOW)
    out = capsys.readouterr()
    return code, out.out.strip(), out.err


STORAGE = '[artifacts]\nlimit_mb = 500\n[caches]\nlimit_gb = 10\n'


def test_the_line_sums_the_storage_and_ends_with_the_level(case, capsys):
    case.settings(STORAGE)
    code, out, _ = run(capsys)
    assert code == 0 and '\n' not in out
    assert out == ('GitHub allowance at 2030-05-14 09:30 UTC: artifacts 150.00 of 500 MB; caches 1.00 of 10 GB in the fullest, acme/shop; '
                   'requests 1,000 of 5,000 used until 10:05 UTC. Each: artifacts enough, caches enough, requests enough. Level: enough')


def test_artifacts_come_page_by_page_and_those_of_a_public_repository_are_free(case, capsys):
    case.settings(STORAGE)
    case.box.answer(SHOP + '/actions/artifacts?per_page=100&page=1', {'artifacts': [{'size_in_bytes': 10 ** 6, 'expired': False}] * 100})
    case.box.answer(SHOP + '/actions/artifacts?per_page=100&page=2', {'artifacts': [{'size_in_bytes': 10 ** 6, 'expired': False}] * 5})
    case.repository(SITE, 9000, private=False)
    assert 'artifacts 105.00 of 500 MB' in run(capsys)[1]


@pytest.mark.parametrize('mb, level', [(324, 'enough'), (325, 'ration'), (424, 'ration'), (425, 'stop')])
def test_the_thresholds_at_their_edges(case, capsys, mb, level):
    case.settings(STORAGE)
    case.repository(SHOP, mb)  # and 50 in the other, of 500
    code, out, _ = run(capsys)
    assert out.endswith('Level: ' + level) and 'artifacts %s,' % level in out and code == (level != 'enough')


def test_full_caches_only_ration_unless_the_settings_say_more(case, capsys):
    case.repository(SHOP, 1, gb=12)
    case.settings(STORAGE)
    assert run(capsys)[1].endswith('Level: ration')
    case.settings(STORAGE + 'stop_at = 100\n')
    assert run(capsys)[1].endswith('Level: stop')


def test_a_repository_that_cannot_be_read_is_named_and_never_counts_as_enough(case, capsys):
    case.settings(STORAGE, '"acme/shop", "acme/gone"')
    code, out, _ = run(capsys)
    assert code == 1 and 'artifacts at least 100.00 of 500 MB' in out
    assert 'lower bounds: acme/gone (artifacts, caches: HTTP 404).' in out
    assert out.endswith('Each: artifacts unknown, caches unknown, requests enough. Level: ration')


def test_an_answer_in_another_form_is_not_read_as_nothing(case, capsys):
    case.settings(STORAGE)
    case.box.answer(SHOP + '/actions/cache/usage', {'size': 1})
    out = run(capsys)[1]
    assert 'acme/shop (caches: the answer has another form than expected)' in out and out.endswith('Level: ration')


def test_the_counter_with_the_least_left_decides(case, capsys):
    case.settings('')
    case.counters([5000, 4000, RESET], [5000, 1400, RESET + 600], [5000, 4100, RESET + 1])
    out = run(capsys)[1]
    assert 'requests 3,600 of 5,000 used until 10:15 UTC and 1,000 of 5,000 used until 10:05 UTC' in out
    assert out.endswith('Each: requests ration. Level: ration')
    case.counters([5000, 500, RESET])
    assert run(capsys)[1].endswith('Level: stop')


def test_no_counter_is_not_enough(case, capsys):
    case.settings('')
    case.counters()
    out = run(capsys)[1]
    assert 'requests not known' in out and out.endswith('Level: ration')


@pytest.mark.parametrize('text, headers, until', [
    ('gh: You have exceeded a secondary rate limit (HTTP 403)', {'Retry-After': 90}, 'for 90 seconds'),
    ('gh: API rate limit exceeded (HTTP 403)', {'X-Ratelimit-Remaining': 0}, 'before 10:05 UTC'),
    ('gh: slow down (HTTP 429)', {}, 'for a minute at least')])
def test_a_request_refused_for_a_limit_means_stop_and_no_other_is_made(case, capsys, text, headers, until):
    case.settings(STORAGE)
    case.box.answer(SHOP + '/actions/cache/usage', [text, headers])
    out = run(capsys)[1]
    assert case.calls()[-1] == SHOP + '/actions/cache/usage'
    assert 'make none %s.' % until in out and '%d more were not made' % (1 + allowance.LOOKS) in out
    assert 'acme/shop (caches: refused for a limit); acme/site (artifacts, caches: not asked after the refusal)' in out
    assert out.endswith('requests stop. Level: stop')


def test_a_closed_door_is_not_a_limit(case, capsys):
    case.settings(STORAGE)
    case.box.answer(SHOP, ['gh: Resource not accessible (HTTP 403)', {}])
    out = run(capsys)[1]
    assert 'acme/shop (artifacts, caches: HTTP 403)' in out and out.endswith('Level: ration')


def pointer(letter, size):
    return 'version https://git-lfs.github.com/spec/v1\noid sha256:%s\nsize %d\n' % (letter * 64, size)


def test_lfs_counts_what_the_remote_has_from_all_history(case, capsys):
    box = case.box
    box.commit(**{'a.bin': pointer('a', 2 ** 30), 'copy.bin': pointer('a', 2 ** 30), 'note.md': 'version 1\n'})
    box.commit(**{'a.bin': pointer('b', 2 ** 29)})
    box.push()
    box.commit(**{'a.bin': pointer('c', 2 ** 40)})  # not pushed
    case.settings('[lfs]\nlimit_gib = 10\n', '"acme/shop"')
    out = run(capsys)[1]
    assert 'LFS at least 0.00 of 10 GiB' in out and 'acme/shop (LFS: no clone here)' in out and out.endswith('Level: ration')
    # git keeps the real address for fetching; only the name at its end counts here
    box.sh('git', 'remote', 'set-url', 'origin', 'https://example.com/Acme/shop.git')
    out = run(capsys)[1]
    assert 'LFS at least 1.50 of 10 GiB' in out and out.endswith('Level: enough')


def test_a_shallow_clone_does_not_count_as_read(case, capsys):
    box = case.box
    box.commit(**{'a.bin': pointer('a', 5)})
    box.commit()
    box.push()
    box.sh('git', 'clone', '-q', '--depth=1', 'file://%s' % box.remote, str(box.tmp / 'part'))
    box.sh('git', 'remote', 'set-url', 'origin', 'git@example.com:acme/shop.git', cwd=box.tmp / 'part')
    case.settings('[lfs]\nlimit_gib = 10\n', '"acme/shop"')
    out = run(capsys)[1]
    assert 'acme/shop (LFS: the clone is shallow)' in out and out.endswith('Level: ration')


def actions(case, limit):
    case.settings('budgets = "budgets.toml"\n', '"acme/shop"')
    case.box.write('budgets.toml', '[[budget]]\nname = "Actions"\nsource = "github-actions"\nlimit = %g\n'
                                   '[[budget]]\nname = "Reviews"\nsource = "reviews"\n' % limit)
    case.box.answer(SHOP + '/actions/runs?per_page=100&page=1', {'workflow_runs': [
        {'id': 7, 'name': 'checks', 'path': 'checks.yml', 'event': 'push', 'status': 'completed', 'conclusion': 'success',
         'created_at': '2030-05-02T00:00:00Z'}]})
    case.box.answer(SHOP + '/actions/runs/7/jobs?filter=all&per_page=100&page=1', {'jobs': [
        {'runner_name': 'r', 'labels': ['ubuntu-latest'], 'started_at': '2030-05-02T00:00:00Z', 'completed_at': '2030-05-02T01:00:00Z'}]})


@pytest.mark.parametrize('limit, level', [(12, 'enough'), (0.6, 'ration'), (0.3, 'stop')])
def test_actions_are_judged_by_their_budget(case, capsys, limit, level):
    actions(case, limit)
    out = run(capsys)[1]
    assert 'Actions about $0.36 of ' in out and 'Each: Actions %s, requests enough.' % level in out and out.endswith('Level: ' + level)
    assert 'Reviews' not in out
    assert allowance.budget.github.__name__ == 'github'  # the door is given back


def test_a_budget_that_could_not_be_read_in_full_is_not_enough(case, capsys):
    actions(case, 12)
    case.box.answer(SHOP + '/actions/runs/7/jobs?filter=all&per_page=100&page=1', ['gh: no (HTTP 500)', {}])
    out = run(capsys)[1]
    assert 'Actions at least ' in out and 'Actions unknown' in out and out.endswith('Level: ration')
    case.box.answer(SHOP + '/actions/runs/7/jobs?filter=all&per_page=100&page=1', ['gh: API rate limit exceeded (HTTP 403)', {}])
    assert run(capsys)[1].endswith('Level: stop')


def test_details_show_each_repository_also_without_a_limit(case, capsys):
    case.repository(SITE, 50, private=False)
    case.settings('')
    out = run(capsys, '--details')[1]
    assert '| acme/shop | 100.0 MB | 1000.0 MB | not read |' in out and '| acme/site | free, as it is public | 1000.0 MB |' in out
    assert 'artifacts no limit, caches no limit, LFS no limit, requests enough. Level: enough' in out


@pytest.mark.parametrize('text, why', [
    ('colour = 1\n', 'colour is not a setting'), ('budgets = 3\n', 'budgets must be'), ('clones = []\n', 'clones must be a list'),
    ('[artifacts]\nlimit = 5\n', 'artifacts.limit is not a setting'), ('[lfs]\nlimit_gib = "10"\n', 'lfs.limit_gib'),
    ('[lfs]\nlimit_gib = true\n', 'lfs.limit_gib'), ('[caches]\nration_at = 0\n', 'caches.ration_at'),
    ('[requests]\nration_at = 95\n', 'ration_at must not be above stop_at'), ('requests = 5\n', 'requests must be a table'),
    ('budgets = "missing.toml"\n', 'missing.toml')])
def test_settings_that_cannot_be_used_are_refused(case, capsys, text, why):
    case.settings(text)
    code, out, err = run(capsys)
    assert (code, out) == (2, '') and why in err


def test_no_repository_and_no_file_are_refused(case, capsys):
    assert run(capsys)[0] == 2
    case.settings('', '')
    assert 'repositories must be a list' in run(capsys)[2]
    case.settings('', '"shop"')
    assert run(capsys)[0] == 2


def test_it_does_not_run_in_a_workflow_of_a_public_repository(case, capsys, monkeypatch):
    case.settings('')
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.setenv('GITHUB_REPOSITORY', 'acme/shop')
    code, out, err = run(capsys)
    assert (code, out) == (2, '') and 'private' in err


def test_the_example_can_be_used(case):
    got = allowance.settings(os.path.join(ROOT, 'examples', 'github-allowance.toml'))
    assert got['repositories'] == ['your-org/app', 'your-org/library']
