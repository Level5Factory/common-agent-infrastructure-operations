"""tools/report_check.py: the parts a report needs, by default and by settings."""
from pathlib import Path

from conftest import ROOT, load

rc = load('tools/report_check.py')
DEF = rc.load(defaults_only=True)

FULL = '''**The question** is why the job stopped, since the queue waits on it.

**What I ran:** the job again.

| run | result |
| --- | --- |
| 1 | stopped at step 3 |

**What was decided:** raise the limit.

**What it changes:** the job ends.
'''


def test_a_full_report_passes_and_each_missing_part_is_named():
    assert rc.findings(FULL, DEF) == []
    assert rc.findings(FULL.replace('**What was decided:** raise the limit.', ''), DEF) == ['the text lacks what was decided']
    assert rc.findings('Nothing here.', DEF) == ['the text lacks ' + ', '.join(n for n, _ in DEF[1])]


def test_items_share_the_text_before_the_first_heading_and_say_what_they_are():
    text = FULL.replace('**What it changes:** the job ends.', '') + '''
## First
**What it changes:** the job ends.

## Second
<!-- item: answer -->
The records are on the issue.

## Third
<!-- item: guess -->
'''
    out = rc.findings(text, DEF)
    assert out == ["item \"Third\" says it is a 'guess', which is not one of report, acknowledgement, answer, list, no result, plan, question, status"]
    assert rc.findings('<!-- check: no result -->\nThanks.', DEF) == []
    assert rc.findings('<!-- check: supplement -->\n## More\nA line.', DEF) == []


def test_settings_set_the_first_line_and_the_parts(tmp_path):
    settings = tmp_path / 'r.toml'
    settings.write_text((Path(ROOT) / 'examples' / 'report-check.toml').read_text())
    conf = rc.load(str(settings))
    assert rc.findings('Ref 0102-03\n' + FULL, conf) == []
    assert rc.findings(FULL, conf) == [r'the first line does not match ^Ref \d{4}-\d{2}\b']
    bad = tmp_path / 'bad.toml'
    bad.write_text('colour = "red"\n')
    try:
        rc.load(str(bad))
        raise AssertionError('an unknown key passed')
    except ValueError as e:
        assert 'colour' in str(e)


def test_the_command_line(tmp_path, capsys):
    good, bad = tmp_path / 'good.md', tmp_path / 'bad.md'
    good.write_text(FULL)
    bad.write_text('Nothing here.')
    assert rc.main(['--settings', str(tmp_path / 'none.toml'), str(good)]) == 2
    assert rc.main([str(good)]) == 0
    assert rc.main([str(good), str(bad)]) == 1
    assert 'bad.md: the text lacks' in capsys.readouterr().out
    assert rc.main([]) == 2 and rc.main(['--help']) == 0


def test_code_blocks_hold_no_headings_or_tags_and_odd_kinds_are_named():
    fenced = FULL + '\n```\n## Not an item\n<!-- check: supplement -->\n```\n'
    assert rc.findings(fenced, DEF) == []
    assert rc.findings('Text with `<!-- check: supplement -->` inside.', DEF) != []
    odd = rc.findings(FULL + '\n## Extra\n<!-- item: step2 -->\n', DEF)
    assert odd and "'step2'" in odd[0]
    assert rc.findings(FULL + '\n## Extra\n<!-- item: Answer -->\n', DEF) == []


def test_bad_input_exits_2(tmp_path, capsys):
    good = tmp_path / 'good.md'
    good.write_text(FULL)
    bad = tmp_path / 'bad.toml'
    bad.write_text('[[part]]\nname = "x"\n')
    assert rc.main([str(tmp_path / 'missing.md')]) == 2
    assert rc.main(['-x', str(good)]) == 2
    assert rc.main(['--settings=' + str(bad), str(good)]) == 2
    assert rc.main([str(good), '--help']) == 0
