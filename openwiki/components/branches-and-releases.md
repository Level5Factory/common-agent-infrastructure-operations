---
id: components-branches-and-releases
type: component
title: Branches and releases
description: How clean-up, main guard and release decide, and what they never do.
tags: [branches, releases]
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T17:37:41.904Z
sources:
  - id: openwiki-source-95ffca8c5d6d0249a5c00ee5
    resource: repo://actions/branch-cleanup/branch_cleanup.py
  - id: openwiki-source-2b1339a61a40471d94b9b5d1
    resource: repo://actions/main-guard/main_guard.py
  - id: openwiki-source-6e0f641ea4ab19f219adc3d9
    resource: repo://actions/release/release.py
  - id: openwiki-source-d2c28a67b611b47b31675392
    resource: repo://tools/git_mend.py
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-22T13:36:27.888Z" }
---

# Branches and releases

## Is this work in the main branch?

After a squash merge or a rebase git itself cannot say so, because the commits have new names. `tools/git_mend.py trace` answers for a commit, a branch or a pull request, and names the commit that brought the work. Without a name it lists the branches that change the same files as the checkout, and the files in which they conflict with it. It exits with 1 if there is something to read, also if that is only a branch with a file in common.

These three actions run on their own and share no code. They share a rule: when in doubt, leave things as they are and say so.

## Branch clean-up

`decide` in `branch_cleanup.py` takes one branch at a time, and the first rule that fits wins. The docstring at the top of the file lists the rules in order, and the [guide](../../docs/branch-cleanup.md) has the settings. Three things explain most surprises:

- **A branch tied to an issue follows the issue only.** Once a name fits `issue_branches`, age and finished pull requests no longer matter. Only `keep`, protection or an open pull request still keeps it when the issue is closed. If GitHub does not say whether the issue is closed, the branch stays.
- **"Used again" is judged by commit.** A branch counts as finished only if it still points at the commit that its pull request had. One more commit, and it is treated as open work: it stays, unless `delete_unmerged` is set and that commit is older than `stale_days`.
- **Unmerged work is counted by content.** A commit holds none if it changes no file, if the default branch has the same change, or if its files equal those of a commit there. So a branch that was rebased, or squashed from a single commit, does not look unfinished. One squashed from several commits still can. A merge commit always counts as work, because its change cannot be compared.

Every branch is printed with its last commit before the first one is deleted, so any of them can be made again from the log. A shallow clone is refused, because ages and merges would be wrong.

## Main guard

`main_guard.py` runs after a push and cannot stop it. It opens an issue when the push was forced, or when no merged pull request accounts for its last commit. GitHub connects a commit to its pull request some seconds late, so "none" is believed only after `patience` seconds. If GitHub does not answer, a missing pull request is not reported, and the log says so. A forced push is reported all the same. It always ends with 0: the push has happened, and a failure would only hide the jobs that follow.

A repository that can have a ruleset for its default branch should have one. This is for those that cannot.

## Release

A repository has one or more release lines, each with files, a version and a changelog of its own. `release.py` does one of two things:

- **`check`, on a pull request:** a line whose files changed must raise its version, and the changelog must have a section for it. A file belongs to the line with the longest path that fits.
- **`publish`, on the default branch:** makes every release that is due. What is due comes from the versions in the files and from the releases that GitHub has. So a run that failed halfway is repeated by simply running it again.

Lines may require each other. `settings` puts them in an order in which what is required comes first, and refuses a circle. A tag that stands on an earlier commit and has no release stops that line: a person removes the tag or raises the version. The others still go out.

The settings may hold commands: for setting up, checking and preparing a line, and hooks that run after the checks of a pull request and before the releases. They run in a shell with the rights of the job, so whoever can change that file on the default branch can run anything there.
