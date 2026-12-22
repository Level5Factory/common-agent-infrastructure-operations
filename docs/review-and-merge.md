# Review and merge

Claude reviews each pull request. If the review approves it, and the build, the types, the tests, the linter and the scans for secrets and security holes all pass, it merges without anybody pressing a button.

## Set it up

1. Copy [`examples/review-and-merge.yml`](../examples/review-and-merge.yml) to `.github/workflows/`, and put a commit of this repository in place of `COMMIT`, twice.
2. Add one secret for GitHub Actions. For an organisation, add it once in the organisation's settings. On GitHub's free plan, private repositories cannot read those, so each private repository needs its own.
   - `CLAUDE_CODE_OAUTH_TOKEN` uses a Claude subscription. Run `claude setup-token` to make one.
   - `ANTHROPIC_API_KEY` uses the Claude API, and is billed there.
3. Under `checks`, name the job that covers each of `build`, `types`, `tests`, `lint`, `secrets` and `security`. One job may cover several, and the [check action](checks.md) can run all six. Until all six are named, pull requests are reviewed but none merges by itself.

Without a secret nothing is reviewed and nothing merges. The run shows a warning that says so.

## What happens to a pull request

| Pull request | What happens |
| --- | --- |
| A draft | Nothing, until it is marked ready |
| The review approves it, and all checks pass | It merges, squashed into one commit unless you set another `method` |
| The review finds something that would do harm | The findings are posted, and the `review` check fails. The next push is reviewed afresh |
| A check fails, or one that you named is skipped or never runs | It stays open, whatever the review says |
| It conflicts | It stays open |
| It now goes into another branch than the one it was reviewed for | It stays open until a new commit is pushed, so that everything runs again |
| A person asked for changes and has not approved since | It stays open |
| It has the label `hold` | It is reviewed but stays open |
| It changes more than 300 lines | It is reviewed, and a person merges it |
| It changes a workflow, a lockfile, the settings of a linter or scanner, or a file that tells agents how to work, such as `AGENTS.md` or `.claude/` | It is reviewed, and a person merges it. The full list is `BY_HAND` in [`merge.py`](../actions/merge/merge.py) |
| Two changes for the same issue were reverted in the last 90 days | It is reviewed, and a person merges it. If it names no issue, any two reverts count |
| It comes from a fork | A person reviews and merges it. GitHub gives such runs no secrets |
| A bot opened it | The review refuses to run, so a person reviews and merges it |

Only the commit that was reviewed and checked can merge. If a newer one arrives in between, that one is reviewed first.

## What the reviewer sees

Each review starts afresh, and its brief is to find the reason why the change must not merge. It sees three things and nothing else of the repository:

- **The change**, with 20 lines around each part of it.
- **The spec:** the title and description, the issues that the description closes (`Closes #12`), and the files that you name under `spec`.
- **The rules:** every `AGENTS.md`, `CLAUDE.md` and `REVIEW.md`. Put what only a review needs in `REVIEW.md`, such as "Every change to the parser needs a test".

The rules and the files under `spec` are read from the branch that the change goes into, so a pull request cannot loosen its own review.

## Settings

Set these under `with:` in the workflow.

| Action | Setting | Default | What it does |
| --- | --- | --- | --- |
| `review` | `model` | Claude Code's own | The model that reviews |
| `review` | `spec` | none | Files that say what the software must do, one pattern on each line |
| `merge` | `method` | `squash` | `squash`, `merge` or `rebase` |
| `merge` | `checks` | none | The check that covers each kind, as `kind: name`, one on each line. The name is the one that GitHub shows |
| `merge` | `max-lines` | `300` | How many lines may change, added and deleted ones together |
| `merge` | `by-hand` | none | More files that only a person may merge a change to, one pattern on each line |
| `merge` | `hold-label` | `hold` | The label that keeps a pull request open |
| `merge` | `patience` | `1200` | How many seconds to wait for the other checks |

## Know before you rely on it

- **Keep the two jobs in a workflow file of their own.** The other jobs in that file do not count as checks, because the job that merges cannot wait for itself. Every other workflow that runs on the commit is waited for to its end.
- **A check belongs to a commit, not to a pull request.** If the same commit was checked for another branch, that result counts here too. To move a pull request to another branch, push a commit afterwards.
- **A review can miss things.** Anybody who can push a branch can get a change merged if the reviewer sees nothing wrong with it. Keep real tests beside it, and list in `by-hand` whatever must never merge unseen, such as `pyproject.toml` if it holds settings of your checks.
- **The reviewer can only read.** It has no shell and no web access, and the job that merges runs without it.
- **A revert counts if git or GitHub wrote its title**, as in `Revert "Add a greeting"`. A change taken back in other words is not seen. With `rebase` or `merge`, each commit that is taken back counts as one.
- **A merge made this way starts no other workflow.** GitHub does this for everything done with its built-in token. If a workflow must run on the push to your main branch, such as a release, give `merge` a `token` from a GitHub App of your own.
