"""The parts that no other test runs: the actions, the workflows and the examples."""
import fnmatch
import glob
import json
import os
import re
import subprocess
import tomllib

import pytest
import yaml
from conftest import ROOT, load

ACTIONS = sorted(glob.glob(ROOT + '/actions/*/action.yml'))
LAYER = sorted(glob.glob(ROOT + '/examples/organization-layer/*.yml'))
CALLED = [path for path in LAYER if not path.endswith('pins.yml')]
WORKFLOWS = sorted(glob.glob(ROOT + '/examples/*.yml')) + [path for path in CALLED if not path.endswith('code-scanning.yml')]
FORMS = sorted(glob.glob(ROOT + '/.github/ISSUE_TEMPLATE/*.yml'))
GENERAL = ['.github/ISSUE_TEMPLATE/bug_report.yml', '.github/ISSUE_TEMPLATE/change_request.yml', '.github/ISSUE_TEMPLATE/question.yml',
           '.github/pull_request_template.md']


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


@pytest.mark.parametrize('path', ACTIONS)
def test_an_action_puts_no_expression_into_a_script(path):
    action = yaml.safe_load(read(path))
    assert action['name'] and action['description'] and all(i['description'] for i in action['inputs'].values())
    for name, output in action.get('outputs', {}).items():
        said = re.findall(r'steps\.(\w+)\.outputs\.([\w-]+)', output['value'])
        assert output['description'] and said and {word for _, word in said} == {name} and {step for step, _ in said} <= {s.get('id') for s in action['runs']['steps']}
    for step in action['runs']['steps']:
        if 'uses' in step:  # somebody else's action, at a fixed commit
            assert re.fullmatch(r'[\w-]+/[\w-]+@[0-9a-f]{40}', step['uses'])
            assert set(re.findall(r'inputs\.([\w-]+)', str(step['with']))) <= set(action['inputs'])
            continue
        assert '${{' not in step['run']
        script = step['env']['SCRIPT'].split('/')[-1]
        assert os.path.isfile(os.path.join(os.path.dirname(path), script))
        for name in re.findall(r'inputs\.([\w-]+)', str(step['env'])):
            assert name in action['inputs']


@pytest.mark.parametrize('event, more, asked', [
    ('pull_request', {}, ['check', 'origin/main']), ('push', {}, ['publish', '--since=1234', '--by=ann', '--by=bob']), ('schedule', {}, ['publish']),
    ('workflow_dispatch', {'DRY_RUN': 'true'}, ['publish', '--by=ann', '--by=bob', '--dry-run']), ('push', {'GITHUB_REF': 'refs/heads/topic'}, None)])
def test_the_release_action_says_who_started_it(tmp_path, event, more, asked):
    (step,) = yaml.safe_load(read(ROOT + '/actions/release/action.yml'))['runs']['steps']
    assert step['env']['BEFORE'] == '${{ github.event.before }}'
    (tmp_path / 'show.py').write_text('import sys; print(sys.argv[1:])')
    done = subprocess.run(['bash', '-e', '-c', step['run']], capture_output=True, text=True, env={
        'PATH': os.environ['PATH'], 'SCRIPT': str(tmp_path / 'show.py'), 'CONFIG': 'my settings', 'DRY_RUN': '', 'BASE_REF': 'main', 'BEFORE': '1234', 'DEFAULT_REF': 'refs/heads/main',
        'GITHUB_REF': 'refs/heads/main', 'GITHUB_EVENT_NAME': event, 'GITHUB_ACTOR': 'ann', 'GITHUB_TRIGGERING_ACTOR': 'bob', **more})
    assert done.stdout == ('%s\n' % ['--config', 'my settings', *asked] if asked else '') and bool(done.returncode) == (not asked)


@pytest.mark.parametrize('path', WORKFLOWS)
def test_an_example_calls_an_action_that_is_here(path):
    flow = yaml.safe_load(read(path))
    assert 'pull_request_target' not in flow[True]
    assert flow['permissions'] or all(j['permissions'] for j in flow['jobs'].values())
    ours = [s for j in flow['jobs'].values() for s in j['steps'] if s.get('uses', '').startswith('Level5Factory/')]
    assert ours
    for step in ours:
        folder, ref = re.fullmatch(r'Level5Factory/common-agent-infrastructure-operations/(actions/[\w-]+)@(\w+)', step['uses']).groups()
        inputs = yaml.safe_load(read('%s/%s/action.yml' % (ROOT, folder)))['inputs']
        assert ref == 'COMMIT' and set(step.get('with', {})) <= set(inputs)


@pytest.mark.parametrize('path', sorted({*WORKFLOWS, *LAYER}))
def test_an_example_passes_the_scan_that_the_check_action_runs(path):
    for step in re.split(r'(?m)^      - ', read(path))[1:]:
        assert not step.startswith('uses: actions/checkout') or 'persist-credentials: false' in step or 'zizmor: ignore[artipacked]' in step


def test_the_example_settings_are_accepted():
    assert [ln['tag'] for ln in load('actions/release/release.py').settings(ROOT + '/examples/release-lines.toml')['line']] == ['library', 'app']
    cleanup = load('actions/branch-cleanup/branch_cleanup.py')
    path = ROOT + '/examples/branch-cleanup.toml'
    assert cleanup.settings(path) == {**cleanup.DEFAULTS, 'keep': ['release/*'], 'issue_branches': ['held/issue-{number}'], 'expire_only': ['used/*']}
    assert set(tomllib.loads(read(path))) == set(cleanup.DEFAULTS)


def test_the_example_ruleset_asks_for_the_checks_of_the_example_workflow():
    rules = {rule['type']: rule.get('parameters') for rule in json.loads(read(ROOT + '/examples/ruleset.json'))['rules']}
    asked = [check['context'] for check in rules['required_status_checks']['required_status_checks']]
    assert set(asked) == set(load('actions/merge/merge.py').KINDS)
    assert set(asked) < set(yaml.safe_load(read(ROOT + '/examples/checks.yml'))['jobs']['check']['strategy']['matrix']['kind'])
    assert 'pull_request' in rules and rules['pull_request']['required_approving_review_count'] == 0


def test_the_clean_up_of_a_layer_deletes_no_more_than_the_defaults():
    flow = yaml.safe_load(read(ROOT + '/examples/organization-layer/branch-cleanup.yml'))
    given = flow['jobs']['tidy']['steps'][-1]['with']
    cleanup = load('actions/branch-cleanup/branch_cleanup.py')
    assert cleanup.settings('no such file', given['settings']) == cleanup.DEFAULTS
    assert given['dry-run'] == '${{ inputs.dry-run }}'
    assert all(flow[True][start]['inputs']['dry-run']['type'] == 'boolean' for start in ('workflow_call', 'workflow_dispatch'))


def test_the_guides_name_every_setting_and_every_link_leads_somewhere():
    release = load('actions/release/release.py')
    guide = read(ROOT + '/docs/release.md')
    assert not [k for k in {**release.REQUIRED, **release.OPTIONAL, **release.TOP} if k != 'line' and '`%s`' % k not in guide and '`[%s]`' % k not in guide]
    for path in glob.glob(ROOT + '/*.md') + glob.glob(ROOT + '/docs/*.md'):
        text = re.sub(r'(?ms)^````markdown$.*?^````$', '', read(path))  # an outline to copy has the links of its future place
        for link in re.findall(r'\]\((?!https?:)([^)#]+)', text):
            assert os.path.exists(os.path.join(os.path.dirname(path), link)), '%s: %s' % (path, link)


@pytest.mark.parametrize('action, guide', [('review', 'review-and-merge'), ('merge', 'review-and-merge'), ('read', 'reading'), ('check', 'checks'), ('budget', 'budget')])
def test_the_guide_names_every_setting_of_these_actions(action, guide):
    inputs = yaml.safe_load(read('%s/actions/%s/action.yml' % (ROOT, action)))['inputs']
    guide = read('%s/docs/%s.md' % (ROOT, guide))
    secrets = {'claude-code-oauth-token': 'CLAUDE_CODE_OAUTH_TOKEN', 'anthropic-api-key': 'ANTHROPIC_API_KEY',
               'settings': '.github/budgets.toml'}
    assert not [name for name in inputs if '`%s`' % secrets.get(name, name) not in guide]


def test_the_layer_and_the_guide_to_it_fit_together():
    guide = read(ROOT + '/docs/organization-layer.md')
    assert [os.path.basename(path) for path in LAYER] == sorted(re.findall(r'(?m)^   \| `([\w-]+\.yml)` \|', guide))
    for path in CALLED:
        flow = yaml.safe_load(read(path))
        assert 'workflow_call' in flow[True] and 'pull_request_target' not in flow[True] and flow['permissions'] == {}


@pytest.mark.parametrize('guide, workflow', [('organization-layer', 'branch-cleanup'), ('checks', 'code-scanning')])
def test_a_caller_in_a_guide_gives_the_called_job_what_it_needs(guide, workflow):
    callers = [yaml.safe_load(block) for block in re.findall(r'(?m)^```yaml\n(.*?)```', read('%s/docs/%s.md' % (ROOT, guide)), re.S)]
    (caller,) = [flow for flow in callers if 'your-org/shared/.github/workflows/%s.yml@main' % workflow in [job.get('uses') for job in flow['jobs'].values()]]
    layer = yaml.safe_load(read('%s/examples/organization-layer/%s.yml' % (ROOT, workflow)))
    ((name, called),) = layer['jobs'].items()
    assert list(caller['jobs']) == [name] and caller['permissions'] == called['permissions']  # a called workflow cannot have more than its caller


def test_the_scan_runs_when_the_guide_says_and_the_merge_waits_for_it():
    guide = read(ROOT + '/docs/checks.md').split("## GitHub's own code scanning")[1]
    caller = yaml.safe_load(re.search(r'(?s)```yaml\n(.*?)```', guide).group(1))
    (job,) = caller['jobs']
    examples, merge = re.findall('`(code scanning: [^`]+)`', guide), load('actions/merge/merge.py')
    assert merge.required([kind + ': all' for kind in merge.KINDS] + examples) == {'all', job + ' / scan', 'Analyze (python)'}
    ours, layer = (yaml.safe_load(read(ROOT + path)) for path in ('/.github/workflows/code-scanning.yml', '/examples/organization-layer/code-scanning.yml'))
    assert caller[True] == ours[True] == {when: how for when, how in layer[True].items() if when != 'workflow_call'}
    assert set(caller[True]) == {'pull_request', 'push', 'schedule'}
    checks = yaml.safe_load(read(ROOT + '/.github/workflows/review-and-merge.yml'))['env']['CHECKS'].splitlines()
    assert 'code scanning: %s' % list(ours['jobs'])[0] in checks


@pytest.mark.parametrize('files, more, languages', [
    (['a.md'], '', 'actions'), (['a.md', 'src/b.py'], '', 'actions,python'), (['b.py'], 'ruby', 'actions,python,ruby')])
def test_the_code_scanning_of_a_layer_finds_the_languages(tmp_path, files, more, languages):
    job = yaml.safe_load(read(ROOT + '/examples/organization-layer/code-scanning.yml'))['jobs']['scan']
    assert job['permissions'] == {'contents': 'read', 'security-events': 'write'} and job['if'] == '${{ !github.event.repository.private }}'
    for name in files:
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text('')
    subprocess.run('git init -q . && git add .', shell=True, cwd=tmp_path, check=True)
    assert [step['uses'].split('@')[0] for step in job['steps'][-2:]] == ['github/codeql-action/init', 'github/codeql-action/analyze']
    (script,) = [step['run'] for step in job['steps'] if 'run' in step]
    assert '${{' not in script
    subprocess.run(['bash', '-e', '-c', script], cwd=tmp_path, check=True, env={**os.environ, 'MORE': more, 'GITHUB_OUTPUT': str(tmp_path / 'out')})
    assert read(tmp_path / 'out') == 'languages=%s\n' % languages


def test_other_peoples_actions_are_at_one_version_everywhere_and_dependabot_raises_them_all():
    versions, folders = {}, set()
    for path in ACTIONS + LAYER + glob.glob(ROOT + '/examples/*.yml') + glob.glob(ROOT + '/.github/workflows/*.yml'):
        for action, version in re.findall(r'(?m)^\s*(?:- )?uses: (?!Level5Factory/)([\w.-]+/[\w.-]+)\S*@(.+)$', read(path)):
            versions.setdefault(action, set()).add(version)
            folders.add(os.path.relpath(os.path.dirname(path), ROOT))
    assert 'github/codeql-action' in versions  # its parts work together only at one version
    assert not {action: found for action, found in versions.items() if len(found) > 1}
    assert all(re.fullmatch(r'[0-9a-f]{40} # v[\d.]+', *found) for found in versions.values())
    (settings,) = yaml.safe_load(read(ROOT + '/.github/dependabot.yml'))['updates']
    assert settings['ignore'] == [{'dependency-name': 'Level5Factory/*'}] and [group['patterns'] for group in settings['groups'].values()] == [['*']]
    looked_at = {'.github/workflows' if one == '/' else one.strip('/') for one in settings['directories']}
    assert not {folder for folder in folders if not any(fnmatch.fnmatch(folder, one) for one in looked_at)}


def test_the_form_for_a_tool_and_the_guide_to_it_fit_together():
    form = yaml.safe_load(read(ROOT + '/.github/ISSUE_TEMPLATE/tool-request.yml'))
    guide = read(ROOT + '/docs/recurring-issues.md')
    questions = questions_of(form)
    assert form['name'] and form['description'] and 'starts with `%s`' % form['title'] in guide and 'in%3Atitle+%22tool+request%22' in guide
    rule = re.search(r'(?s)```markdown\n(.*?)```', guide).group(1)  # copied into other projects, where it stands alone
    assert 'docs/recurring-issues.md' in rule and 'public' in rule and 'name no project' in rule and 'three checks' in rule and 'docs/going-public.md' in rule
    assert len(questions) == 4 and 'It has four questions: %s Only the first one ' % ' '.join(q['attributes']['label'] for q in questions) in guide
    assert [q.get('validations', {}).get('required', False) for q in questions] == [True, False, False, False]


def questions_of(form):
    return [part for part in form['body'] if part['type'] != 'markdown']


@pytest.mark.parametrize('path', FORMS)
def test_a_form_is_one_that_github_accepts(path):
    form = yaml.safe_load(read(path))  # the rules are those of GitHub's "Common validation errors when creating issue forms"
    assert set(form) <= {'name', 'description', 'title', 'labels', 'body'} and len(form['name']) > 3 and form['description']
    asked = questions_of(form)
    assert asked and all(set(part) <= {'type', 'id', 'attributes', 'validations'} for part in form['body'])
    assert {part['type'] for part in form['body']} <= {'markdown', 'input', 'textarea', 'dropdown', 'checkboxes'}
    for name in ([part['id'] for part in asked if 'id' in part], [part['attributes']['label'] for part in asked]):
        assert len(set(name)) == len(name) and all(isinstance(n, str) for n in name)
    assert not [part for part in asked if re.search(r'(?i)password|token|secret|key', part['attributes']['label'])]
    assert 'body can read this issue' in form['body'][0]['attributes']['value']  # the first thing that a visitor sees


def test_the_general_forms_fit_any_repository_and_the_guide_brings_all_of_them():
    guide = read(ROOT + '/docs/issue-forms.md')
    organization, project = [tomllib.loads(block)['forms'] for block in re.findall(r'(?ms)^ *```toml\n(.*?)```', guide)]
    assert organization['files'] == GENERAL and project['files'] == [*GENERAL[:-1], '.github/ISSUE_TEMPLATE/config.yml']
    assert sorted(FORMS) == sorted(ROOT + '/' + path for path in [*GENERAL[:-1], '.github/ISSUE_TEMPLATE/tool-request.yml'])
    for path in GENERAL:
        # a number would name an issue to the review and the merge, which also read what a comment hides
        assert not re.search(r'(?i)https?:|\]\(|level5factory|@\w|#\d|docs/', read('%s/%s' % (ROOT, path))), '%s: wrong in another repository' % path
    names = [yaml.safe_load(read(path))['name'] for path in FORMS]
    assert len(set(names)) == len(names)


def test_the_readme_leads_to_every_guide():
    readme = read(ROOT + '/README.md')
    assert not [path for path in glob.glob(ROOT + '/docs/*.md') if '(docs/%s)' % os.path.basename(path) not in readme]
    assert readme.index('## Try it') < readme.index('## The tools') and '/issues/new/choose)' in readme and '/security/policy)' in readme


def test_no_file_names_another_repository_of_the_same_owner():
    files = subprocess.run(['git', '-C', ROOT, 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], capture_output=True, check=True, text=True).stdout.split('\0')
    named = set()
    for file in files:  # of any kind, but not the tests, which hold invented names
        if os.path.isfile(os.path.join(ROOT, file)) and not file.startswith('tests/'):
            with open(os.path.join(ROOT, file), 'rb') as f:
                named |= {(file, name.lower()) for name in re.findall(r'(?i)\blevel5factory/([\w.-]*[\w-])', f.read().decode(errors='replace'))}
    assert len(named) > 10 and {name for _, name in named} == {
        'common-agent-infrastructure-operations', 'agent-cognition', 'agent-verifier'}  # the last two are public programs that a guide tells strangers to install


def test_the_readme_lists_every_tool_and_says_when_it_does_not_fit():
    section = read(ROOT + '/README.md').split('\n## The tools\n')[1].split('\n## ')[0]
    heads = re.findall(r'(?m)^\| Tool \|.*', section)
    assert heads and set(heads) == {'| Tool | What it does | Use something else if | Kind |'}
    rows = [[cell.strip() for cell in row.strip('|').split('|')] for row in re.findall(r'(?m)^\| \[.*', section)]
    assert all(len(row) == 4 and all(row) for row in rows)
    guides = {os.path.relpath(path, ROOT) for path in glob.glob(ROOT + '/docs/*.md')}
    assert not guides - set(re.findall(r'\]\((docs/[^)#]+)', section))  # so no row can get lost
    text = ''.join(read('%s/%s' % (ROOT, path)) for row in rows for path in re.findall(r'^\[[^]]+\]\((docs/[^)]+)\)', row[0]))
    text += ''.join(read('%s/%s' % (ROOT, path)) for path in sorted(set(re.findall(r'\(\.\./(examples/[\w./-]+\.yml)\)', text))))
    # a tool counts as listed if a guide in the list names it, or an example that this guide has copied
    tools = [os.path.relpath(path, ROOT) for kind in ('actions/*/action.yml', 'tools/*.py', 'coordination/*.py') for path in glob.glob('%s/%s' % (ROOT, kind))]
    names = {re.sub(r'/action\.yml$|^(tools|coordination)/', '', path) for path in tools}
    assert not sorted(name for name in names if not re.search(r'(?<![\w-])%s(?![\w-])' % re.escape(name), text))
