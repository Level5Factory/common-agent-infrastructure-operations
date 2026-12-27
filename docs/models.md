# A model and effort for each step

Hard thinking needs a strong model, and much of the rest does not. `tools/models.py` says which model and effort a piece of work gets, from two levels: how hard it is to work out what to do, and how hard it is to do it. So a strong model can plan a difficult change and a small one can carry it out.

```sh
$ python3 tools/models.py build top,low --role builder
{"conversations": [{"for": "think", "level": "top", "vendor": "first-lab", "model": "largest", "effort": "high", "agent": "level-top"}, {"for": "do", "level": "low", "vendor": "first-lab", "model": "small", "effort": null, "agent": "level-low"}], "why": "these are the levels of the issue; a plan first, and then a new conversation that carries it out"}
```

It asks no model and no network, and knows no vendor, model, step or role by itself: all of these come from your settings. It needs Python 3.11 or later, and [PyYAML](https://pypi.org/project/PyYAML/) if one of your files is YAML.

## Set it up

1. Copy the script into your project, or mount this repository as a submodule, at a fixed commit.
2. Copy [`examples/models.toml`](../examples/models.toml) to `models.toml` at the top of your repository, and put in your own levels, models, steps and roles.
3. Give your issues their two levels, for example as labels.
4. Tell your agents to ask before they start a conversation or hand work to another agent. Changing the model in the middle costs more, because the new one reads everything again.

## Ask

| Part of the question | What it is |
| --- | --- |
| `STEP` | A step under `[steps]` |
| `ISSUE` | What the step works on, as often as you need: the two levels of an issue, such as `high,low`, or its name in the file under `[issues]`. Of several, the highest levels count |
| `--role` | Who does it. Needed if the step names roles |
| `--after` | What went wrong before, by its name under `[after]` |
| `--failed` | Which part was wrong, `think` or `do`. With `do`, the plan stands and only the second conversation starts again |
| `--decides` | The role decides something here that the settings don't say |
| `--vendor` | Whose models. Unless set, those that come first under `[models]` |
| `--settings` | Another file than `models.toml` |

The answer is one line, always in the same order:

- **One or two conversations.** Two mean a plan first, and then a new conversation that carries it out. `effort` and `agent` are `null` if there is none.
- **None.** Nothing is to be started, and `why` says what to do instead.
- **An error,** which ends with 2. The question or a file is wrong. It never guesses a model.

## How it decides

1. It starts from the two levels of the step. Issues change them only at the steps under `[issues_at]`.
2. One conversation works at the higher of the two. At a step under `replace`, the lead gets two conversations if thinking is harder than doing, unless the lead also decides there or both would have the same model and effort.
3. Whoever decides something gets at least `decide_at_least`: the roles under `decide`, and a role that comes to a step only because something went wrong.
4. After a failure with `raise`, the part that failed goes to the next level that has another model or effort. The lead goes up also if it decides something. Any other role that decides stays where it is, because it was the work of others that failed.

It says which model does the work, and not whether the work may go on.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `levels` | needed | The levels, from the easiest work to the hardest |
| `[models.VENDOR]` | needed | For each level a `model`, and an `effort` if the model has one, both as the vendor calls them. Any number of vendors, each with as many models as it has: levels can share one, and a level that is left out gets the next higher one. `vendor` in a level names another vendor for that one. `above = "high"` adds a level of your own above that one |
| `[steps]` | needed | For each step its `levels`, the `roles` with the `lead` among them, and who may `decide` |
| `parts` | `["think", "do"]` | What the two levels are for |
| `decide_at_least` | none | The lowest level for whoever decides |
| `without_model` | none | Roles that are persons or programs. For them nothing is started |
| `[issues]` | none | Where the levels of issues are, if a file has them |
| `[issues_at]` | none | Steps at which issues count. `replace`: the step does the issue itself, so the issue's levels take the place of its own. `raise`: a harder issue makes the thinking harder. `raise_by_both`: so does one that is hard to do, because it is hard to judge too. At all other steps, the answer says that issues don't count, and nobody looks whether they are there |
| `[after]` | none | What can go wrong. `raise = true` takes the next model, and `otherwise` says what to do if there is none. `decide` names roles that then decide. `{}` changes nothing. A name that isn't here is passed over, and the answer says so |
| `[notes]` | none | Changes to these rules that you keep in words, in a file that `from` and `keys` name. A program can't apply them, so the answer only shows those for this step, for a part of it or for what it belongs to, such as `2` and `2.3` for the step `2.3.1`. It always shows those for a name under `every` |
| `[agents.VENDOR]` | none | The files that agents start from, see below |

**Your rules can stay where they are.** Any table can take its content from another file, YAML, JSON or TOML: `from = "FILE#KEY.KEY"` is the part below these keys. For `steps`, `issues` and `notes`, `keys` says what that file calls the `id` and the rest, and each entry with that id counts, however deep it lies. If one in a list lacks it, that is an error. Put names such as `2.10` into quotes in YAML, or they are numbers. What you write beside `from` is added to it or takes its place. Paths start at the top of your repository.

## Files for agents

Some programs start an agent from a file that names its model. `models.py --agents` writes one for each level that has a model, from a template of yours, for one vendor or for all under `[agents]`. With `--check` it only names those that are out of date and ends with 1, for example in CI. It overwrites only files that it wrote itself.

In the template, `{level}`, `{model}`, `{effort}`, `{vendor}`, `{agent}` (the name of the file) and `{mark}` are filled in. `{mark}` has to be there, because the tool knows its own files by it. A line with `{effort}` is left out if the level has none. The template can have any format, such as TOML for [Codex](https://developers.openai.com/codex/subagents). For [Claude Code](https://code.claude.com/docs/en/sub-agents), for example, with `files = ".claude/agents/level-{level}.md"`:

```markdown
---
name: {agent}
description: Does one step of our work at level {level}. Start it when models.py names it.
model: "{model}"
effort: "{effort}"
---
<!-- {mark} -->
Do what your task says. If something that you need is missing, or the plan cannot work, stop and say so.
```
