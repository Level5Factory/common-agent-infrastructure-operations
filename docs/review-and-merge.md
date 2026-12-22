# Review and merge

Claude reviews each pull request. If the review approves it and every other check passes, it merges without anybody pressing a button.

## Set it up

1. Copy [`examples/review-and-merge.yml`](../examples/review-and-merge.yml) to `.github/workflows/`, and put a commit of this repository in place of `COMMIT`, twice.
2. Add one secret for GitHub Actions. For an organisation, add it once in the organisation's settings. On GitHub's free plan, private repositories cannot read those, so each private repository needs its own.
   - `CLAUDE_CODE_OAUTH_TOKEN` uses a Claude subscription. Run `claude setup-token` to make one.
   - `ANTHROPIC_API_KEY` uses the Claude API, and is billed there.

Without a secret nothing is reviewed and nothing merges. The run shows a warning that says so.

## What happens to a pull request

| Pull request | What happens |
| --- | --- |
| A draft | Nothing, until it is marked ready |
| The review approves it, and the other checks pass | It merges |
| The review finds something that would do harm | The findings are posted, and the `review` check fails. The next push is reviewed afresh |
| Another check fails, or it conflicts | It stays open |
| A person asked for changes and has not approved since | It stays open |
| It has the label `hold` | It is reviewed but stays open |
| It changes a file in `.github/workflows/` | It is reviewed, and a person merges it, because such a change could switch the review off |
| It comes from a fork | A person reviews and merges it. GitHub gives such runs no secrets |
| A bot opened it | The review refuses to run, so a person reviews and merges it |

Only the commit that was reviewed can merge. If a newer one arrives in between, that one is reviewed first.

## Tell the reviewer what matters to you

The reviewer follows `AGENTS.md` and `CLAUDE.md`. Put what only a review needs in `REVIEW.md` at the root, such as "Every change to the parser needs a test". All three are read from the branch that the change goes into, so a pull request cannot loosen its own review.

## Settings

Set these under `with:` in the workflow.

| Action | Setting | Default | What it does |
| --- | --- | --- | --- |
| `review` | `model` | Claude Code's own | The model that reviews |
| `merge` | `method` | `squash` | `squash`, `merge` or `rebase` |
| `merge` | `by-hand` | `.github/workflows/*` | Files that only a person may merge a change to, one pattern on each line |
| `merge` | `hold-label` | `hold` | The label that keeps a pull request open |
| `merge` | `patience` | `1200` | How many seconds to wait for the other checks |

## Know before you rely on it

- **A review can miss things.** Anybody who can push a branch can get a change merged if the reviewer sees nothing wrong with it. Keep real tests beside it, and list in `by-hand` whatever must never merge unseen.
- **The reviewer can only read.** It has no shell and no web access, and the job that merges runs without it.
- **A merge made this way starts no other workflow.** GitHub does this for everything done with its built-in token. If a workflow must run on the push to your main branch, such as a release, give `merge` a `token` from a GitHub App of your own.
