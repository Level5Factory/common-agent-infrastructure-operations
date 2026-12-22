---
id: components-across-repositories
type: component
title: Across repositories and agents
description: Pins between repositories, claims between agents, and the two reports, audit and budget.
tags: [coordination, pins, reports]
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T13:07:37.912Z
sources:
  - id: openwiki-source-638d1a7033ef8a73c18feb3f
    resource: repo://actions/budget/budget.py
  - id: openwiki-source-a4e696fb8b0ce6cf9f9473d7
    resource: repo://coordination/agent_claims.py
  - id: openwiki-source-fde601f0f8a591d920cbd724
    resource: repo://tools/audit.py
  - id: openwiki-source-3e3c7ef9c2f49e54cbecc5f8
    resource: repo://tools/pins.py
generated: { by: "coding-agent", at: "2026-12-22T13:07:37.912Z" }
---

# Across repositories and agents

## Pins

An organization that uses these tools in several repositories puts one repository of its own in between, as the [guide to layers](../../docs/organization-layer.md) says. It mounts this one as a submodule and also names it in workflows. It needs both, because GitHub downloads an action's repository without its submodules.

`tools/pins.py` keeps the two at the same commit. It takes the commit from the git index, not from the folder, so a submodule that was not checked out is no problem for finding a wrong mention. It then looks into the submodule to see that each named path exists there, and for that the submodule must be checked out. `set` moves both at once, stages the submodule and commits nothing.

## Claims

`coordination/agent_claims.py` lets agents share issues with nothing but a git remote. A claim is a branch. Each step on it is a commit with an empty tree and the state in its message. The push says which commit it follows, and git refuses it if somebody was first. So two agents who claim the same issue at once cannot both succeed, and no server is needed.

- A claim has an end. After that anybody may take it over, so an agent that stops without a word blocks nobody for long. This compares clocks, which must roughly agree.
- The history of an issue is the history of its branch. `status <issue>` prints it.
- A reservation is a branch that can be made only once. Do not let [branch clean-up](branches-and-releases.md) delete such a branch while the number must stay taken: put it under `keep`.
- `ready` lists open issues that nobody holds and that wait for no open issue. It finds what an issue waits for in its text, by the words in `CLAIMS_WAITS`.

Exit status 3 means that the step was refused: the issue is held already, perhaps by you, or it is not yours to renew, hand over or release. The message says which. Exit status 1 means that nothing is known. A caller must not treat them alike.

## Audit

`tools/audit.py` compares repositories with a short baseline: files at the top, protection of the default branch, security settings, failing workflows and pull requests that nobody touches. It only reads. It ends with 1 for findings and with 2 if a repository or the settings could not be read, so that a repository it could not see is never called healthy. Protection is skipped without a word where the owner's plan has no rules for private repositories.

## Budget

`actions/budget/budget.py` estimates what GitHub Actions and Claude's reviews used, and what the whole period would take at this pace. It adds up what others wrote down: the times of the jobs, and the line that a review can carry about itself. So it needs no key for a bill, and what nobody wrote down it cannot know.

It does not hide such a gap. A repository that it cannot read, a runner without a known price, or a budget with a limit whose use is not known makes it end with 1, and the report says why. Reviews that say nothing count as the average of those that do. Only reviews by the account under `reviewer` count, because anybody can write such a line.

Reading each job of each run would take many requests. `sample` limits that: runs of one workflow, event and outcome beyond it count as the average of the ones that were read.

Its answer is private. In a workflow of a public repository it refuses to run, also when it cannot find out whether the repository is public.
