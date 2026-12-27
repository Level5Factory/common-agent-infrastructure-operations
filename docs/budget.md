# Usage and budgets

See what GitHub Actions and the reviews used, where it went, and whether the pace fits a budget. **It needs no key and no billing token.** It reads the runs and the pull requests of your repositories, which a workflow may do for its own repository with the token that GitHub gives it.

```text
| Budget | Used | Whole period at this pace | Renews | State |
| GitHub Actions | about $4.10 of $12.00 (34%) | $4.82 | 2030-06-01 | fine |
| Claude reviews | about $61.00 of $100.00 (61%) | $117.52 | 2030-06-11 | slow down |

GitHub Actions since 2030-05-01

| Repository | Workflow | Event | Runs | Jobs | Minutes | Cost |
| your-org/app | checks | pull_request | 90 | 270 | 540 | $3.24 |
| your-org/app | nightly | schedule | 26 | 26 | 143 | $0.86 |

- 40 of 116 runs were read job by job. The others count as the average of their kind.
- Rounding each job up to a whole minute made 41% of the cost, and runs that did not succeed made 12%. The day with the most was 2030-05-14, with $0.61.
```

It ends with an error when a budget with a limit is not `fine`, also because its use is not known, and when a repository cannot be read or a runner has no price. If you run it on a schedule, GitHub then writes to whoever [last changed that](https://docs.github.com/en/actions/concepts/workflows-and-actions/notifications-for-workflow-runs).

## First set the limits that hold by themselves

This action only tells. These stop the spending, cost nothing to run and need no key:

- **GitHub Actions:** without a payment method, GitHub stops private repositories when the [included amount](https://docs.github.com/en/billing/concepts/product-billing/github-actions) is used up. With one, [set a budget](https://docs.github.com/en/billing/how-tos/set-up-budgets) for Actions that stops usage. Standard runners are free in public repositories.
- **Claude API:** give automation a [workspace](https://platform.claude.com/docs/en/manage-claude/workspaces) and a key of its own, and set a monthly limit and an email for it on the [spend limits page](https://platform.claude.com/spending/spend-limits).
- **Claude Code with a subscription:** the plan has its own limits for five hours and for a week. Leave usage credits off, or give them a limit, on the [usage page](https://claude.ai/settings/usage).

## Set it up

**On your computer, for all your repositories at once.** Copy [`examples/budgets.toml`](../examples/budgets.toml), name the `repositories` in each budget, and run `python3 actions/budget/budget.py budgets.toml` where `gh` is signed in. This stores nothing and costs nothing. An agent's session can do the same for the repositories that it may read.

**As a workflow, for the repository that it is in.** Copy [`examples/budgets.toml`](../examples/budgets.toml) to `.github/` and [`examples/budget.yml`](../examples/budget.yml) to `.github/workflows/`, with a commit of this repository in place of `COMMIT`. It starts when you press the button on the Actions page, or once a week if you take the schedule in. Each run is billed too, as a minute or two. In a public repository the action refuses to run, because anybody can read what a workflow prints there.

A workflow's own token cannot read another private repository. So for several of them, use your computer, or let each report about itself. The limit of an owner's allowance then says little, because each sees only its own part: leave `limit` out, or give each repository a share. If you have a token that may read them all, with **Actions: read** and **Pull requests: read**, you can hand it over as `github-token`.

The action looks for its settings in `.github/budgets.toml`, unless you name another file under `settings`.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `warn_at` | `80` | The percentage of a limit from which a budget says `slow down`. It also says so when the pace would pass the limit |
| `name` | | What the table calls it |
| `source` | | `github-actions` or `reviews` |
| `repositories` | the workflow's | The repositories that count, as `owner/name` |
| `limit` | none | Dollars in each period. Without it you see only what is used |
| `sample` | `20` | How many runs to read job by job, for each workflow, event and outcome. The others count as the average of these. `0` reads all, with one request for each (`github-actions`) |
| `prices` | GitHub's | Dollars a minute by the label of the runner, such as `{ my-large-runner = 0.012 }`, for larger runners or when a price changed (`github-actions`) |
| `vendor` | any | Whose reviews count, such as `claude`, so that each vendor can have a budget of its own (`reviews`). The older `source = "claude-reviews"` says both in one |
| `renews_on` | `1` | The day of the month on which a period begins, in UTC (`reviews`). GitHub's begins on the first |
| `reviewer` | `github-actions[bot]` | Who posts the reviews. Reviews by anybody else do not count, because everybody can write such a line (`reviews`) |

## How it counts

- **GitHub Actions:** GitHub bills each job that got a runner, rounded up to a whole minute, at the [price of its runner](https://docs.github.com/en/billing/reference/actions-runner-pricing). The action does the same sum from the times of the jobs, with the prices of December 2026. Public repositories, Pages, Dependabot's own runs and self-hosted runners count as free. A run counts on the day on which it was first started, and only once it is finished.
- **Reviews:** the [review action](review-and-merge.md) can write what it took into each review. Reviews that do not say it count as the average of those that do, where one that a subscription paid counts as $0. If none does, as in a public repository without the setting `show-usage: always`, the table says `not known`. A review that does not say it does not say either who gave it, so it counts in the budget of every vendor.

## What it does not show

- **The bill.** These are estimates. The exact figures are on GitHub's billing page of the owner and on the [cost page](https://platform.claude.com/spending/cost) of the Claude Console.
- **Other uses of a vendor's API**, and reviews that broke off before they could be posted.
- **What Claude Code used of a subscription.** Nothing gives that to a script on a server. Look at `/usage` in Claude Code or at the [usage page](https://claude.ai/settings/usage), or [put it in the status line](https://code.claude.com/docs/en/statusline).
- **Larger runners in public repositories**, which GitHub bills.
- **Storage at GitHub**, which has an allowance of its own.

## Use less

- **Do not poll.** Wait for an event, or look again after a longer time. Read again only what changed.
- **Cancel what is out of date:** a `concurrency` group with `cancel-in-progress` for checks, not for releases.
- **In a private repository, join short jobs.** Each job is billed as [at least a whole minute](https://docs.github.com/en/billing/reference/actions-runner-pricing). `ubuntu-slim` costs a third of `ubuntu-latest`. The note about rounding says how much there is to gain.
- **Keep a Claude session on one subject, and end it when that is done.** Every turn [sends the whole conversation again](https://code.claude.com/docs/en/costs#why-usage-climbs-in-a-long-session), also a turn that only a message from another session began. So put what you have to say to another agent into one message.
- **Start another agent only for work that is really separate.** Each one reads everything that it needs for itself.
- **Do not review the same commit twice, or a pull request that cannot merge anyway.**
