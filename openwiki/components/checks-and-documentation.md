---
id: components-checks-and-documentation
type: component
title: Checks and documentation
description: How the check action picks what to run, how the wiki is written, and how versions of both move.
tags: [checks, documentation, versions]
verified:
  - by: openwiki/0.11.0
    at: 2026-12-22T17:37:41.904Z
sources:
  - id: openwiki-source-b68864c9efcec7de4c561baa
    resource: repo://.github/workflows/formats.yml
  - id: openwiki-source-f058fb0b4a9fb7f355dfe788
    resource: repo://actions/check/check.py
  - id: openwiki-source-3fffe59f7922acf98aa6f8a0
    resource: repo://actions/merge/merge.py
  - id: openwiki-source-98d7aba92b7a8254e003bb3d
    resource: repo://tools/formats.py
  - id: openwiki-source-97e8981f73e4d178e9bd8d5c
    resource: repo://tools/wiki.py
generated: { by: "coding-agent/openwiki-0.11.0", at: "2026-12-22T13:36:27.888Z" }
---

# Checks and documentation

## The check action

`check.py` runs one kind of check on the files that git tracks: `build`, `types`, `tests`, `lint`, `secrets`, `security` or `docs`. Each kind is a function of the same name. It gets the list of files and returns the commands to run. The kind `all` runs each of them in one job, for private repositories, where GitHub bills every job as at least a minute. `main` installs the tools for that kind, runs every command even if one fails, and ends with 1 if any did.

A kind that finds none of its files passes and says so (`build` passes without a word). There are two exceptions, because a pass would mislead there:

- `tests` fails when there is code but no test.
- `secrets` fails when the clone is shallow, because an old commit may hold the secret.

Settings of the repository win over the defaults. `lint` drops its own choice of rules when the repository selects some, and `security` drops its rule about pinned actions when the repository has settings for zizmor.

To add a kind, write a function, add it to `KINDS` and its tools to `TOOLS`, and name it in `action.yml`, the guide and the example. A kind that `merge` should insist on also goes into `KINDS` in `merge.py`. `docs` is left out there, so that a repository without a wiki can still merge.

## The wiki

`tools/wiki.py` is a thin client of OpenWiki's own server, which it starts once for each command that needs it. OpenWiki keeps the state of a run in the wiki folder, in `.run.json`, so the commands need no memory between them. The [guide](../../docs/documentation.md) says how to use it.

An update goes through three commands that keep an agent from reading more than it must:

- `due` works without OpenWiki. With each statement OpenWiki keeps a SHA-256 of the cited lines, and `due` looks for these lines in the file as it is now. If they are at their old place, nothing has changed. If not, it takes the old file from git, sees whether the lines have only moved, and otherwise prints the difference for them alone.
- `update` goes from `begin` to `finish` in one call. Every statement with changed lines must be decided on, or it does not start. If something fails later, it puts the files of the wiki and those for agents back, and keeps what they held until then in the folder of git. A statement that still holds is cited at the place where its lines are now.
- `proof` prints what is new in the pages and the lines that they cite, for a reader who did not write them.

The script adds what OpenWiki does not do:

| What | Why |
| --- | --- |
| Gives each page an `id` before it is handed in, or puts back the one of the last commit | OpenWiki keeps a hash of the whole page, so anything added later would make the page look edited. And other wikis link to the id |
| Hides OpenWiki's scheduled workflow from git while it runs, and deletes it unless it was there before | It would run a model on a schedule, with a key of its own |
| Turns off telemetry and npm's install scripts | Nothing is reported, and nothing that comes with OpenWiki runs on installation |
| Refuses `init` where a wiki is | It would delete the pages with their ids and links |
| Takes a page off OpenWiki's list at the start of an update if it is not as OpenWiki left it | OpenWiki can refuse to start because of such a page. One that is not on the list is one to look at again, so an edit by hand is taken up |
| Tells OpenWiki not to keep the layout of the pages, unless `OPENWIKI_PRESERVE_LAYOUT` is set | Otherwise it refuses to add or delete a page while the code is as it was |
| Puts OpenWiki's version behind the agent's name, as the author of a page | OKF asks for a version, and OpenWiki takes only a name without one |
| Writes the manifest once, and later only its version | Other wikis refer to the namespace. For the first one it asks GitHub for the present name of the repository, because a clone can hold an old one |
| Gives npm the day on which this version of OpenWiki came out | Otherwise the many packages below it could change between two runs |

**Levels.** OpenWiki knows one wiki for each repository, and reads from `.openwiki.json` where it is. With `--level`, the script changes that file and `.openwikiignore` for the length of one command. Which levels exist is read from the folders that hold a wiki.

The namespace of a level has two dashes before each folder. The name of a repository never gives two, so a level cannot get the namespace of another repository. Two folders whose names differ only in capitals or signs still get the same one, and nothing warns about it.

A command can be killed at any moment, for example when an agent's time for it is up. So `scoped` first notes what the files held, in git's own folder, and the next command puts it back from there. It leaves a file alone that somebody has changed since, and says where the old content is. A lock keeps two commands apart. It ends with the process, so a command that was killed blocks nobody.

The rules in `.openwikiignore` go down folder by folder. OpenWiki does not need that, because there the last rule wins, but git never shows what is in a hidden folder, and the format says that it is git's.

## The versions

`tools/formats.toml` holds the version of OpenWiki and of both validators, and no other code names them. The guide names the version of OKF once, in `okf_version`, and somebody has to change that by hand. `tools/formats.py update` asks the npm registry and the two specifications for newer ones. It goes by the version that a specification states, not by its latest commit. `formats.py try` then writes a small wiki in a temporary folder, changes the code, updates the wiki with one more page, corrects a statement and a page while the code is the same, and checks the result. So it also shows whether `due` still understands what OpenWiki keeps.

The workflow `formats.yml` does both once a week. The job that runs the new programs may only read. The job that opens the pull request runs none of them. It looks up the versions again itself, and stops if they are not the ones that were tried. It runs only for the default branch.

The versions of the other tools stand in `TOOLS` and `GITLEAKS` in `check.py`, and somebody has to raise them by hand. For gitleaks that includes the SHA-256 of each file in `GITLEAKS_FILES`.
