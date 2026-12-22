"""The parts that no other test runs: the actions, the workflows and the examples."""
import glob
import os
import re
import tomllib

import pytest
import yaml
from conftest import ROOT, load

ACTIONS = sorted(glob.glob(ROOT + '/actions/*/action.yml'))
WORKFLOWS = sorted(glob.glob(ROOT + '/examples/*.yml'))


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


@pytest.mark.parametrize('path', ACTIONS)
def test_an_action_puts_no_expression_into_a_script(path):
    action = yaml.safe_load(read(path))
    assert action['name'] and action['description'] and all(i['description'] for i in action['inputs'].values())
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


@pytest.mark.parametrize('path', WORKFLOWS)
def test_an_example_calls_an_action_that_is_here(path):
    flow = yaml.safe_load(read(path))
    assert 'pull_request_target' not in flow[True] and flow['permissions']
    ours = [s for j in flow['jobs'].values() for s in j['steps'] if s['uses'].startswith('Level5Factory/')]
    assert ours
    for step in ours:
        folder, ref = re.fullmatch(r'Level5Factory/common-agent-infrastructure-operations/(actions/[\w-]+)@(\w+)', step['uses']).groups()
        inputs = yaml.safe_load(read('%s/%s/action.yml' % (ROOT, folder)))['inputs']
        assert ref == 'COMMIT' and set(step.get('with', {})) <= set(inputs)


def test_the_example_settings_are_accepted():
    assert [ln['tag'] for ln in load('actions/release/release.py').settings(ROOT + '/examples/release-lines.toml')['line']] == ['library', 'app']
    cleanup = load('actions/branch-cleanup/branch_cleanup.py')
    path = ROOT + '/examples/branch-cleanup.toml'
    assert cleanup.settings(path) == {**cleanup.DEFAULTS, 'keep': ['release/*'], 'issue_branches': ['held/issue-{number}'], 'expire_only': ['used/*']}
    assert set(tomllib.loads(read(path))) == set(cleanup.DEFAULTS)


def test_the_guides_name_every_setting_and_every_link_leads_somewhere():
    release = load('actions/release/release.py')
    guide = read(ROOT + '/docs/release.md')
    assert not [k for k in {**release.REQUIRED, **release.OPTIONAL, **release.TOP} if k != 'line' and '`%s`' % k not in guide and '`[%s]`' % k not in guide]
    for path in glob.glob(ROOT + '/*.md') + glob.glob(ROOT + '/docs/*.md'):
        for link in re.findall(r'\]\((?!https?:)([^)#]+)', read(path)):
            assert os.path.exists(os.path.join(os.path.dirname(path), link)), '%s: %s' % (path, link)


@pytest.mark.parametrize('action, guide', [('review', 'review-and-merge'), ('merge', 'review-and-merge'), ('check', 'checks'), ('budget', 'budget')])
def test_the_guide_names_every_setting_of_these_actions(action, guide):
    inputs = yaml.safe_load(read('%s/actions/%s/action.yml' % (ROOT, action)))['inputs']
    guide = read('%s/docs/%s.md' % (ROOT, guide))
    secrets = {'claude-code-oauth-token': 'CLAUDE_CODE_OAUTH_TOKEN', 'anthropic-api-key': 'ANTHROPIC_API_KEY',
               'github-token': 'BILLING_TOKEN', 'anthropic-admin-key': 'ANTHROPIC_ADMIN_KEY', 'settings': '.github/budgets.toml'}
    assert not [name for name in inputs if '`%s`' % secrets.get(name, name) not in guide]


def test_the_workflows_in_the_guide_to_layers_are_sound():
    flows = [yaml.safe_load(re.sub('(?m)^   ', '', block) if block.startswith('   ') else block)
             for block in re.findall(r'```yaml\n(.*?)```', read(ROOT + '/docs/organization-layer.md'), re.S)]
    ours, theirs = flows
    assert ours['jobs']['tidy']['permissions'] == theirs['permissions']  # a called workflow cannot have more than its caller
    folder = re.search(r'operations/(actions/[\w-]+)@COMMIT', str(ours)).group(1)
    assert os.path.isfile('%s/%s/action.yml' % (ROOT, folder))
