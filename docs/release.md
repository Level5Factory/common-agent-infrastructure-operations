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
| `tag` | yes | The line's name. Its releases are tagged `<tag>/v<x.y.z>`. |
| `title` | yes | The name shown on the release |
| `paths` | yes | The files the line owns. A folder ends in `/`. The closest match owns a file. |
| `version` | yes | A file that holds only `x.y.z`, or a `pyproject.toml`. Build metadata, as in `1.2.0+7`, is allowed and ignored. |
| `changelog` | yes | A file with a section `## x.y.z` for each version. The section becomes the release's text. |
| `package_version` | | A Python file whose `__version__` must agree |
| `requires` | | Lines this one needs, such as `["library 1.2.0"]`. They are released first. |
| `unversioned` | | Files of the line that may change without a new version |
| `setup` | | A command run once on the runner before the checks. It is skipped on your own computer. |
| `check` | | A command that must succeed. Its last line of output goes into the release's text. |
| `prepare` | | A command run before the assets are collected |
| `assets` | | Files to attach, as patterns |
| `archive` | | A folder to attach as `.tar.gz`, holding only what is in git |
| `package` | | A Python project to build and attach. Install `build` in `setup`. |
| `extra` | | A table for your own scripts. This tool ignores it. |

At the top of the file, `guarded` lists folders where every file must belong to a line, and `allowed` names the files that need not (`README.md` unless set).

`[hooks]` adds your own steps. `check` runs after the checks of a pull request, with `RELEASE_BASE` set. `publish` runs on the default branch before the releases.

## What a pull request is refused for

- A line changed and its version did not go up, or it went down.
- The changelog has no text for the version.
- The version is released already.
- Something the line requires was never released.
- A `check` command failed.

The commands in the settings run on your runner. Use the `pull_request` event as in the example, never `pull_request_target`, which would give a stranger's commands your token.
