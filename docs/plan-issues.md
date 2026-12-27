# Issues from a plan

Keep a plan as one file in the repository, and let `tools/plan_issues.py` write an issue for each package of it: what to do, when it is done, and which other packages it waits for. When the plan changes, run it again, and only the issues that differ are changed. No model is asked, so a plan with 50 packages costs an agent one command instead of 50 texts.

```sh
python3 tools/plan_issues.py plan.yaml            # which issues it would open or change
python3 tools/plan_issues.py plan.yaml --texts    # what they get from the plan, to read before it goes out
python3 tools/plan_issues.py plan.yaml --write    # open and change them
```

```text
opened P1 #41
opened P2 #42
opened overview #43
packages: 2, opened: 3, changed: 0, left: 0
```

It ends with 0 if every open issue is as the plan says, with 1 if something differs, and with 2 if it could not find out or could not write. So the first command also works as a check that nobody forgot to run the last one.

## The plan

Copy [`examples/plan.yaml`](../examples/plan.yaml). TOML and JSON work too, and need no PyYAML. Give the plan a name under `issues.name`, and keep it: the name stands in the issues, and tells them from those of another plan. Keep the label too. The issues are found by both, so with another name or label they would all be opened a second time. To change it, rename the label on GitHub first. For the same reason, don't take it off an issue, unless the plan names that issue's number. A package needs an `id`, and what the pattern of the title names, usually a `title`. All other fields are up to you:

| Field | What happens with it |
| --- | --- |
| `needs` | The ids of the packages that have to be done first. The issue names their issues, so those are opened first. For this, `sections` has to have `needs`, as it does by default |
| `issue` | The number of an issue that exists already. The plan's part is added below its text, and the issue gets the label and the title from the plan |
| Any other | It is written if `sections` names it: a list as points, a text as it is. In YAML, put a word such as `yes`, or a number, in quotes |

Under `issues` also stand the settings: the `label`, the pattern of the `title`, the `sections` with their headings, and the title and first words of an `overview`, one more issue that lists all packages and ticks off those whose issue is closed. If your repository has a form for issues, use its headings in `sections`. They take the place of the default ones, so keep `needs: Needs` among them.

The file may hold more, such as the goals that the packages serve, for a check of your own. [`agent_claims.py ready`](coordination.md) reads the heading `Needs`, and lists the issues that can start now. It lists the overview too, because that waits for nothing. If you write below the plan's part, begin with a heading of your own, or each `#7` there counts as something to wait for.

## What it leaves alone

- **What people wrote.** The plan's part stands between two marks that GitHub does not show. Everything outside of them stays. A change inside them is replaced, and so is the title: change the plan instead.
- **Closed issues.** They are not changed, and none is ever closed or opened again. If a package leaves the plan, or the overview is switched off, its open issue is listed as `left`, and a person or an agent decides.
- **Issues without a mark.** If an issue has the label and no mark, its number is printed, and that is all. Only if it has the title of a package or of the overview does the tool stop, because it may have lost its mark.
- **Issues without the label.** Anybody can write a mark into an issue of a public repository, but only people with rights to the repository can set a label. So do not set this label by a rule for all new issues.

## Before it writes

Everything is looked at before the first change: a circle of needs, a damaged mark, two issues for one package, an issue that belongs to another plan, or a text that is too long stop it, and nothing is written. In a public repository, the [leak guard](leaks.md) reads what comes from the plan too. It knows only names, so have the output of `--texts` read as well: see [Before anything becomes public](going-public.md).

Let only one run with `--write` go at a time, because two at once would each open all the issues. In a workflow, a `concurrency` group does that. If it stops half way, for example because the host does not answer, run it again. It finds what it has opened already. Only if your account may not set labels does it stop at the first issue, and tell you to set the label by hand first.
