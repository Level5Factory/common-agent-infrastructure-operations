import datetime
import http.server
import json
import threading
import urllib.parse

import pytest
from conftest import ROOT, load

budget = load('actions/budget/budget.py')
NOW = datetime.datetime(2030, 5, 21, tzinfo=datetime.timezone.utc)  # 20 of the 31 days of May are over
HUB = '[[budget]]\nname = "Actions"\nsource = "github-actions"\nowner = "example"\nlimit = 12.0\n'
API = '[[budget]]\nname = "Claude"\nsource = "claude-api"\nlimit = 100\nrenews_on = 11\nworkspaces = ["w1"]\n'
BILL = 'organizations/example/settings/billing/usage?year=2030&month=5'


def item(repo, dollars, product='Actions', unit='Minutes'):
    return {'product': product, 'unitType': unit, 'grossAmount': dollars, 'repositoryName': repo}


@pytest.fixture
def run(box, monkeypatch, capsys):
    for name in ('GITHUB_ACTIONS', 'GITHUB_STEP_SUMMARY', 'ANTHROPIC_ADMIN_KEY'):
        monkeypatch.delenv(name, raising=False)

    def go(text, now=NOW):
        box.write('.github/budgets.toml', text)
        code = budget.main([], now)
        out, err = capsys.readouterr()
        return code, [[c.strip() for c in ln.strip('|').split('|')] for ln in out.splitlines()[2:]], err
    return go


@pytest.mark.parametrize('day, today, begins, ends', [
    (1, (2030, 5, 21), (5, 1), (6, 1)), (11, (2030, 5, 10), (4, 11), (5, 11)), (11, (2030, 5, 11), (5, 11), (6, 11)),
    (31, (2030, 3, 5), (2, 28), (3, 31)), (11, (2030, 1, 2), (12, 11), (1, 11)), (1, (2030, 12, 2), (12, 1), (1, 1))])
def test_the_period(day, today, begins, ends):
    start, end = budget.period(datetime.datetime(*today, tzinfo=datetime.timezone.utc), day)
    assert ((start.month, start.day), (end.month, end.day)) == (begins, ends) and start < end


def test_only_the_minutes_of_private_repositories_count(box, run):
    box.answer(BILL, {'usageItems': [item('example/app', 2), item('app', 1), item('open', 50), item('gone', 0.5),
                                     item('app', 9, unit='GigabyteHours'), item('app', 9, product='Copilot')]})
    box.answer('repos/example/app', {'private': True})
    box.answer('repos/example/open', {'private': False})
    code, rows, _ = run(HUB)
    assert rows == [['Actions', '$3.50 of $12.00 (29%)', '$5.42', '2030-06-01', 'fine', 'app $3.00, gone $0.50']] and code == 0


@pytest.mark.parametrize('used, state', [(7.7, 'fine'), (7.8, 'slow down'), (9.7, 'slow down'), (12, 'used up')])
def test_the_state(box, run, used, state):
    box.answer(BILL, {'usageItems': [item('app', used)]})
    code, rows, _ = run(HUB)
    assert rows[0][4] == state and code == (state != 'fine')


def test_much_used_near_the_end_needs_a_look_although_the_pace_fits(box, run):
    box.answer(BILL, {'usageItems': [item('app', 10)]})
    assert run(HUB, NOW.replace(day=31))[1][0][4] == 'slow down'
    assert run('warn_at = 90\n' + HUB, NOW.replace(day=31))[1][0][4] == 'fine'


@pytest.fixture
def api(monkeypatch):
    class Api(http.server.BaseHTTPRequestHandler):
        answer, asked = (200, {}), []

        def do_GET(self):
            self.asked.append((urllib.parse.parse_qs(self.path.partition('?')[2]), self.headers))
            self.send_response(self.answer[0])
            self.end_headers()
            self.wfile.write(json.dumps(self.answer[1]).encode())

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(('127.0.0.1', 0), Api)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setattr(budget, 'API', 'http://127.0.0.1:%d/cost' % server.server_port)
    monkeypatch.setenv('no_proxy', '*')
    yield Api
    server.shutdown()
    server.server_close()


def cost(model, cents):
    return {'group': {'model': model}, 'cost': {'amount': cents}}


def test_the_claude_api(run, api, monkeypatch):
    monkeypatch.setenv('ANTHROPIC_ADMIN_KEY', 'key\n')
    api.answer = 200, {'data': [cost('big', '1200.500000'), cost(None, '50.000000')], 'has_more': False, 'data_refreshed_at': '2030-05-20T16:02:11Z'}
    code, rows, _ = run(API)
    (query, headers), = api.asked
    assert query == {'starting_at': ['2030-05-11T00:00:00Z'], 'group_by[]': ['model'], 'limit': ['1000'], 'workspace_ids[]': ['w1']}
    assert (headers['x-api-key'], headers['anthropic-version'], headers['anthropic-beta']) == ('key', '2026-10-21', 'analytics-usage-cost-2026-08-24')
    assert rows == [['Claude', '$12.51 of $100.00 (12%)', '$40.10', '2030-06-11', 'fine', 'big $12.01, other $0.50 (as of 2030-05-20 16:02 UTC)']]
    assert code == 0


def test_a_late_report_does_not_hide_the_pace(run, api, monkeypatch):
    monkeypatch.setenv('ANTHROPIC_ADMIN_KEY', 'key')
    api.answer = 200, {'data': [cost('big', '800.0')], 'has_more': False, 'data_refreshed_at': '2030-05-13T00:00:00Z'}
    code, rows, _ = run(API.replace('100', '110'), NOW.replace(day=14))  # $4 a day for the two days that are in the report
    assert rows[0][2] == '$124.00' and rows[0][4] == 'slow down' and code == 1


def test_what_cannot_be_read_is_never_fine_and_hides_nothing_else(box, run, api, monkeypatch):
    box.answer(BILL, {'usageItems': []})
    code, rows, _ = run(API + HUB)
    assert code == 1 and 'ANTHROPIC_ADMIN_KEY is not set' in rows[0][1] and rows[1][1] == '$0.00 of $12.00 (0%)'
    monkeypatch.setenv('ANTHROPIC_ADMIN_KEY', 'key')
    for answer, why in [((401, {}), 'answered 401'), ((200, {'data': [], 'data_refreshed_at': None}), 'holds nothing'),
                        ((200, {'data': [], 'data_refreshed_at': '2030-05-20T16:02:11Z', 'has_more': True}), 'more than one page'), ((200, {}), 'another form')]:
        api.answer = answer
        code, rows, _ = run(API)
        assert code == 1 and why in rows[0][1]
    monkeypatch.setenv('ANTHROPIC_ADMIN_KEY', 'half\nkey')
    code, rows, _ = run(API)
    assert code == 1 and 'line break' in rows[0][1] and 'half' not in rows[0][1]
    box.answer(BILL, 'down')
    assert 'error connecting' in run(HUB)[1][0][1]


@pytest.mark.parametrize('answer, code', [({'private': True}, 0), ({'private': False}, 1), (None, 1)])
def test_a_workflow_of_a_public_repository_prints_nothing(box, run, monkeypatch, tmp_path, answer, code):
    box.answer(BILL, {'usageItems': [item('app', 1)]})
    if answer:
        box.answer('repos/example/project', answer)
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.setenv('GITHUB_REPOSITORY', 'example/project')
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(tmp_path / 'summary'))
    got, rows, err = run(HUB)
    assert got == code and bool(rows) == (tmp_path / 'summary').exists() == (code == 0) and ('is public' in err) == bool(code)


@pytest.mark.parametrize('text, why', [
    ('', 'at least one'), ('x = 1\n' + HUB, 'nothing else'), (HUB.replace('owner', 'team'), 'team'), (HUB + 'renews_on = 3\n', 'renews_on'),
    (API.replace('11', '32'), 'renews_on or limit'), (API.replace('100', '0'), 'renews_on or limit'), (HUB.replace('12.0', '"12"'), 'limit'),
    (API.replace('claude-api', 'bank'), 'source'), ('[[budget]\n', 'budgets.toml'), (HUB.replace('[[budget]]', '[budget]'), 'at least one')])
def test_settings_that_are_wrong(run, text, why):
    code, rows, err = run(text)
    assert code == 1 and not rows and why in err


def test_the_example_settings_and_the_guide():
    got = budget.settings(ROOT + '/examples/budgets.toml')
    with open(ROOT + '/docs/budget.md', encoding='utf-8') as f:
        guide = f.read()
    names = {'warn_at', *budget.NEEDED, *(k for s in budget.SOURCES.values() for k in s)}
    assert {k for b in got['budget'] for k in b} | {'warn_at'} == names and all('| `%s` |' % n in guide for n in names)
