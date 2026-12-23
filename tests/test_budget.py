import datetime
import json

import pytest
from conftest import ROOT, load

budget = load('actions/budget/budget.py')
NOW = datetime.datetime(2030, 5, 21, tzinfo=datetime.timezone.utc)  # 20 of the 31 days of May are over
HUB = '[[budget]]\nname = "Actions"\nsource = "github-actions"\nrepositories = ["example/app"]\nlimit = 12.0\n'
API = '[[budget]]\nname = "Claude"\nsource = "reviews"\nvendor = "claude"\nrepositories = ["example/app"]\nlimit = 100\nrenews_on = 11\n'
RUNS = 'repos/%s/actions/runs?per_page=100&page=%d'
JOBS = 'repos/%s/actions/runs/%d/jobs?filter=all&per_page=100&page=1'
PULLS = 'repos/%s/pulls?state=all&sort=updated&direction=desc&per_page=100&page=1'
REVIEWS = 'repos/%s/pulls/%d/reviews?per_page=100&page=1'


@pytest.fixture
def run(box, monkeypatch, capsys):
    for name in ('GITHUB_ACTIONS', 'GITHUB_STEP_SUMMARY', 'GITHUB_REPOSITORY'):
        monkeypatch.delenv(name, raising=False)

    def go(text, now=NOW):
        """The code, the rows of the first table without its head, the rows of the details, their notes, and the errors."""
        box.write('.github/budgets.toml', text)
        code = budget.main([], now)
        out, err = capsys.readouterr()
        first, _, rest = out.partition('\n\n')
        rows, details = ([[c.strip() for c in ln.strip('|').split('|')] for ln in part.splitlines() if ln.startswith('| ')] for part in (first, rest))
        return code, rows[2:], [r for r in details if r[0] not in ('Repository', '---')], [ln for ln in rest.splitlines() if ln.startswith('- ')], err
    return go


def job(minutes, *labels, **changed):
    end = datetime.datetime(2030, 5, 20, 8, tzinfo=datetime.timezone.utc) + datetime.timedelta(minutes=minutes)
    return {'runner_name': 'one', 'started_at': '2030-05-20T08:00:00Z', 'completed_at': end.isoformat(), 'labels': labels or ['ubuntu-latest'], **changed}


def runs(box, *made, repo='example/app', private=True):
    """Answers for a repository with these runs, newest first: each is what differs from the usual, and its jobs."""
    box.answer('repos/' + repo, {'private': private})
    listed = []
    for number, (changed, jobs) in enumerate(made, 1):
        listed.append({'id': number, 'name': 'checks', 'path': '.github/workflows/checks.yml', 'event': 'push', 'status': 'completed',
                       'conclusion': 'success', 'created_at': '2030-05-20T08:00:00Z', **changed})
        if jobs is not None:
            box.answer(JOBS % (repo, number), {'jobs': jobs})
    for page in range(len(listed) // 100 + 1):
        box.answer(RUNS % (repo, page + 1), {'workflow_runs': listed[page * 100:page * 100 + 100]})


@pytest.mark.parametrize('day, today, begins, ends', [
    (1, (2030, 5, 21), (5, 1), (6, 1)), (11, (2030, 5, 10), (4, 11), (5, 11)), (11, (2030, 5, 11), (5, 11), (6, 11)),
    (31, (2030, 3, 5), (2, 28), (3, 31)), (11, (2030, 1, 2), (12, 11), (1, 11)), (1, (2030, 12, 2), (12, 1), (1, 1))])
def test_the_period(day, today, begins, ends):
    start, end = budget.period(datetime.datetime(*today, tzinfo=datetime.timezone.utc), day)
    assert ((start.month, start.day), (end.month, end.day)) == (begins, ends) and start < end


def test_each_job_that_got_a_runner_counts_in_whole_minutes(box, run):
    runs(box, ({}, [job(0.5), job(1.25, 'ubuntu-slim'), job(0, runner_name=None), job(3, completed_at=None)]),
         ({'conclusion': 'failure', 'event': 'pull_request', 'created_at': '2030-05-19T08:00:00Z'}, [job(100)]))
    code, rows, details, notes, _ = run(HUB)
    assert rows == [['Actions', 'about $0.61 of $12.00 (5%)', '$0.95', '2030-06-01', 'fine']] and code == 0
    assert details == [['example/app', 'checks', 'pull_request', '1', '1', '100', '$0.60'], ['example/app', 'checks', 'push', '1', '2', '3', '$0.01']]
    assert notes == ['- Rounding each job up to a whole minute made 1% of the cost, and runs that did not succeed made 98%. '
                     'The day with the most was 2030-05-19, with $0.60.']


def test_runs_that_cost_nothing_are_not_even_read(box, run):
    old = {'created_at': '2030-04-30T23:59:59Z'}
    runs(box, ({'conclusion': 'skipped'}, None), ({'status': 'in_progress', 'conclusion': None}, None), ({'path': 'dynamic/pages/pages-build-deployment'}, None),
         ({'path': 'dynamic/dependabot/dependabot-updates'}, None), ({'name': None}, [job(1)]), (old, None))
    code, rows, details, _, _ = run(HUB)
    assert details == [['example/app', '.github/workflows/checks.yml', 'push', '1', '1', '1', '$0.01']] and code == 0
    runs(box, repo='example/app', private=False)
    code, rows, details, notes, _ = run(HUB)
    assert (rows[0][1], details, code) == ('about $0.00 of $12.00 (0%)', [], 0) and 'is public' in notes[0]


def test_a_sample_of_many_runs_stands_for_all(box, run):
    runs(box, *(({}, [job(2 if n % 2 else 4)] if n % 5 == 0 else None) for n in range(100)), ({'conclusion': 'failure'}, [job(10)]))
    code, rows, details, notes, _ = run(HUB)  # 20 of the 100 that succeeded: every fifth, half of them with 2 and half with 4 minutes
    assert details == [['example/app', 'checks', 'push', '101', '101', '310', '$1.86']] and notes[0].startswith('- 21 of 101 runs were read') and code == 0
    code, rows, _, notes, _ = run(HUB + 'sample = 0\n')
    assert code == 1 and rows[0][1].startswith('at least') and 'example/app could not be read in full' in notes[0]


@pytest.mark.parametrize('labels, dollars', [
    (['ubuntu-slim'], 0.002), (['ubuntu-24.04'], 0.006), (['ubuntu-24.04-arm'], 0.005), (['Windows-2025'], 0.010), (['windows-11-vs2026-arm'], 0.010), (['windows-latest-8-cores'], None), (['macos-15-intel'], 0.062),
    (['self-hosted', 'linux'], 0), (['macos-15-xlarge'], None), (['big'], 0.5), (['self-hosted', 'big'], 0.5), ([], None)])
def test_the_price_of_a_runner(labels, dollars):
    assert budget.price(labels, {'big': 0.5}) == dollars


def test_a_runner_without_a_price_is_named(box, run):
    runs(box, ({}, [job(2, 'Huge')]))
    code, rows, _, notes, _ = run(HUB)
    assert code == 1 and rows[0][1].startswith('at least $0.00') and 'No price is known' in notes[0] and 'Huge' in notes[0]
    code, rows, _, notes, _ = run(HUB + 'prices = { Huge = 1.5 }\n')
    assert code == 0 and rows[0][1].startswith('about $3.00') and not [n for n in notes if 'price' in n]


@pytest.mark.parametrize('minutes, state', [(1283, 'fine'), (1300, 'slow down'), (1617, 'slow down'), (2000, 'used up')])
def test_the_state(box, run, minutes, state):
    runs(box, ({}, [job(minutes)]))
    code, rows, _, _, _ = run(HUB)
    assert rows[0][4] == state and code == (state != 'fine')


def test_much_used_near_the_end_needs_a_look_although_the_pace_fits(box, run):
    runs(box, ({}, [job(1667)]))
    assert run(HUB, NOW.replace(day=31))[1][0][4] == 'slow down'
    assert run('warn_at = 90\n' + HUB, NOW.replace(day=31))[1][0][4] == 'fine'
    code, rows, _, _, _ = run(HUB.replace('limit = 12.0\n', ''))
    assert rows[0] == ['Actions', 'about $10.00', '$15.50', '2030-06-01', 'no limit set'] and code == 0


def test_long_tables_are_cut(box, run):
    runs(box, *(({'name': 'flow %d' % n}, [job(100 - n)]) for n in range(17)))
    _, _, details, notes, _ = run(HUB)
    assert len(details) == 14 and details[0][1] == 'flow 0' and notes[-1] == '- 3 more rows, with $1.53 in all, are left out.'


def test_one_repository_that_cannot_be_read_hides_nothing_else(box, run):
    runs(box, ({}, [job(100)]))
    code, rows, details, notes, _ = run(HUB.replace('["', '["example/gone", "'))
    assert code == 1 and rows[0][1] == 'at least $0.60 of $12.00 (5%)' and len(details) == 1
    assert 'example/gone could not be read in full' in notes[0] and 'HTTP 404' in notes[0]
    box.answer(RUNS % ('example/app', 1), {})
    code, rows, _, _, _ = run(HUB + API)
    assert code == 1 and 'another form' in rows[0][1] and 'about $0.00' not in rows[0][1]


def review(cost=None, at='2030-05-20T08:00:00Z', by='github-actions[bot]', paid='api', body='**Review: approved.** Fine.', vendor='claude', mark='usage'):
    if cost is not None:
        body += '\n\n<!-- %s: %s -->\n\n<!-- review: approve 1 -->' % (mark, json.dumps(
            {**({'vendor': vendor} if vendor else {}), 'model': 'big', 'paid_by': paid, 'input_tokens': 1000, 'output_tokens': 50, 'cache_read_input_tokens': 200, 'cost_usd': cost}))
    return {'user': by and {'login': by}, 'submitted_at': at, 'body': body}


def reviews(box, *lists, repo='example/app'):
    box.answer(PULLS % repo, [{'number': n, 'updated_at': '2030-05-20T08:00:00Z'} for n in range(1, len(lists) + 1)] + [
        {'number': 99, 'updated_at': '2030-05-10T08:00:00Z'}])  # one that nobody touched in this period: it is not read
    for n, found in enumerate(lists, 1):
        box.answer(REVIEWS % (repo, n), found)


def test_the_reviews(box, run):
    reviews(box, [review(0.2), review(9, at='2030-05-10T23:00:00Z'), review(9, by='somebody'), review(9, by=None), review(body='Thanks'), review(body=None)],
            [review(0.4), review(0.5, paid='subscription')])
    code, rows, details, notes, _ = run(API)
    assert rows == [['Claude', 'about $0.60 of $100.00 (0%)', '$1.86', '2030-06-11', 'fine']] and code == 0
    assert details == [['example/app', 'big', 'api', '2', '2,400', '100', '$0.60'], ['example/app', 'big', 'subscription', '1', '1,200', '50', '$0.50']]
    assert len(notes) == 1 and 'does not count here' in notes[0]


def test_a_vendor_that_nobody_is_called_is_named(box, run):
    reviews(box, [review(0.2), review(0.4, vendor='acme')])
    said = run(API.replace('vendor = "claude"', 'vendor = "Claude"'))
    assert 'No review by the vendor `Claude` says what it took. There are some by: `acme`, `claude`.' in str(said)
    assert 'Is the name right' not in str(run(API))


def test_each_vendor_can_have_a_budget_of_its_own(box, run):
    old = review(0.1, vendor=None, mark='claude-usage')  # as older versions of the action wrote it
    reviews(box, [review(0.2), review(0.4, vendor='acme'), old])
    for text, used in ((API, 0.3), (API.replace('vendor = "claude"', 'vendor = "acme"'), 0.4), (API.replace('vendor = "claude"\n', ''), 0.7),
                       (API.replace('source = "reviews"\nvendor = "claude"', 'source = "claude-reviews"'), 0.3)):
        assert run(text)[1][0][1].startswith('about $%.2f' % used)


def test_it_reads_the_line_that_the_review_action_writes(box, run, monkeypatch):
    (box.tmp / 'event').write_text('{"repository": {"private": true}}')
    for name, value in (('GITHUB_EVENT_PATH', box.tmp / 'event'), ('GITHUB_OUTPUT', box.tmp / 'output'), ('SHOW_USAGE', 'private')):
        monkeypatch.setenv(name, str(value))
    action = load('actions/review/review.py')
    monkeypatch.setattr(action, 'usage', lambda: {**action.asking.unused('claude', {'model': 'big'}), 'input_tokens': 9, 'output_tokens': 7, 'cost_usd': 0.25})
    reviews(box, [review(body='**Review: approved.** Fine.' + '\n'.join(action.report()))])
    assert run(API)[2] == [['example/app', 'big', 'api', '1', '9', '7', '$0.25']]


def test_a_line_that_cannot_be_read_says_nothing(box, run):
    broken = ['{oops}', '{"cost_usd": 1}', '{"model": "big", "paid_by": "api", "cost_usd": 1, "input_tokens": "many", "output_tokens": 1}',
              '{"model": "big", "paid_by": "api", "cost_usd": "1", "output_tokens": 1}', '{"model": "big", "paid_by": "api", "cost_usd": 1, "output_tokens": "1"}']
    reviews(box, [review(0.2)] + [review(body='<!-- usage: %s -->' % line) for line in broken])
    code, rows, _, notes, failed = run(API)
    assert rows[0][1].startswith('about $1.20') and 'example/app 5' in notes[0] and not failed


def test_reviews_that_say_nothing_count_as_the_average_or_not_at_all(box, run):
    reviews(box, [review(0.2), review(0.4), review()])
    code, rows, _, notes, _ = run(API)
    assert rows[0][1].startswith('about $0.90') and 'say what they took: example/app 1. They count as' in notes[0]
    reviews(box, [review(0.2), review(0.4), review(0.5, paid='subscription'), review()])
    assert run(API)[1][0][1].startswith('about $0.80')  # the fourth counts as a third of the $0.60 that the API was paid for three
    reviews(box, [review(0.5, paid='subscription'), review()])
    assert run(API)[1][0][1].startswith('about $0.00')
    reviews(box, [review()])
    for text, code in ((API, 1), (API.replace('limit = 100\n', ''), 0)):  # a limit that nobody can watch needs a look
        got, rows, _, notes, _ = run(text)
        assert (got, rows[0][1], rows[0][4]) == (code, 'not known', 'not known') and 'the cost is not known' in notes[0]


def test_a_pull_request_that_moves_to_the_next_page_counts_once(box, run):
    pulls = [{'number': n, 'updated_at': '2030-05-20T08:00:00Z'} for n in range(1, 101)]
    box.answer(PULLS % 'example/app', pulls)
    box.answer((PULLS % 'example/app')[:-1] + '2', pulls[-1:])
    for n in range(1, 101):
        box.answer(REVIEWS % ('example/app', n), [review(0.2)] if n == 100 else [])
    assert run(API)[1][0][1].startswith('about $0.20')


@pytest.mark.parametrize('answer, code, why', [({'private': True}, 0, ''), ({'private': False}, 1, 'is public'), (None, 1, 'could not be found out')])
def test_a_workflow_of_a_public_repository_prints_nothing(box, run, monkeypatch, tmp_path, answer, code, why):
    runs(box, ({}, [job(1)]), repo='example/project')
    box.answer('repos/example/project', answer or 'down')
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.setenv('GITHUB_REPOSITORY', 'example/project')
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(tmp_path / 'summary'))
    got, rows, _, _, err = run(HUB.replace('repositories = ["example/app"]\n', ''))
    assert got == code and bool(rows) == (tmp_path / 'summary').exists() == (code == 0) and why in err


@pytest.mark.parametrize('text, why', [
    ('', 'at least one'), ('x = 1\n' + HUB, 'nothing else'), ('budget = [1]\n', 'at least one'), (HUB.replace('[[budget]]', '[budget]'), 'at least one'),
    (HUB.replace('limit', 'team'), 'team'), (HUB + 'renews_on = 3\n', 'renews_on'), (API.replace('11', '32'), 'renews_on'), (API.replace('100', '0'), 'limit'),
    (HUB.replace('12.0', '"12"'), 'limit'), (API.replace('"reviews"', '"bank"'), 'source'), (HUB + 'vendor = "claude"\n', 'vendor'), (HUB.replace('"github-actions"', '["x"]'), 'source'),
    (HUB.replace('example/app', 'example/app/../x'), 'repositories'), (HUB + 'sample = -1\n', 'sample'), (HUB + 'prices = { x = "1" }\n', 'prices'),
    ('[[budget]\n', 'budgets.toml')])
def test_settings_that_are_wrong(run, text, why):
    code, rows, _, _, err = run(text)
    assert code == 1 and not rows and why in err


def test_what_is_missing_is_said_without_a_traceback(box, run, monkeypatch):
    assert 'must name its repositories' in run(HUB.replace('repositories = ["example/app"]\n', ''))[1][0][1]
    monkeypatch.setenv('PATH', '')
    assert 'gh cannot be started' in run(HUB)[3][0]
    (box.clone / '.github/budgets.toml').write_bytes(b'\xff')
    assert budget.main([], NOW) == 1


def test_the_example_settings_and_the_guide():
    got = budget.settings(ROOT + '/examples/budgets.toml')
    with open(ROOT + '/docs/budget.md', encoding='utf-8') as f:
        guide = f.read()
    names = {'warn_at', *budget.NEEDED, *budget.OPTIONAL, *(k for s in budget.SOURCES.values() for k in s)}
    assert {k for b in got['budget'] for k in b} <= names and all('| `%s` |' % n in guide for n in names)
