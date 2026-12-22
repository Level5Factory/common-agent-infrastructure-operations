# Budgets

See how much of each allowance is used, whether the pace fits the period, and where most of it went. One table, made by one short run a week:

```text
| Budget | Used | Whole period at this pace | Renews | State | Most of it |
| GitHub Actions | $4.10 of $12.00 (34%) | $4.82 | 2030-06-01 | fine | app $3.20, library $0.90 |
| Claude API | $61.00 of $100.00 (61%) | $117.52 | 2030-06-11 | slow down | claude-opus-5-6 $58.00, claude-haiku-5-5 $3.00 (as of 2030-05-27 02:10 UTC) |
```

The run fails when a budget is not `fine` or cannot be read, and GitHub then writes to whoever [last changed its schedule](https://docs.github.com/en/actions/concepts/workflows-and-actions/notifications-for-workflow-runs).

## First set the limits that hold by themselves

This action only tells. These stop the spending, cost nothing to run and need no key:

- **GitHub Actions:** without a payment method, GitHub stops private repositories when the [included amount](https://docs.github.com/en/billing/concepts/product-billing/github-actions) is used up. With one, [set a budget](https://docs.github.com/en/billing/how-tos/set-up-budgets) for Actions that stops usage. Standard runners are free in public repositories.
- **Claude API:** give automation a [workspace](https://platform.claude.com/docs/en/manage-claude/workspaces) and a key of its own, and set a monthly limit and an email for it on the [spend limits page](https://platform.claude.com/spending/spend-limits).
- **Claude Code with a subscription:** the plan has its own limits for five hours and for a week. Leave usage credits off, or give them a limit, on the [usage page](https://claude.ai/settings/usage).

## Set it up

1. In a **private** repository, copy [`examples/budgets.toml`](../examples/budgets.toml) to `.github/` and [`examples/budget.yml`](../examples/budget.yml) to `.github/workflows/`, with a commit of this repository in place of `COMMIT`. In a public one the action refuses to run, because anybody can read what a workflow prints there.
2. Add the secret for each source that you use:

| Source | Secret | What it is |
| --- | --- | --- |
| `github-actions` | `BILLING_TOKEN` | A fine-grained token of an owner, for the organization, with the one permission [Administration: read](https://docs.github.com/en/rest/billing/usage) for organizations. It needs no access to repositories. GitHub's pages disagree on this kind of token: a [tutorial](https://docs.github.com/en/billing/tutorials/automate-usage-reporting) says that the report takes only a classic one. If the table says that GitHub refused, try that |
| `claude-api` | `ANTHROPIC_ADMIN_KEY` | An [Admin API key](https://platform.claude.com/docs/en/manage-claude/admin-api-keys) with an expiry date. **It can manage the whole Console organization**, members and keys included, and there is no weaker one for this. If the spend limit above is enough for you, leave this source out |

The action looks for its settings in `.github/budgets.toml`, unless you name another file under `settings`. On your own computer, `python3 actions/budget/budget.py budgets.toml` prints the same table.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `warn_at` | `80` | The percentage of a limit from which a budget says `slow down`. It also says so when the pace would pass the limit |
| `name` | | What the table calls it |
| `source` | | `github-actions` or `claude-api` |
| `limit` | | Dollars in each period |
| `owner` | | The organization (`github-actions`) |
| `renews_on` | `1` | The day of the month on which a period begins, in UTC (`claude-api`). GitHub's begins on the first |
| `workspaces` | all | Count only these workspaces, by id (`claude-api`) |

## What it does not show

- **What Claude Code used of a subscription.** Nothing gives that to a script on a server. Look at `/usage` in Claude Code or at the [usage page](https://claude.ai/settings/usage), or [put it in the status line](https://code.claude.com/docs/en/statusline).
- **The last hours of the Claude API.** The report is [4 to 24 hours behind](https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api#data-freshness). The table says up to when it goes, and counts the pace up to then.
- **Storage at GitHub**, which has an allowance of its own.

## Use less

- **Do not poll.** Wait for an event, or look again after a longer time. Read again only what changed.
- **Cancel what is out of date:** a `concurrency` group with `cancel-in-progress` for checks, not for releases.
- **In a private repository, join short jobs.** Each job is billed as [at least a whole minute](https://docs.github.com/en/billing/reference/actions-runner-pricing). `ubuntu-slim` costs a third of `ubuntu-latest`.
- **Keep a Claude session on one subject, and end it when that is done.** Every turn [sends the whole conversation again](https://code.claude.com/docs/en/costs#why-usage-climbs-in-a-long-session), also a turn that only a message from another session began. So put what you have to say to another agent into one message.
- **Start another agent only for work that is really separate.** Each one reads everything that it needs for itself.
- **Do not review the same commit twice, or a pull request that cannot merge anyway.**
