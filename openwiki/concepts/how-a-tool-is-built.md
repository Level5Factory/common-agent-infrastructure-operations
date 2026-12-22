---
id: concepts-how-a-tool-is-built
type: concept
title: How a tool is built
description: The shape and the habits that all tools share, so that a change to one fits in.
tags: [design, security, tests]
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T13:07:37.912Z
sources:
  - id: openwiki-source-95ffca8c5d6d0249a5c00ee5
    resource: repo://actions/branch-cleanup/branch_cleanup.py
  - id: openwiki-source-3fffe59f7922acf98aa6f8a0
    resource: repo://actions/merge/merge.py
  - id: openwiki-source-a4e696fb8b0ce6cf9f9473d7
    resource: repo://coordination/agent_claims.py
  - id: openwiki-source-d4a6cdb6ca06ec43f2632543
    resource: repo://tests/test_files.py
generated: { by: "coding-agent", at: "2026-12-22T13:07:37.912Z" }
---

# How a tool is built

## An action is a thin shell around one script

`action.yml` mostly describes the inputs and passes them on. Two do more. Release picks `check` or `publish` there, and refuses to release from any branch but the default one. Review has several steps, and one of them runs Claude Code.

No action puts `${{ }}` inside a `run` script. Each value goes through `env`, so that text from an issue, a title or a branch name cannot run as a command. The shell line finds the script through `SCRIPT`. The script gets its values from environment variables or as arguments. Its docstring lists most of them, and is the place to look first.

One script does nearly the whole job, and most of them read alike. (`check.py` and `review.py` have no exception class for this and stop with `sys.exit`.)

1. constants and defaults
2. a small exception class for the reasons to stop, such as `Failed`, `Leave` or `Taken`
3. functions that ask git and GitHub
4. the rules, kept apart from the asking so that they can be tested alone
5. `main`, which turns the exception into one line for the reader and an exit status

## Say no rather than guess

Most rules here follow from one idea: what is not known is never read as good news.

- The settings files of release, branch clean-up and budget refuse an unknown setting, or one of the wrong kind, so a typing mistake shows at once. The audit refuses only unknown names, and the inputs of `merge` and `review` are not all checked.
- "GitHub says that there is no such thing" and "GitHub did not answer" are different answers. An HTTP 404 counts as the first. For merging 410 and 422 do too, and for the audit 409 and a feature that the owner's plan lacks. Nearly everything else stops the step or leaves things as they are. There is one exception: if the earlier reviews cannot be read, `review.py` reviews again.
- Whatever is about to be changed is named by its commit. A merge sends the commit that was reviewed, and a branch is deleted only if it still points at the commit that was looked at. A push made meanwhile wins.
- A message in a claim that cannot be read counts as held, not as free.

## Text from elsewhere is data

Commit subjects, names and findings can hold anything. Before one goes into an issue or a review, it is put on one line and can notify nobody. In an issue it is also inline code, so it formats nothing. In a review, Markdown in a finding stays as it is.

## Programs from elsewhere are fixed

A script that installs another program names its exact version, in the script or in `tools/formats.toml`. The release action installs none itself: `build` comes from the `setup` command in the settings. A downloaded file is also compared with a SHA-256.

## Tests

The fixture `box` in `tests/conftest.py` gives a test a real git repository with a remote, in a temporary folder, and puts a stand-in for `gh` first in `PATH`. Only a test that asks for `box` gets this, so a new one that calls git or `gh` has to ask. A test says what GitHub would answer, and reads back what was asked. That way the tests cover the real git commands and still need no network.

`tests/test_files.py` looks at the files that hold no code: links in the guides lead somewhere, and the guides name every input of `review`, `merge`, `check` and `budget` and every key of the release settings. A new or renamed one fails until its guide has it. Nothing checks the inputs of the other actions, or whether what a guide says about a setting is true.
