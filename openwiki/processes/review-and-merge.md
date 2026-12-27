---
id: processes-review-and-merge
type: process
title: From a pull request to the merge
description: How review and merge work together, in a workflow or in a session, what each one trusts, and why a pull request stays open.
tags: [review, merge, security]
links:
  - rel: depends-on
    to: components-checks-and-documentation
    note: The merge asks for one passed check of each kind
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T17:39:07.720Z
sources:
  - id: openwiki-source-4a919151846b1135b32aa91a
    resource: repo://actions/merge/action.yml
  - id: openwiki-source-3fffe59f7922acf98aa6f8a0
    resource: repo://actions/merge/merge.py
  - id: openwiki-source-e6a0d568717b1a2196b8e6a2
    resource: repo://actions/read/read.py
  - id: openwiki-source-2081d37e23be8fa56413966e
    resource: repo://actions/review/action.yml
  - id: openwiki-source-0688f7e922f72e397c293f65
    resource: repo://actions/review/review.py
  - id: openwiki-source-6baef49e7afa70ee23bb062c
    resource: repo://tools/land.py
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

The rules are every `AGENTS.md`, `CLAUDE.md` and `REVIEW.md`, and the files that the setting `rules` names. They and the spec come from the base branch, so a change cannot loosen its own review. If a change touches files that decide what runs or how agents work, `care.md` names them, and the reviewer has to say what the change does to them. With an API key, `careful-model` can give such a change to another model, and `light-model` one that touches only files named under `light`. Once a review has asked for changes, `earlier.md` holds its text, so that the next one can see first whether that is mended. The checkout must be GitHub's trial merge of the very commit in the event, or the step stops. It also stops if a file stays in sight that is not part of the material. The empty folder that a submodule leaves behind does not count.

What the change starts to use from a repository under `trusted` is looked up by the script, not taken from the author's words. If it is the default branch of that repository or a full commit on it, it lands in `elsewhere.md`, with the commits since the old version if that was a commit too. Anything else, such as a tag, is left out.

In files that `generated` names, each unbroken run of more than 80 letters, digits and signs such as `+` and `/` is replaced by its length and the start of its SHA-256, if it holds a digit. Nobody can judge such data by eye, and it would use up the tokens. `shortened.md` tells the reviewer where this was done.

## Two ways to ask Claude

With a token for Claude Code, Claude Code reads the files, with `Read` and `Grep` only. With an API key, `ask` sends them straight to the Claude API, because the API credit of a Claude plan does not pay for Claude Code. That way has a limit on tokens for all attempts of one review together. It counts the tokens first, and asks only if enough are left for the longest answer that it allows, which is `MOST` tokens, or up to twice that where the limit is large, because an answer that is cut short costs money for nothing. An answer that breaks off counts with all the tokens that it was allowed.

A key that is only white space or holds a space or a line break, as a badly pasted one can, is refused before anything is sent. Python's own error about it would show the key in the log.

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
7. It touches a file that is for a person. If the settings say nothing else, these are workflows, lockfiles, the files that tell agents how to work, and the own settings files of pytest, tox, setuptools and some linters and scanners. `BY_HAND` in the script has the list. `pyproject.toml` is not on it, although it can hold settings for tests and linters.
8. A check failed, or did not finish in time. A named check that was skipped counts as not run.
9. Two changes for the same issue were reverted in the last 90 days, or as many as the settings say. If the pull request names no issue, every revert counts.

The settings can change what reasons 6, 7 and 9 go by, or switch them off.

Three details matter when a check seems to be ignored:

- The jobs of the workflow that `merge` runs in do not count, or it would wait for itself.
- The script goes by a check's conclusion, not its status, because GitHub can leave a finished check at `in_progress`.
- A commit status goes by `status:` and its name, also in the settings. Under its bare name it does not stand in for a check, because anybody who can push can set one. One that the settings do not name is still waited for once it is there.

## In a session instead of a workflow

`tools/land.py` does the same from an agent's own session. It is for repositories without the workflow, and for a commit that the workflow left without a review. `start` collects the material with the functions of `review.py` and writes it into one file, for an agent that knows nothing of the work. `finish` posts its answer and merges. It goes by the functions of `merge.py`, so nearly the same reasons keep a pull request open. But it does not ask for a check of each kind (reason 1): one that has passed is enough, unless its settings name others. Reasons 6, 7 and 9 need a person's yes. `land.py` shows them all with a code, and `--agreed` with that code passes over exactly these. If a reason changes, the code does too.

`land.py` does not review what the workflow has reviewed. While that runs, `land.py` leaves the commit to it. Once it has approved this commit with its present description, rules and spec, `finish` without an answer can merge it, if GitHub did not let the workflow do so. It can refuse that for a change to a workflow file, for example. If the workflow left it open for a reason of its own, that is one more reason that needs a person's yes. For `land.py`, a refusal by either one stands until the change or its description is different. The workflow knows nothing of the reviews in sessions, and if it runs again, it reviews such a change as new.

An approval of its own counts later too, for the same commit, as long as nothing that the reviewer got has changed, and the settings leave out the same. Whoever posted it must be able to write to the repository, because on a public one anybody can post a review.

## Reading the whole repository

`actions/read/read.py` puts one or more questions about the text files of the newest commit to Claude, for example where the code has faults. It reads all of them but those that the setting `skip` names. The files come first and the question last. The first question goes alone, and once its answer begins, the others find the files in Claude's cache. Each question has one issue for good. A reading writes its text anew, and closes it when nothing is left. Comments by people who belong to the repository go into the next reading, and the reader is told to leave out what they show to be wrong.

In a public repository, the issue says of a weakness only where it is, and not what it is. When the API credit is used up, the job passes with a warning, because that is no fault of the code.
