---
id: quickstart
type: guide
title: Quickstart
description: What this repository is, where each tool lives, and which page answers what.
tags: [overview]
links:
  - rel: references
    to: concepts-how-a-tool-is-built
  - rel: references
    to: processes-review-and-merge
  - rel: references
    to: components-checks-and-documentation
  - rel: references
    to: components-branches-and-releases
  - rel: references
    to: components-across-repositories
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T17:37:41.904Z
sources:
  - id: openwiki-source-cd9ba4e69e55e460553a85cc
    resource: repo://.github/workflows/checks.yml
  - id: openwiki-source-8037e2358a2c4f9b2c722a11
    resource: repo://AGENTS.md
generated: { by: "coding-agent", at: "2026-12-22T13:07:37.912Z" }
---

# Quickstart

This repository holds small tools for repositories where several agents and people work at once. Other repositories run its code, often with permission to write, so a mistake here does harm elsewhere. Everything in it is public and generic: no project's names, rules or settings go in.

The [README](../README.md) lists the tools, and each one has a guide in `docs/` that says how to use it. This wiki says how they work inside, for somebody who has to change one or find out why it did what it did.

## Where things are

| Folder | What is in it |
| --- | --- |
| `actions/<name>/` | A GitHub action: `action.yml` and one Python script |
| `tools/` | Commands that a person or an agent runs in a checkout |
| `coordination/` | `agent_claims.py`, which needs nothing but git (its command `ready` also needs `gh`) |
| `examples/` | A caller workflow for each action, and its settings |
| `tests/` | One file for each script, against real git repositories and a stand-in for `gh` |

## Which page to read

- **Changing anything:** [How a tool is built](concepts/how-a-tool-is-built.md). It has the habits that every script keeps and the tests expect.
- **A pull request was not reviewed or did not merge, or Claude is to read the whole repository:** [From a pull request to the merge](processes/review-and-merge.md).
- **A check fails, or the wiki has to be updated:** [Checks and documentation](components/checks-and-documentation.md).
- **A branch was deleted or kept, a release did not appear, or you want to know whether some work is in the main branch:** [Branches and releases](components/branches-and-releases.md).
- **Pins, shared files, the leak guard, claims, the audit and the budget:** [Across repositories and agents](components/across-repositories.md).

## Before you push

Run `python3 -m pytest -q`. It needs pytest and PyYAML, takes one to two minutes, and never reaches the network. This repository also runs its own check action, as it is in the checkout, on every pull request.
