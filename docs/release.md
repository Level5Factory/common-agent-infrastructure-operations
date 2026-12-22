# Release

For a repository that holds one or more parts, each with its own version. A part is called a *release line*.

The rule is that the default branch holds only finished work. A pull request that changes a line also raises its version and says what changed. When it merges, the release is made. Nobody pushes a tag by hand.

## Set it up

1. Copy [`examples/release.yml`](../examples/release.yml) to `.github/workflows/`.
2. Copy [`examples/release-lines.toml`](../examples/release-lines.toml) to `.github/` and describe your lines.
3. Try it: `python3 release.py publish --dry-run` says what would be released.

## Settings of a line

| Key | Needed | Meaning |
| --- | --- | --- |
| `tag` | yes | The line's name. Its releases are tagged `<tag>/v<x.y.z>` unless `tag_format` says otherwise. |
| `title` | yes | The name shown on the release |
| `paths` | yes | The files the line owns. A folder ends in `/`. The closest match owns a file. |
| `version` | yes | The file that holds the version `x.y.z`: a file with nothing else in it, a `pyproject.toml`, or any file with `version_pattern`. Build metadata, as in `1.2.0+7`, is allowed and ignored. |
| `version_pattern` | | A regular expression that finds the version in that file, with one group around it. `^` and `$` match at each line. |
| `same_version` | | Other places that must hold the same version, each as `{ file = "...", pattern = "..." }` |
| `changelog` | yes | A file with a section `## x.y.z` for each version. The section becomes the release's text. |
| `package_version` | | Short for a `same_version` on the `__version__` of a Python file |
| `requires` | | Lines this one needs, such as `["library 1.2.0"]`. They are released first. |
| `unversioned` | | Files of the line that may change without a new version |
| `setup` | | A command run once on the runner before the checks. It is skipped on your own computer. |
| `check` | | A command that must succeed. Its last line of output goes into the release's text. |
| `prepare` | | A command run before the assets are collected |
| `assets` | | Files to attach, as patterns. Each is named `<tag>-<x.y.z>-<file>` on the release. |
| `archive` | | A folder to attach as `.tar.gz`, holding only what is in git |
| `package` | | A Python project to build and attach. Install `build` in `setup`. For another language, build in `prepare` and name the results in `assets`. |
| `extra` | | A table for your own scripts. This tool ignores it. |

Settings for the whole repository stand at the top of the file:

| Key | Unless set | Meaning |
| --- | --- | --- |
| `tag_format` | `{line}/v{version}` | How a tag is written. A repository with one line can use `v{version}`. Do not change it after the first release, because the tool looks for earlier releases under the new form. |
| `changelog_heading` | `## {version}` | How a version's section in the changelog begins. Text after the version, such as a date, is allowed. |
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

`[hooks]` adds your own steps. `check` runs after the checks of a pull request, with `RELEASE_BASE` set to the branch that it goes into, such as `origin/main`. `publish` runs on the default branch before the releases. The releases themselves are made with `gh`, so the example leaves no credentials for git behind. If your `publish` hook runs `git push`, take `persist-credentials: false` out of the `publish` job.

## What a pull request is refused for

- A line changed and its version did not go up, or it went down.
- The changelog has no text for the version.
- The version is released already.
- Something the line requires was never released.
- A `check` command failed.

The commands in the settings run on your runner. Use the `pull_request` event as in the example, never `pull_request_target`, which would give a stranger's commands your token.
