# What is left of GitHub's allowances

`tools/github_allowance.py` says in one line how much is used of what GitHub allows your account: storage for artifacts and caches, Git LFS, and the requests of this session. The line ends with a level, so that an agent or a script knows how to go on. Put it into a status update, or let an agent run it before a large job.

```text
GitHub allowance at 2030-05-14 09:30 UTC: artifacts 412.00 of 500 MB; caches 3.10 of 10 GB in the fullest, your-org/app; LFS at least 1.20 of 10 GiB; requests 1,200 of 5,000 used until 10:05 UTC. Each: artifacts ration, caches enough, LFS enough, requests enough. Level: ration
```

| Level | What it means | What to do |
| --- | --- | --- |
| `enough` | Everything was read, and nothing is near its limit | Go on |
| `ration` | Something passed its first threshold, or could not be read in full | Do what matters, and leave out what can wait |
| `stop` | Something is nearly used up, or GitHub refused a request for a limit | Use no more of it until it renews or you have made room. The line says when requests may go on |

The worst level decides. What isn't known never counts as enough.

It ends with 0 for `enough`, 1 for `ration` and `stop`, and 2 when the settings cannot be used. It changes nothing.

## Set it up

1. Copy [`examples/github-allowance.toml`](../examples/github-allowance.toml) to `.github/github-allowance.toml`. It names your repositories, so keep it in a private one.
2. Name all repositories that count against the same plan, and take in its limits. GitHub has them for [Actions](https://docs.github.com/en/billing/concepts/product-billing/github-actions) and for [LFS](https://docs.github.com/en/billing/concepts/product-billing/git-lfs).
3. Run it where `gh` is signed in with an account that may read them:

```sh
python3 tools/github_allowance.py                       # the line
python3 tools/github_allowance.py --details             # first a table with each repository
python3 tools/github_allowance.py --settings mine.toml  # other settings
```

The line names your repositories. In a workflow of a public repository, where anybody can read it, the tool refuses to run. In a private one, hand over the workflow's token as `OWN_TOKEN` too, with which it checks that.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `repositories` | | The repositories that count, as `owner/name` |
| `clones` | `[".", ".."]` | Folders, from where you run the tool. A clone may be such a folder or lie directly in it. It is known by the address that it came from |
| `budgets` | none | A settings file of the [budget](budget.md), from where you run the tool. Each of its budgets for GitHub Actions then counts too: `slow down` is `ration`, and `used up` is `stop`. A budget that names no repositories gets the ones above |
| `limit_mb` in `[artifacts]` | none | Megabytes for the artifacts of all your private repositories together |
| `limit_gb` in `[caches]` | none | Gigabytes for the caches of each repository |
| `limit_gib` in `[lfs]` | none | Gibibytes for the LFS objects of all repositories together |
| `ration_at` and `stop_at` in each table | see below | The percentages from which the level is `ration` and `stop` |

What has no limit is left out of the line. `--details` shows it.

| Table | `ration_at` | `stop_at` | Why |
| --- | --- | --- | --- |
| `[requests]` | 70 | 90 | Others may use the same account, and an hour is soon over. GitHub says the limit itself |
| `[artifacts]` | 75 | 95 | When it is full, uploads fail |
| `[caches]` | 90 | none | When they are full, GitHub drops the oldest, so builds get slower and nothing fails |
| `[lfs]` | 75 | 95 | When it is full, pushes of large files fail |

## How it counts

- **Artifacts:** those that have not expired. In a public repository they are free, so they count as nothing. GitHub Packages draw on the same allowance and are not read: if you use them, set a lower limit.
- **Caches:** what GitHub says for each repository. The fullest one is compared with the limit.
- **LFS:** the objects in the history of all branches that your clone knows of its remote, each one once. So run `git fetch` first. It needs no `git lfs`. GitHub also keeps what deleted branches held, so the figure is always a lower bound. A repository without a clone, or with a shallow one, counts as not read. What was downloaded, which has an allowance of its own, cannot be read.
- **Requests:** what `gh api` uses in an hour. In some environments more than one account answers, each with its own counter, so the tool looks several times and shows every counter that it saw. The one with the least left decides. Searches and GraphQL have counters of their own, which are not shown.
- **After a refusal for a limit** it makes no other request, because asking on can make the pause longer. What it had not read by then is named.

A call makes about three requests for each repository, and more where there are over 100 artifacts. The requests for the budgets come on top: one for each run that is read, which `sample` in the budget limits.
