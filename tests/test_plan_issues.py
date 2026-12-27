"""Issues that are written from a plan, on a stand-in for GitHub that keeps them in memory."""
import json
import urllib.parse

import pytest
from conftest import ROOT, hosting, load

tool = load('tools/plan_issues.py')
PLAN = {'packages': [
    {'id': 'P2', 'title': 'Send', 'needs': ['P1'], 'what': ['Send them'], 'done': ['Nothing twice']},
    {'id': 'P1', 'title': 'Read', 'what': 'Read them.', 'done': ['Faults are named']}]}


class Hub:
    def __init__(self):
        self.issues, self.private, self.writes, self.may_label = [], True, 0, True

    def ask(self, path, method, fields):
        reads, _, writes = hosting.call(path)[0].partition(' : ')
        assert set(fields) <= set(writes.split())
        if path == 'repos/{owner}/{repo}':
            return {'private': self.private}
        if '?' in path:
            page = int(path.rpartition('=')[2])
            label = urllib.parse.unquote(path.partition('labels=')[2].partition('&')[0])
            return [{**i, 'labels': [{'name': name} for name in i['labels']]} for i in self.issues if label in i['labels']][(page - 1) * 100:page * 100]
        if path.endswith('/labels'):
            issue = self.issues[int(path.split('/')[-2]) - 1]
            issue['labels'] = [*issue['labels'], *fields['labels']] if self.may_label else issue['labels']
            return [{'name': name} for name in issue['labels']]
        if method == 'PATCH' or not fields:
            issue = self.issues[int(path.rpartition('/')[2]) - 1]
        else:
            issue = {'number': len(self.issues) + 1, 'state': 'open'}
            self.issues.append(issue)
        issue.update(fields)
        self.writes += bool(fields)
        if method != 'PATCH' and fields and not self.may_label:
            issue['labels'] = []
        return {**issue, 'labels': [{'name': name} for name in issue['labels']]}


@pytest.fixture
def hub(box, monkeypatch):
    hub = Hub()
    monkeypatch.setattr(hosting.found('github', ''), 'ask', hub.ask)
    hub.pauses = []
    monkeypatch.setattr(tool.time, 'sleep', hub.pauses.append)
    tool.private.cache_clear()
    hosting.say.cache_clear()
    return hub


@pytest.fixture
def run(hub, box, capsys):
    def run(*more, packages=None, **settings):
        tool.models.read.cache_clear()
        box.write('plan.json', json.dumps({'packages': PLAN['packages'] if packages is None else packages, 'issues': {'name': 'shop', **settings}}))
        code = tool.main(['plan.json', *more])
        out = capsys.readouterr()
        return code, out.out.splitlines(), out.err
    return run


def test_nothing_is_written_unless_it_is_asked_for(run, hub):
    assert run() == (1, ['open P1', 'open P2', 'packages: 2, to open: 2, to change: 0, left: 0'], '')
    assert run('--texts')[1][:2] == ['=== P1: Read', '<!-- plan: shop/P1 -->'] and not hub.issues


def test_each_package_gets_an_issue_after_those_that_it_needs(run, hub):
    code, lines, _ = run('--write', overview='All', intro='Start here.')
    assert code == 0 and lines[:3] == ['opened P1 #1', 'opened P2 #2', 'opened overview #3']
    assert hub.pauses == [hosting.host().APART] * 3
    assert [i['title'] for i in hub.issues] == ['P1: Read', 'P2: Send', 'All']
    assert hub.issues[1]['body'] == ('<!-- plan: shop/P2 -->\n## What\n\n- Send them\n\n## Done when\n\n- Nothing twice\n\n## Needs\n\n- #1 P1: Read\n'
                                     '<!-- plan ends -->')
    assert 'Read them.' in hub.issues[0]['body'] and 'Nothing: this can start now.' in hub.issues[0]['body']
    assert 'Start here.\n\n- [ ] #2 P2: Send\n- [ ] #1 P1: Read\n' in hub.issues[2]['body']
    writes = hub.writes
    assert run(overview='All', intro='Start here.')[0] == run('--write', overview='All', intro='Start here.')[0] == 0 and hub.writes == writes


def test_the_coordination_tool_knows_what_can_start(run, hub):
    run('--write')
    assert load('coordination/agent_claims.py').needs(hub.issues[1]['body']) == {1}


def test_what_people_wrote_stays(run, hub):
    run('--write')
    hub.issues[0]['body'] = 'Mine above\r\n' + hub.issues[0]['body'].replace('\n', '\r\n') + '\r\nand below'
    assert run()[0] == 0  # another way to end lines is no change
    changed = [{**PLAN['packages'][1], 'title': 'Read all'}, PLAN['packages'][0]]
    code, lines, _ = run('--write', packages=changed)
    assert code == 0 and lines[:2] == ['changed P1 #1', 'changed P2 #2'] and '- #1 P1: Read all' in hub.issues[1]['body']
    assert hub.issues[0]['title'] == 'P1: Read all'
    assert hub.issues[0]['body'].startswith('Mine above\n<!-- plan: shop/P1 -->') and hub.issues[0]['body'].endswith('<!-- plan ends -->\nand below')


def test_a_closed_issue_stays_as_it_is(run, hub):
    run('--write', overview='All')
    hub.issues[0].update(state='closed', body=hub.issues[0]['body'].replace('Read them.', 'Done.'))
    code, lines, _ = run('--write', overview='All')
    assert code == 0 and lines[:-1] == ['changed overview #3'] and '- [x] #1 P1: Read' in hub.issues[2]['body'] and 'Done.' in hub.issues[0]['body']


def test_a_package_that_left_the_plan_is_named_and_not_closed(run, hub):
    run('--write')
    code, lines, _ = run('--write', packages=PLAN['packages'][1:])
    assert code == 1 and lines[0] == 'left P2 #2: the plan has it no more' and hub.issues[1]['state'] == 'open'
    hub.issues[1]['state'] = 'closed'
    assert run(packages=PLAN['packages'][1:])[0] == 0


def test_an_issue_that_was_made_by_hand(run, hub):
    hub.issues.append({'number': 1, 'state': 'open', 'title': 'Old', 'body': 'By hand', 'labels': []})
    packages = [{**PLAN['packages'][1], 'issue': 1}]
    assert run('--write', packages=packages)[1][0] == 'changed P1 #1' and hub.issues[0]['body'].startswith('By hand\n\n<!-- plan: shop/P1 -->')
    assert run(packages=packages)[0] == run(packages=PLAN['packages'][1:])[0] == 0 and hub.issues[0]['labels'] == ['plan']  # found without the number, too


def test_an_issue_without_the_label_is_not_taken_for_a_package(run, hub):
    hub.issues.append({'number': 1, 'state': 'open', 'title': 'x', 'body': tool.START % ('shop', 'P1') + '\nx\n' + tool.END, 'labels': []})
    assert run()[1][0] == 'open P1'


def test_a_pull_request_is_no_issue(run, hub):
    hub.issues.append({'number': 1, 'state': 'open', 'title': 'x', 'body': tool.START % ('shop', 'P1'), 'labels': ['plan'], 'pull_request': {'url': 'u'}})
    assert run()[1][0] == 'open P1'


@pytest.mark.parametrize('body', ['no marks at all', 'only the end\n' + tool.END, tool.START % ('shop', 'P1') + ' no end', tool.START % ('shop', 'P1') + '\nx\n' + tool.END + '\n' + tool.START % ('shop', 'P1')])
def test_damaged_marks_stop_it_before_the_first_change(run, hub, body):
    run('--write')
    hub.issues[1]['body'] = hub.issues[1]['body'].replace('Send', 'Other')
    hub.issues[0]['body'], writes = body, hub.writes
    assert run('--write')[0] == 2 and hub.writes == writes


def test_what_somebody_writes_in_the_meantime_stays(run, hub, monkeypatch):
    run('--write')
    whole = tool.check
    monkeypatch.setattr(tool, 'check', lambda name, *texts: (whole(name, *texts), hub.issues[0].update(body='New here\n' + hub.issues[0]['body'])) if name == 'P1' else None)
    assert run('--write', packages=[{**PLAN['packages'][1], 'what': 'Other'}, PLAN['packages'][0]])[0] == 0
    assert hub.issues[0]['body'].startswith('New here\n<!-- plan: shop/P1 -->') and 'Other' in hub.issues[0]['body']


def test_an_account_that_may_not_label_opens_one_issue_at_most(run, hub):
    hub.may_label = False
    code, _, err = run('--write')
    assert code == 2 and len(hub.issues) == 1 and '#1 for P1' in err
    hub.may_label, hub.issues[0]['labels'] = True, ['plan']
    assert run('--write')[0] == 0 and len(hub.issues) == 2


def test_two_plans_do_not_share_an_issue(run, hub):
    run('--write')
    hub.issues[0]['state'] = 'closed'
    assert run('--write', name='garden', packages=[{'id': 'P1', 'title': 'Dig'}])[1] == ['opened P1 #3', 'packages: 1, opened: 1, changed: 0, left: 0']
    assert run()[0] == 0


def test_a_plan_with_a_new_name_is_noticed_before_it_opens_all_again(run, hub):
    run('--write')
    notice = [line for line in run(name='garden')[1] if line.startswith('No issue has the name `garden` yet, but there are issues of: shop.')]
    assert len(notice) == 1 and len(hub.issues) == 2
    assert not any('there are issues of' in line for line in run()[1])


def test_what_others_wrote_is_not_among_the_texts(run, hub):
    hub.issues.append({'number': 1, 'state': 'open', 'title': 'Old', 'body': '::set-env name=x::y', 'labels': []})
    texts = run('--texts', packages=[{**PLAN['packages'][1], 'issue': 1}])[1]
    assert texts[:2] == ['=== P1: Read', '<!-- plan: shop/P1 -->'] and not any('::' in line for line in texts)


def test_a_point_with_several_lines_stays_one_point(run, hub):
    run('--write', packages=[{'id': 'P1', 'title': 'Read', 'what': ['One\n# two\r\nthree\n', 'Four']}])
    assert '- One\n  # two\n  three\n- Four\n' in hub.issues[0]['body']


def test_a_mark_that_goes_while_it_runs_stops_it(run, hub, monkeypatch):
    run('--write')
    ask = hub.ask

    def meanwhile(path, method, fields):
        if path.endswith('/issues/1') and method is None:
            hub.issues[0]['body'] = hub.issues[0]['body'].replace(tool.START % ('shop', 'P1'), '')
        return ask(path, method, fields)

    monkeypatch.setattr(hosting.found('github', ''), 'ask', meanwhile)
    writes = hub.writes
    code, _, err = run('--write', packages=[PLAN['packages'][0], {**PLAN['packages'][1], 'what': 'Read all.'}])
    assert code == 2 and 'Issue #1' in err and hub.writes == writes and hub.issues[0]['body'].count(tool.END) == 1


def test_an_issue_that_belongs_to_something_else_is_not_taken_over(run, hub):
    hub.issues.append({'number': 1, 'state': 'open', 'title': 'Old', 'body': 'By hand', 'labels': []})
    mine = [{**PLAN['packages'][1], 'issue': 1}]
    assert run('--write', packages=mine)[0] == 0
    assert run('--write', name='garden', packages=mine)[0] == 2 and run(packages=mine)[0] == 0  # another plan has it
    for body in (tool.START % ('shop', 'P2') + tool.END, tool.END, tool.START % ('shop', 'P1')):  # a stranger wrote a mark into it
        hub.issues[0].update(body='Hi ' + body, labels=[])
        writes = hub.writes
        assert run('--write', packages=[*mine, PLAN['packages'][0]])[0] == 2 and hub.writes == writes
    hub.issues[0].update(body='By hand', number=3)  # it was moved to another repository, where it has another number
    code, _, err = run('--write', packages=mine)
    assert code == 2 and '#1 is in another repository now' in err and hub.writes == writes


def test_a_number_that_the_marks_contradict_stops_it(run, hub):
    run('--write')
    hub.issues.append({'number': 3, 'state': 'open', 'title': 'Old', 'body': 'By hand', 'labels': []})
    for state in ('open', 'closed'):
        hub.issues[0]['state'] = state
        code, _, err = run(packages=[{**PLAN['packages'][1], 'issue': 3}, PLAN['packages'][0]])
        assert code == 2 and 'names #3 as its issue, but #1 has its mark' in err


def test_an_issue_that_is_closed_in_the_meantime(run, hub, monkeypatch):
    run('--write', overview='All')
    monkeypatch.setattr(tool, 'check', lambda *_: hub.issues[0].update(state='closed'))
    changed = [{**one, 'what': 'Other'} for one in PLAN['packages']]
    code, lines, _ = run('--write', packages=changed, overview='All')
    assert code == 0 and lines == ['closed P1 #1 while this ran, so it stays as it is', 'changed P2 #2', 'changed overview #3',
                                   'packages: 2, opened: 0, changed: 2, left: 0']
    assert 'Other' not in hub.issues[0]['body'] and '- [x] #1' in hub.issues[2]['body'] and run(packages=changed, overview='All')[0] == 0


def test_issues_that_lost_their_marks(run, hub):
    run('--write', overview='All\n')
    body, hub.issues[2]['body'] = hub.issues[2]['body'], 'Somebody wrote this instead'
    assert run('--write', overview='All')[0] == 2 and len(hub.issues) == 3
    hub.issues[2].update(body=body, title='Other')
    hub.issues[0].update(body='', title='Other')
    assert 'without a mark, but with the label `plan`: #1' in run(overview='All')[1]


def test_lines_that_end_in_another_way(run):
    packages = [{'id': 'P1', 'title': 'Read', 'what': 'one\r\ntwo\rthree'}]
    assert run('--write', packages=packages)[0] == run(packages=packages)[0] == 0


def test_a_private_id_is_not_printed(run, hub, box):
    (box.tmp / 'terms.txt').write_text('blue-heron\n')
    box.sh('git', 'config', 'leaks.list', str(box.tmp / 'terms.txt'))
    hub.private = False
    one = {'id': 'blue-heron', 'title': 'x'}
    for packages in [one], [{**one, 'what': 'x' * 70000}], [{**one, 'needs': ['blue-heron']}], [{**one, 'id': 'Blue-heron!'}]:
        code, lines, err = run(packages=packages)
        assert code == 2 and 'What is wrong holds a private term' in err and 'heron' not in err + str(lines)
    hub.private = True
    tool.private.cache_clear()
    assert 'blue-heron' in run(packages=[{**one, 'needs': 'x'}])[2]


def test_marks_that_were_put_back(run, hub):
    run('--write', overview='All')
    for issue, body in ((hub.issues[1], '%s\nold'), (hub.issues[2], 'old\n%s')):
        whole, issue['body'] = issue['body'], body % tool.END
        code, _, err = run('--write', overview='All')
        assert code == 2 and 'Put the marks back' in err
        issue['body'] = 'Mine\n%s\nold\n%s' % (whole.splitlines()[0], tool.END)
        assert run('--write', overview='All')[0] == 0 and issue['body'] == 'Mine\n' + whole and len(hub.issues) == 3


def test_a_plan_without_a_name(run):
    assert run(name='')[0] == run(name='a b')[0] == 2


def test_a_number_in_a_title_is_nothing_to_wait_for(run, hub):
    run('--write', packages=[{'id': 'P1', 'title': 'Mend #7'}, {'id': 'P2', 'title': 'Send', 'needs': ['P1']}])
    assert hub.issues[0]['title'] == 'P1: Mend #7' and load('coordination/agent_claims.py').needs(hub.issues[1]['body']) == {1}


def test_an_overview_that_is_switched_off(run, hub):
    run('--write', overview='All')
    assert run()[:2] == (1, ['left overview #3: the plan has it no more', 'packages: 2, to open: 0, to change: 0, left: 1'])


@pytest.mark.parametrize('one', [{'title': 'x' * 300}, {'what': 'x' * 70000}, {'what': '\u6f22' * 45000}])
def test_what_is_too_long_stops_it_before_the_first_change(run, hub, one):
    assert run('--write', packages=[PLAN['packages'][1], {'id': 'P2', 'title': 'Send', **one}])[0] == 2 and not hub.issues


def test_an_issue_for_two_packages_or_a_pull_request_is_refused(run, hub):
    hub.issues.append({'number': 1, 'state': 'open', 'title': 'Old', 'body': 'By hand', 'labels': []})
    two = [{**one, 'issue': 1} for one in PLAN['packages']]
    assert run('--write', packages=two)[0] == 2
    hub.issues[0]['pull_request'] = {'url': 'u'}
    assert run('--write', packages=two[1:])[0] == 2
    del hub.issues[0]['pull_request']
    hub.issues[0].update(labels=['plan'], body='\n'.join(tool.START % ('shop', name) + '\n' + tool.END for name in ('P1', 'P2')))
    assert run('--write')[0] == 2 and not hub.writes


def test_two_issues_for_one_package(run, hub):
    run('--write')
    hub.issues[1]['body'] = hub.issues[0]['body']
    assert run()[0] == 2 and '#2 and #1' in run()[2]


@pytest.mark.parametrize('packages', [
    [], ['P1'], [{'title': 'x'}], [{'id': 'a b'}], [{'id': 'overview'}], [{'id': 'P1', 'title': 'x'}] * 2, [{'id': 'P1', 'title': 'x', 'needs': ['P2']}],
    [{'id': 'P1', 'title': 'x', 'needs': 'P1'}], [{'id': 'P1', 'title': 'x', 'needs': ['P2']}, {'id': 'P2', 'title': 'x', 'needs': ['P1']}],
    [{'id': 'P1', 'title': 'x', 'needs': ['P1']}], [{'id': 'P1', 'title': 'x', 'what': '<!-- plan ends -->'}], [{'id': 'P1', 'title': 'x', 'needs': [['P1']]}],
    [{'id': 'P1', 'title': None}], [{'id': 'P1', 'title': True}], [{'id': 'P1', 'title': 'x', 'done': 0}], [{'id': 'P1', 'title': 'x', 'done': [None]}],
    [{'id': 'P1', 'title': 'x', 'issue': '7'}], [{'id': 'P1', 'title': 'x', 'issue': 0}], [{'id': 'P1', 'title': 'x', 'what': {'a': 'b'}}], [{'id': 'P1', 'title': 'x', 'what': [['a']]}]])
def test_a_plan_that_does_not_hold_together_changes_nothing(run, hub, packages):
    code, _, err = run('--write', packages=packages)
    assert code == 2 and err and not hub.issues


@pytest.mark.parametrize('settings', [{'lable': 'x'}, {'sections': 'what'}, {'sections': {'what': None}}, {'sections': {'what': True}}, {'title': 1}, {'title': '{size}'}, {'title': '{ id }'}, {'label': ''}, {'label': 'a,b'}])
def test_settings_that_cannot_be_used(run, settings):
    assert run(**settings)[0] == 2


@pytest.mark.parametrize('label', ['area/plan', 'kind: plan & more', 'plän'])
def test_a_label_with_other_signs(run, hub, label):
    assert run('--write', label=label)[0] == run(label=label)[0] == 0 and len(hub.issues) == 2


def test_other_sections_and_titles(run, hub):
    run('--write', packages=[{'id': 'P1', 'title': 'Read', 'size': 'S', 'why': 'Because.'}], sections={'why': 'Reason'}, title='[{size}] {title}')
    assert (hub.issues[0]['title'], hub.issues[0]['body']) == ('[S] Read', '<!-- plan: shop/P1 -->\n## Reason\n\nBecause.\n<!-- plan ends -->')


def test_a_title_with_other_fields(run, hub):
    packages = [{'id': 'P1', 'title': 'Read', 'work-kind': 'fix', 'hours': 3}]
    assert run('--write', packages=packages, title='[{work-kind}] {title}, {hours} h')[0] == 0 and hub.issues[0]['title'] == '[fix] Read, 3 h'
    assert run(packages=[{**packages[0], 'hours': 1.5}], title='{hours}')[0] == 2


def test_no_private_term_goes_into_a_public_repository(run, hub, box):
    (box.tmp / 'terms.txt').write_text('blue heron\n')
    box.sh('git', 'config', 'leaks.list', str(box.tmp / 'terms.txt'))
    packages = [PLAN['packages'][1], {'id': 'P3', 'title': 'Feed the Blue Heron'}]
    hub.private = False
    code, _, err = run('--write', packages=packages)
    assert code == 2 and not hub.issues and 'P3' in err and 'eron' not in err  # not even the first one, which is clean
    assert run('--write', label='blue-heron')[0] == run('--write', name='blue-heron')[0] == 2 and not hub.issues
    tool.private.cache_clear()
    hub.private = True
    assert run('--write', packages=packages)[0] == 0


def test_the_guard_does_not_judge_what_people_wrote_there_before(run, hub, box):
    run('--write')
    hub.issues[0]['body'] += '\nBlue Heron'
    (box.tmp / 'terms.txt').write_text('blue heron\n')
    box.sh('git', 'config', 'leaks.list', str(box.tmp / 'terms.txt'))
    tool.private.cache_clear()
    hub.private = False
    assert run('--write', packages=[{**PLAN['packages'][1], 'what': 'Other'}, PLAN['packages'][0]])[0] == 0


def test_a_guard_that_breaks_lets_nothing_out(run, hub, monkeypatch):
    hub.private = False
    monkeypatch.setattr(tool.leaks, 'unfit', lambda *_: 1 / 0)
    assert run('--write')[0] == 2 and not hub.issues


def test_a_host_that_does_not_answer(run, hub, monkeypatch):
    def down(*_):
        raise hosting.Failed('down')
    monkeypatch.setattr(hosting.found('github', ''), 'ask', down)
    assert run()[0] == run('--write')[0] == 2


def test_the_example_is_a_plan_with_the_defaults():
    packages, settings = tool.load(ROOT + '/examples/plan.yaml')
    assert tool.in_order(packages) == ['P1', 'P2'] and settings['overview'] and settings['intro']
    assert settings['name'] and {**settings, 'overview': '', 'intro': '', 'name': ''} == tool.DEFAULTS and list(settings['sections']) == list(tool.DEFAULTS['sections'])
