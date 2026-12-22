import json
import os
import re
import shlex
import shutil
import sys
import tomllib

import pytest
import yaml
from conftest import ROOT, load

models = load('tools/models.py')
EXAMPLE = ROOT + '/examples/models.toml'
RULES = {  # the same work in a file of another layout
    'scale': {'1': 'easy', '2': 'usual', '3': 'hard'},
    'phases': [{'name': 'Make', 'parts': [{'id': '2.1', 'who': {'lead': 'planner', 'help': ['builder']}, 'gate': ['builder'], 'sizes': {'idea': '2', 'work': '1'}, 'next': [{'to': '3.1'}]}]},
               {'name': 'Ship', 'parts': [{'id': '3.1', 'who': {'lead': 'builder'}, 'gate': ['robot'], 'sizes': {'idea': '1', 'work': '1'}}]}],
    'counted': ['2.1'], 'map': {'1': {'model': 'small'}, '3': {'model': 'large', 'effort': 2}, '2b': {'model': 'odd', 'above': '2', 'use_for': 'Proofs'}}, 'changes': []}
LINKED = '''parts = ["idea", "work"]
levels = { from = "rules.yaml#scale" }
issues_at = { raise = { from = "rules.yaml#counted" } }
[models]
lab = { from = "rules.yaml#map" }
[steps]
from = "rules.yaml#phases"
keys = { levels = "sizes", roles = "who", decide = "gate" }
"3.1".roles.also = "guest"
"4.1".levels = "3,1"
[issues]
from = "issues.json"
keys = { id = "number", levels = "sizes" }
[notes]
from = "rules.yaml#changes"
keys = { id = "about", text = "change" }
every = "scale"
'''


@pytest.fixture
def said(tmp_path, monkeypatch, capsys):
    """What the command prints, and what it ends with: the example settings, unless there are others."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'plans').mkdir()
    (tmp_path / 'plans/exceptions.yaml').write_text('[]')
    (tmp_path / 'plans/issues.yaml').write_text('issues: [{number: 7, effort: {think: top, do: low}}, {number: 8}]')
    (tmp_path / 'agents').mkdir()
    (tmp_path / 'agents/template.md').write_text('# {mark}\nname = "{agent}"\nmodel = "{model}"\neffort = "{effort}"\nWork at {level}, {other}.\n')

    def run(*args, settings=None):
        models.read.cache_clear()
        if settings is None:
            shutil.copy(EXAMPLE, 'models.toml')
        else:
            (tmp_path / 'models.toml').write_text(settings)
        code = models.main(list(args))
        got = capsys.readouterr()
        assert bool(got.err) == (code == 2) and not (got.out and code == 2)
        return code, got.out + got.err

    return run


@pytest.fixture
def ask(said):
    """The levels that it names, such as `top low` for two conversations, and why."""
    def run(question, **more):
        code, out = said(*shlex.split(question), **more)
        assert code == 0, out
        answer = json.loads(out)
        parts = [one['for'] for one in answer['conversations']]
        assert parts in ([], ['think and do'], ['think', 'do'], ['do'])
        return ' '.join(one['level'] for one in answer['conversations']), answer['why']
    return run


@pytest.mark.parametrize('question, levels', [
    ('release --role builder', 'low'),  # as the step says
    ('release --role builder top,top', 'low'),  # where issues do not count
    ('design --role planner', 'high'),
    ('design --role planner low,top', 'high'),  # what is hard to do is not hard to work out
    ('design --role planner low,low top,low', 'top'),  # the hardest of several
    ('review --role reviewer low,top', 'top'),  # what was hard to do is hard to judge
    ('build --role builder top,low', 'top low'),  # a plan, and then a new conversation
    ("build --role builder 'low, high'", 'high'),
    ('build --role builder low,medium medium,low', 'medium'),
    ('build --role builder 7', 'top low'),  # from the file
    ('build --role builder 7 low,medium', 'top medium'),
    ('build --role planner top,low', 'top'),  # only the lead makes a plan of its own
    ('build --role builder', 'medium'),
    ('release --role builder --decides', 'high'),  # whoever decides
    ('review --role reviewer low,top --decides', 'top'),
    ("build --role builder low,low --after 'tests failed'", 'low'),
    ("build --role builder top,low --after 'tests failed' --failed do", 'low'),  # the plan stands
    ("build --role builder low,low --after 'tests failed twice'", 'medium'),
    ("build --role builder high,low --after 'tests failed twice' --failed do", 'medium'),
    ("build --role builder high,low --after 'tests failed twice' --failed think", 'top low'),
    ("build --role builder low,high --after 'tests failed twice' --failed think", 'top'),  # one conversation does both
    ("design --role reviewer --after 'tests failed twice'", 'high'),  # whoever judges it did not fail
    ("build --role builder high,high --after 'tests failed twice' --decides", 'top'),  # it failed at high, and decides
    ("build --role builder low,low --after 'tests failed twice' --decides", 'top'),
    ("build --role planner high,high --after 'tests failed twice' --decides", 'high'),
    ("release --role builder --after incident", 'high'),
    ("release --role reviewer --after incident", 'high'),  # takes no part, so it is there for that
])
def test_the_level_for_a_question(ask, question, levels):
    assert ask(question)[0] == levels


def test_it_says_why(ask):
    assert ask('release --role builder')[1] == 'release has think low and do low'
    assert ask('release --role builder low,low')[1].endswith(', and issues do not count here')
    assert ask('design --role planner')[1].endswith(', and a harder issue could raise that')
    assert ask('design --role planner top,low')[1].endswith(', but what it works on takes top')
    assert ask('design --role reviewer')[1] == 'design has think high and do low, and a harder issue could raise that'
    assert ask('release --role builder --decides')[1].endswith('; whoever decides something gets at least high')
    assert ask('build --role builder top,low')[1] == 'these are the levels of the issue; a plan first, and then a new conversation that carries it out'
    assert ask("build --role builder top,low --after 'tests failed twice' --failed do")[1].endswith('; the plan stands; tests failed twice raises do')
    assert ask("design --role reviewer --after 'tests failed twice'")[1].endswith('; reviewer decides on what others did, so nothing is raised')
    assert ask("release --role builder --after incident")[1].endswith('; whoever decides something gets at least high')
    level, why = ask('build --role builder low,low --after flood')
    assert level == 'low' and why.endswith('; nothing is set for flood, so it changes nothing')


def test_it_may_start_nothing(ask):
    assert ask('release --role owner') == ('', 'owner needs no model')
    for more in ('', ' --decides'):
        assert ask("build --role builder top,top --after 'tests failed twice'" + more) == ('', 'no model is above the one that failed: split the issue')


def test_a_lead_that_decides_after_its_own_failure_goes_up(ask):
    with open(EXAMPLE, encoding='utf-8') as f:
        text = f.read().replace('raise = true,', 'raise = true, decide = ["builder", "planner"],')
    assert ask("build --role builder high,high --after 'tests failed twice'", settings=text)[0] == 'top'
    assert ask("build --role planner high,high --after 'tests failed twice'", settings=text)[0] == 'high'


def test_the_answer_is_the_one_in_the_guide(said):
    with open(ROOT + '/docs/models.md', encoding='utf-8') as f:
        guide = f.read()
    question, answer = re.search(r'\$ python3 tools/models\.py (.*)\n(.*)\n', guide).groups()
    assert said(*question.split()) == (0, answer + '\n')
    with open(EXAMPLE, encoding='utf-8') as f:
        example = tomllib.loads(f.read())
    assert set(example) == set(models.KNOWN) and set(example['issues_at']) == set(models.COUNT)
    assert not [key for key in [*models.KNOWN, *models.COUNT] if not re.search(r'`(\[%s(\.VENDOR)?\]|%s)`' % (key, key), guide)]


def test_each_vendor_has_as_many_models_as_it_likes(ask, said):
    def named(question, **more):
        return [(one['vendor'], one['model'], one['effort']) for one in json.loads(said(*question.split(), **more)[1])['conversations']]

    quick, strong = ('second-lab', 'quick', None), ('second-lab', 'strong', None)
    assert named('build --role builder top,low --vendor second-lab') == [strong, quick]
    assert named('build --role builder medium,low --vendor second-lab') == [quick]  # two would be the same one
    assert 'both parts have the same model' in ask('build --role builder medium,low --vendor second-lab')[1]
    assert ask("build --role builder high,high --vendor second-lab --after 'tests failed twice'")[0] == ''
    code, out = said('release', '--role', 'builder', '--vendor', 'third-lab')
    assert code == 2 and 'no models of third-lab' in out
    mixed = 'levels = ["a", "b"]\nsteps = { x = { levels = "a,a" }, y = { levels = "b,a" } }\nmodels.one = { a = { model = "m", vendor = "two" } }\n'
    assert named('x', settings=mixed) == [('two', 'm', None)]
    code, out = said('y', settings=mixed)
    assert code == 2 and 'no model of one for level b' in out


def test_rules_and_models_can_stay_in_other_files(said, tmp_path):
    def run(*args, **more):
        (tmp_path / 'rules.yaml').write_text(yaml.safe_dump({**RULES, **more}))
        code, out = said(*args, settings=LINKED)
        return json.loads(out) if code == 0 else out

    (tmp_path / 'issues.json').write_text('{"open": [{"title": "\\ud83d\\ude00", "number": "A-1", "sizes": {"idea": "2b", "work": "1"}}]}')
    assert [one['level'] for one in run('2.1', '--role', 'planner', 'A-1')['conversations']] == ['2b']
    assert run('3.1', '--role', 'guest') == {'conversations': [{'for': 'idea and work', 'level': '1', 'vendor': 'lab', 'model': 'small', 'effort': None, 'agent': None}],
                                            'why': '3.1 has idea 1 and work 1'}
    assert [one['level'] for one in run('4.1')['conversations']] == ['3']  # a step beside those of the file
    assert run('2.1', '--role', 'planner')['conversations'][0]['effort'] is None  # 2 has no model, and 2b comes next
    changes = [{'about': about, 'change': 'x' + about} for about in ('2', '2.1', '2.1', '2.1.sizes', '2.10', '3', 'scale.1', 'scaled')]
    assert run('2.1', '--role', 'planner', changes=changes)['why'].split('; ')[1:] == [
        'not taken into account, %s: x%s' % (about, about) for about in ('2', '2.1', '2.1', '2.1.sizes', 'scale.1')]
    assert 'holds something without `about`' in run('2.1', '--role', 'planner', changes=['2.1: harder'])
    assert 'holds something without `id`' in run('2.1', '--role', 'planner', phases=[*RULES['phases'], 5])
    part = RULES['phases'][0]['parts'][0]
    assert 'here `id` is missing, and what stands beside it has one: {"name": "2.2"}' in run('2.1', '--role', 'planner', phases=[{'parts': [part, {'name': '2.2'}]}, RULES['phases'][1]])
    inside = [{'id': '2', 'parts': [part]}, RULES['phases'][1]]  # an entry within an entry
    assert [one['level'] for one in run('2.1', '--role', 'planner', phases=inside)['conversations']] == ['2']
    assert run('2.1', '--role', 'planner', changes=[{'about': '3', 'more': [{'about': '2.1', 'change': 'harder'}]}])['why'].endswith('; not taken into account, 2.1: harder')
    assert 'put `about: 2.1` into quotes' in run('2.1', '--role', 'planner', changes=[{'about': 2.10, 'change': 'x'}])
    assert 'two entries with the same name' in run('2.1', '--role', 'planner', phases=RULES['phases'] * 2)
    (tmp_path / 'rules.yaml').write_text('scale: [')
    code, out = said('2.1', settings=LINKED)
    assert code == 2 and 'rules.yaml: ' in out
    (tmp_path / 'rules.yaml').write_text(yaml.safe_dump(RULES))
    code, out = said('2.1', settings=LINKED.replace('#scale', '#scales'))
    assert code == 2 and 'rules.yaml has no `scales`' in out
    one = LINKED.replace('"4.1".levels = "3,1"', '"4.1".from = "one.toml#steps.last"')
    (tmp_path / 'one.toml').write_text('steps.last = { levels = "3,1", why = "x" }')
    assert '"level": "3"' in said('4.1', settings=one)[1]  # one entry from a file of its own
    for own in ({'9': {'model': 'x'}}, {'9': {'model': 'x', 'above': '7'}}, {'9': {'model': 'x', 'above': '2'}}):
        assert 'names one of these under `above`' in run('2.1', '--role', 'planner', map={**RULES['map'], **own})


@pytest.mark.parametrize('args, reason', [
    ('ship --role builder', 'There is no step ship'),
    ('build top,low', 'Say with --role who does it: builder, planner, checks'),
    ('build top,low --role bulider', 'No step has the role bulider'),
    ('design --role builder', 'builder takes no part in design'),
    ('build --role builder top', 'There is no `top` under [issues]. Give its two levels, such as top,low'),
    ('build --role builder 8', '8 needs two levels, think and do, each one of low, medium, high, top'),
    ('build --role builder top,low,low', 'needs two levels'),
    ('build --role builder top,Low', 'needs two levels'),
    ('build --role builder top,low --failed all', '--failed is think or do'),
    ('build --role builder top,low --after twice', 'Say with --failed'),
])
def test_it_never_guesses(said, args, reason):
    code, out = said(*[{'twice': 'tests failed twice'}.get(arg, arg) for arg in args.split()])
    assert code == 2 and reason in out


@pytest.mark.parametrize('old, new, reason', [
    ('{ model = "small" }', '{ effort = "low" }', 'no `model` that can be used'),
    ('{ model = "small" }', '{ model = "" }', 'no `model` that can be used'),
    ('{ model = "small" }', '{ model = ["a"] }', 'no `model` that can be used'),
    ('{ model = "small" }', '{ model = "small", effort = true }', 'no `effort` that can be used'),
    ('{ model = "small" }', '"small"', 'not laid out as docs/models.md says'),
    ('levels = ["low", "medium", "high", "top"]', '', 'has no setting `levels`'),
    ('replace = ["build"]', 'replace = ["built"]', 'There is no step built'),
    ('decide_at_least = "high"', 'decide_at_least = "hihg"', '`decide_at_least` is none of low, medium, high, top'),
    ('decide = ["builder", "planner"]', 'decide = ["bulider"]', 'No step has the role bulider'),
    ('raise_by_both =', 'raise_by_all =', 'there is no setting `raise_by_all`'),
    ('decide_at_least =', 'decides =', 'there is no setting `decides`'),
    ('decide = "checks" }\nreview', 'decides = "checks" }\nreview', 'there is no setting `decides`'),
    ('levels = [', 'levels = ', 'models.toml: '),
    ('levels = [', 'from = "x.toml"\nlevels = [', 'there is no setting `from`'),
    ('effort = "medium" }', 'efort = "medium" }', 'there is no setting `efort`'),
    ('levels = "effort"', 'levls = "effort"', 'there is no setting `levls`'),
    ('every =', 'evry =', 'there is no setting `evry`'),
    ('text = "change"', 'txt = "change"', 'there is no setting `txt`'),
    ('template =', 'templat =', 'there is no setting `templat`'),
    ('keys = { id = "step", text = "change" }', '', '[notes] needs both `from` and `keys`'),
    ('[agents.first-lab]', '[agents.first]', 'has no models of first.'),
])
def test_wrong_settings_get_a_reason(said, old, new, reason):
    with open(EXAMPLE, encoding='utf-8') as f:
        text = f.read()
    assert old in text
    code, out = said('release', '--role', 'builder', settings=text.replace(old, new, 1))
    assert code == 2 and reason in out


def test_files_for_agents(said, tmp_path, monkeypatch):
    folder = tmp_path / 'agents'
    assert said('--agents', '--check') == (1, ''.join('agents/level-%s.md: out of date\n' % level for level in ('low', 'medium', 'high', 'top')))
    assert len(os.listdir(folder)) == 1
    assert said('--agents')[1].count(': written\n') == 4
    assert said('--agents') == said('--agents', '--check') == (0, '')
    assert (folder / 'level-high.md').read_text() == '# %s\nname = "level-high"\nmodel = "large"\neffort = "high"\nWork at high, {other}.\n' % (models.MARK % 'first-lab')
    assert 'effort' not in (folder / 'level-low.md').read_text()
    (folder / 'level-high.md').write_bytes((folder / 'level-high.md').read_bytes().replace(b'\n', b'\r\n'))  # as git does on some computers
    assert said('--agents', '--check')[0] == 0

    monkeypatch.setattr(models.glob, 'glob', lambda pattern: [str(path).replace(str(tmp_path) + '/', '').replace('/', '\\') for path in tmp_path.glob(pattern)])
    monkeypatch.setattr(models.os, 'sep', '\\')  # as on Windows
    assert said('--agents', '--check') == (0, '')
    monkeypatch.undo()
    monkeypatch.chdir(tmp_path)

    with open(EXAMPLE, encoding='utf-8') as f:
        less = f.read().replace('low = { model = "small" }', '')
    assert said('--agents', '--check', settings=less) == (1, 'agents/level-low.md: its level has no model any more, so delete it\n')
    (folder / 'level-low.md').write_bytes(b'mine \xe9')
    assert said('--agents', '--check', settings=less) == (0, '')
    (folder / 'level-top.md').unlink()
    code, out = said('--agents')  # what somebody else wrote stays, and nothing else is written
    assert code == 2 and 'Somebody else wrote agents/level-low.md' in out
    assert (folder / 'level-low.md').read_bytes() == b'mine \xe9' and not (folder / 'level-top.md').exists()

    assert said('--agents', settings=less.replace('"agents/level', '"new/folder/level'))[0] == 0 and (tmp_path / 'new/folder/level-top.md').exists()
    assert 'has no [agents.second-lab]' in said('--agents', '--vendor', 'second-lab')[1]
    two = less + '[agents.second-lab]\nfiles = "both/%s-{level}.md"\ntemplate = "agents/template.md"\n'
    two = two.replace('"agents/level-{level}.md"', '"both/{level}.md"')
    for vendor in ('first-lab', 'second-lab') * 2:  # the files of one are not left over from the other, although their names fit
        assert said('--agents', '--vendor', vendor, settings=two % 'second')[0] == 0
    assert said('--agents', '--check', settings=two % 'second') == (0, '')
    shutil.rmtree(tmp_path / 'both')
    assert said('--agents', settings=two % 'second')[1].count(': written\n') == 5  # those of all vendors
    (tmp_path / 'both/second-top.md').unlink()
    assert said('--agents', '--check', settings=two % 'second') == (1, 'both/second-top.md: out of date\n')
    assert said('--agents', '--check', '--vendor', 'first-lab', settings=two % 'second') == (0, '')
    code, out = said('--agents', '--vendor', 'second-lab', settings=two.replace('%s-', ''))
    assert code == 2 and 'Somebody else wrote both/medium.md, both/top.md' in out
    assert 'Two levels have the file' in said('--agents', settings=less.replace('level-{level}', 'level'))[1]
    assert 'has no [agents.first-lab]' in said('--agents', settings=less.split('[agents')[0])[1]
    (folder / 'template.md').write_text('{model}')
    assert 'has no {mark}' in said('--agents')[1]


def test_without_pyyaml_the_files_can_be_json(said, tmp_path, monkeypatch):
    (tmp_path / 'rules.yaml').write_text(json.dumps(RULES))
    monkeypatch.setitem(sys.modules, 'yaml', None)
    assert '"model": "small"' in said('3.1', '--role', 'builder', settings=LINKED)[1]
    (tmp_path / 'rules.yaml').write_text('scale: [1]')
    code, out = said('3.1', '--role', 'builder', settings=LINKED)
    assert code == 2 and 'rules.yaml: without PyYAML it has to be JSON, and it is not: ' in out


@pytest.mark.parametrize('args', [(), ('--check',), ('build', '--agents')])
def test_it_needs_one_question(said, args):
    with pytest.raises(SystemExit) as end:
        said(*args)
    assert end.value.code == 2
