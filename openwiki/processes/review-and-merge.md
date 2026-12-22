---
id: processes-review-and-merge
type: process
title: From a pull request to the merge
description: How review and merge work together, what each one trusts, and why a pull request stays open.
tags: [review, merge, security]
links:
  - rel: depends-on
    to: components-checks-and-documentation
    note: The merge asks for one passed check of each kind
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T13:36:27.888Z
sources:
  - id: openwiki-source-3fffe59f7922acf98aa6f8a0
    resource: repo://actions/merge/merge.py
  - id: openwiki-source-2081d37e23be8fa56413966e
    resource: repo://actions/review/action.yml
  - id: openwiki-source-0688f7e922f72e397c293f65
    resource: repo://actions/review/review.py
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-22T13:36:27.888Z" }
---

# From a pull request to the merge

Two actions share the work. `review` asks Claude for a verdict on one commit. `merge` decides, without any model, whether that commit may go in. The [guide](../../docs/review-and-merge.md) shows the workflow that joins them, and [Checks and documentation](../components/checks-and-documentation.md) says where the checks come from.

```mermaid
flowchart TD
  A[Pull request, not a draft] --> B[merge with only-wait: every check has passed?]
  B -- no --> X[Not reviewed, the job fails]
  B -- yes --> C[review: prepare, ask, publish]
  C -- changes --> Y[Findings on the pull request, the job fails]
  C -- approve --> D[merge: small, checked, no policy file, no repeated revert?]
  D -- no --> P[Left open for a person, with the reason]
  D -- yes --> E[Squash merge of exactly that commit]
```

## What the reviewer sees

`review.py prepare` takes everything out of the checkout and then writes the material into `.review/`. The reviewer gets the diff, the description, the issues that the pull request closes, the spec and the rules. It is told what it could not see, and it must name what it could not judge. The rest of the code is kept from it on purpose: a reviewer that explores may argue itself into approving.

The rules and the spec come from the base branch, so a change cannot loosen its own review. The checkout must be GitHub's trial merge of the very commit in the event, or the step stops. It also stops if a file stays in sight that is not part of the material. The empty folder that a submodule leaves behind does not count.

What the change starts to use from a repository under `trusted` is looked up by the script, not taken from the author's words. If it is the default branch of that repository or a full commit on it, it lands in `elsewhere.md`, with the commits since the old version if that was a commit too. Anything else, such as a tag, is left out.

## Two ways to ask Claude

With a token for Claude Code, Claude Code reads the files, with `Read` and `Grep` only. With an API key, `ask` sends them straight to the Claude API, because the API credit of a Claude plan does not pay for Claude Code. That way has a limit on tokens for all attempts of one review together. It counts the tokens first, and asks only if enough are left for the longest answer that it allows (`MOST`), because an answer that is cut short costs money for nothing. An answer that breaks off counts with all the tokens that it was allowed.

A key that is empty or holds a space or a line break, as a badly pasted one can, is refused before anything is sent. Python's own error about it would show the key in the log.

## What counts as an approval

Only an answer that says `approve` and lists no blocking finding. A missing, broken or contradictory answer counts as `changes`. Without a key the verdict is `none`, and the job passes although nothing was reviewed. If `prepare` stops, the job fails, and only a refusal from before leaves a verdict, `changes`. None of these merges.

`publish` ends each review with a hidden line that holds the verdict and a digest of the material. Before the next review, `prepare` looks for that digest. If the same material was refused before, it stops without asking again. It never reuses an approval, because whoever can push a workflow can post one under the same name.

## Why a pull request stays open

`merge.py` leaves a pull request open, says why in the log, and ends with 0. Under `only-wait` it ends with 1 instead: there, reasons 2 to 5 and 8 already stop the review, so they usually show as a failed `review` job. These are the reasons, in the order in which it finds them:

1. A kind of check has no name in the settings. All six must have one.
2. It is closed or a draft.
3. It has a newer commit, or another base than the one it was reviewed for.
4. It is from a fork, has the hold label, or is in conflict.
5. A reviewer asked for changes and has not taken that back.
6. It changes more than `max-lines` lines.
7. It touches a file that is for a person: workflows, lockfiles, the files that tell agents how to work, and the own settings files of pytest, tox and some linters and scanners. `BY_HAND` in the script has the list, and `by-hand` adds to it. `pyproject.toml` is not on it, although it can hold settings for tests and linters.
8. A check failed, or did not finish in time. A named check that was skipped counts as not run.
9. Two changes for the same issue were reverted in the last 90 days. If the pull request names no issue, every revert counts.

Three details matter when a check seems to be ignored:

- The jobs of the workflow that `merge` runs in do not count, or it would wait for itself.
- The script goes by a check's conclusion, not its status, because GitHub can leave a finished check at `in_progress`.
- A commit status goes by `status:` and its name, also in the settings. Under its bare name it does not stand in for a check, because anybody who can push can set one. One that the settings do not name is still waited for once it is there.
