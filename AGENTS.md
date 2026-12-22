# Working on this repository

This repository is public, and other repositories run its code with permission to write. Keep both in mind.

- **Generic only.** Nothing from a particular project goes in: no names, links, issue numbers, rules or settings, in files, commits, branches, issues or pull requests. Examples are invented. One exception: the lines of a pull request's description that say who asked for it and link to the session that wrote it may stay there. Leave them out of the commit message.
- **Settings come from the user's repository.** A tool that needs a new choice gets a setting with a safe default. A tool never deletes or overwrites work unless the user's settings say so.
- **No packages.** The tools use Python's standard library, git and gh. Where one also reads YAML, it works without PyYAML too. The tests use pytest and PyYAML. An action or a command whose job is to run another program installs it at a fixed version.
- **Never put `${{ }}` inside a `run` script.** Pass the value through `env`, so that text from an issue or a branch name cannot run as a command.
- **Changes come by pull request**, with a test that fails without the change. Run `python3 -m pytest -q`. No test may reach the network.
- **Do not move or rename a folder in `actions/`, or this repository.** GitHub does not redirect calls to an action, so every workflow that uses it would fail.
- **Licences.** Code taken from elsewhere is under a permissive licence, and its notice is kept.
