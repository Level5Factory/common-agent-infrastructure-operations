# Release

For a repository that holds one or more parts, each with its own version. A part is called a *release line*.

The rule is that the default branch holds only finished work. A pull request that changes a line also raises its version and says what changed. When it merges, the tool prepares the release with its tag, text and files, and [a person publishes it](#who-publishes). Nobody pushes a tag or fills in a release by hand.

## Set it up

1. Copy [`examples/release.yml`](../examples/release.yml) to `.github/workflows/`, and put a commit of this repository in place of `COMMIT`, twice.
2. Copy [`examples/release-lines.toml`](../examples/release-lines.toml) to `.github/` and describe your lines.
3. Merge both. A line whose version has no release yet gets its first draft right away.

To see beforehand what is due, clone this repository beside your own, and in yours run `python3 ../common-agent-infrastructure-operations/actions/release/release.py publish --dry-run`. This takes Python 3.11 or later, `gh` with your account, and whatever `setup` installs, because it leaves that out on your own computer.

## What starts it

- **A push to the default branch**, such as the merge of a pull request.
- **By hand or by an agent:** `gh workflow run release.yml`, or *Run workflow* on the page of the workflow. With `-f dry-run=true` it only says what is due. You can start it at any time: what is released, or waits as a draft, is not made again. Only a `publish` hook of yours runs each time.
- **After a merge by a workflow.** GitHub starts nothing on a push that was made with its built-in token, but it does start what such a token asks for by name. So give the job that merges `actions: write`, and this as its last step:

  ```yaml
        - run: gh workflow run release.yml --repo "$GITHUB_REPOSITORY"
          env:
            GH_TOKEN: ${{ github.token }}
  ```

## Who publishes

Unless you set something else, a person does. Each release waits as a draft, which only those see who may write to the repository. It has everything already: the tag, the text, the files and the mark of a pre-release. Open it from the summary of the run, choose *Edit*, read it, and press *Publish release*. Look at *Set as the latest release* there too, because a draft can't hold that choice. Only then does GitHub make the tag, on the commit that the draft was made from.

`publish_at_once` names the accounts that need no second look:

| `publish_at_once` | What is published at once |
| --- | --- |
| `[]`, the default | Nothing. Every release waits as a draft |
| `["ann"]` | The versions that a merge or push by Ann raises. If Ann starts the workflow by hand, all that is due and has no draft yet, whoever raised it. If somebody else runs it again, nothing |
| `["*"]` | Everything, whoever started it. This tool did so before it had the setting |

- **GitHub sees accounts, not people.** An agent that works with Ann's account is Ann. The right to push and the right to publish are also one there, `contents: write`. So a draft makes sure that nothing is published unless somebody means to, but it doesn't stop a program whose token may write. A [ruleset for tags](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets) can say who may create them.
- **When in doubt, a release waits.** If two pushes come close together, GitHub may run the workflow only for the later one. What the earlier one raised then becomes a draft, even if Ann merged it. So does the first version of a line, and one whose version can't be read as it was before the push, because its `version` file moved or is written in another way.
- **A line waits with what it requires.** While that is a draft, the line becomes one too, even if it could be published at once. The summary says which one to publish first.
- **Guard the settings file**, because it decides this and holds commands that run with a token that may write. [Review and merge](review-and-merge.md) leaves a change to it to a person, unless you set its `by-hand` to something else. If you give the file another name with `config`, add that name there.
- **GitHub tells nobody that a draft waits.** The log and the summary of the run link to it. For anything more, use the action's output `waiting` in a next step.
- **A draft is never changed or replaced**, because somebody may have edited it. If you delete it, the next run makes it anew. If you don't want the release, leave the draft there until the version goes up. The next version gets a draft of its own. No other line can require the version that you left out, so raise its `requires` to the next one. One whose title begins with *Unfinished* is what a stopped run left behind: delete it.
- **What comes after a release**, such as an upload to a package index, goes into a workflow `on: release` with `types: [published]`. It starts when a person publishes the draft, but not after a release at once, which is made with the built-in token. There, use the output `released` in a next step of the same job. Give that step `if: ${{ !cancelled() && steps.NAME.outputs.released }}`, with the `id` of the release step as `NAME`. Otherwise it is left out when a run releases one line and fails at another, and no later run names the first one again.
- **Without drafts, nothing is published.** If a code host has none, the run fails and says so.

## Pre-releases

A version can be a pre-release, written as [SemVer](https://semver.org) does it, `1.2.0-rc.1`, or as [Python](https://packaging.python.org/en/latest/specifications/version-specifiers/) does, `1.2.0rc1`, `1.2.0a1`, `1.2.0b1` or `1.2.0.dev1`. It needs a section of its own in the changelog, and its release is marked as a pre-release.

It comes before its version: `1.2.0-rc.1`, then `1.2.0`. So a line that requires `library 1.2.0` does not take `1.2.0-rc.1`. If two files of a line spell it in two ways, `1.2.0rc1` and `1.2.0-rc.1`, `a1` and `alpha.1`, or `b1` and `beta.1`, they still agree. The changelog and `requires` write it as the `version` file does, and so does the tag. In SemVer put a dot before the number, because `rc10` comes before `rc9` there, and `rc.10` after `rc.9`.

## Settings of a line

| Key | Needed | Meaning |
| --- | --- | --- |
| `tag` | yes | The line's name. Its releases are tagged `<tag>/v<x.y.z>` unless `tag_format` says otherwise. |
| `title` | yes | The name shown on the release |
| `paths` | yes | The files the line owns, from the root of the repository. A folder ends in `/`, and `./` is everything. The closest match owns a file. |
| `version` | yes | The file that holds the version `x.y.z` or a [pre-release](#pre-releases): a file with nothing else in it, a `pyproject.toml`, or any file with `version_pattern`. Build metadata, as in `1.2.0+7`, is allowed and ignored. |
| `version_pattern` | | A regular expression that finds the version in that file, with one group around it. `^` and `$` match at each line. |
| `same_version` | | Other places that must hold the same version, each as `{ file = "...", pattern = "..." }` |
| `changelog` | yes | A file with a section `## x.y.z` for each version. The section becomes the release's text. |
| `package_version` | | Short for a `same_version` on the `__version__` of a Python file |
| `requires` | | Lines this one needs, such as `["library 1.2.0"]`. They come first. |
| `unversioned` | | Files of the line that may change without a new version. To release only now and then, name its `paths` here too |
| `setup` | | A command run once on the runner before the checks. It is skipped on your own computer. |
| `check` | | A command that must succeed. Its last line of output goes into the release's text. |
| `prepare` | | A command run before the assets are collected |
| `assets` | | Files to attach, as patterns. Each is named `<tag>-<x.y.z>-<file>` on the release. |
| `archive` | | A folder to attach as `.tar.gz`, holding only what is in git. `.` is the whole repository |
| `package` | | A Python project to build and attach. Install `build` in `setup`. For another language, build in `prepare` and name the results in `assets`. |
| `extra` | | A table for your own scripts. This tool ignores it. |

Settings for the whole repository stand at the top of the file:

| Key | Unless set | Meaning |
| --- | --- | --- |
| `tag_format` | `{line}/v{version}` | How a tag is written. A repository with one line can use `v{version}`. Do not change it after the first release, because the tool looks for earlier releases under the new form. |
| `changelog_heading` | `## {version}` | How a version's section in the changelog begins. Text after the version, such as a date, is allowed. |
| `publish_at_once` | none | The accounts whose runs publish at once. See [Who publishes](#who-publishes) |
| `guarded` | none | Folders where every file must belong to a line |
| `allowed` | `README.md` | Names of files there that need not |

For example, a JavaScript project with one version:

```toml
tag_format = "v{version}"

[[line]]
tag = "app"
title = "The app"
paths = ["src/", "package.json"]
version = "package.json"
version_pattern = '^  "version": "([^"]+)"'
changelog = "CHANGELOG.md"
prepare = "npm ci && npm pack"
assets = ["*.tgz"]
```

`[hooks]` adds your own steps. `check` runs after the checks of a pull request, with `RELEASE_BASE` set to the branch that it goes into, such as `origin/main`. `publish` runs on the default branch before the releases, also when they only become drafts. Each command in the settings finds the folder of this action in `RELEASE_ACTION` and the path of the settings in `RELEASE_CONFIG`. [Numbered builds](numbered-builds.md) are such hooks. The releases themselves are made with `gh`, so the example leaves no credentials for git behind. If your `publish` hook runs `git push`, take `persist-credentials: false` out of the `publish` job.

## What a pull request is refused for

- A line changed and its version did not go up, or it went down.
- The version is the same pre-release as before in another spelling.
- The changelog has no text for the version.
- The version is released already.
- Something the line requires was never released.
- A `check` command failed.

The commands in the settings run on your runner. Use the `pull_request` event as in the example, never `pull_request_target`, which would give a stranger's commands your token.
