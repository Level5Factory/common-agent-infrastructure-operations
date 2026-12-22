# Working on this repository

This repository is public, and other repositories run its code with permission to write. Keep both in mind.

- **Generic only.** Nothing from a particular project goes in: no names, links, issue numbers, rules or settings, in files, commits, branches, issues or pull requests. Examples are invented. Every text about a tool makes sense to somebody who knows none of the projects that use it: its description, uses and help, a request for it, commit messages and pull requests. Describe a problem by its kind, not by the case that led to it. A public tool that anybody can install may be named. One exception: the lines of a pull request's description that say who asked for it and link to the session that wrote it may stay there. Leave them out of the commit message.
- **Three checks before every push and post.** The leak guard with your private lists, your own reading, and a second reader who looks only for leaks. They cover code, commits with their messages, names of branches, everything written in issues and pull requests, and what a workflow is written to print or post. If one fails or can't run, push and post nothing. Report a leak that may be out already to the owner in private. See [Before anything becomes public](docs/going-public.md).
- **Settings come from the user's repository.** A tool that needs a new choice gets a setting with a safe default. A tool never deletes or overwrites work unless the user's settings say so.
- **No vendor is built in.** What a tool decides stays apart from the model, agent or code host that it talks to. What only one of them needs to know has a file of its own, as in [`vendors/`](vendors) and [`hosts/`](hosts), and all of these are called in the same way. The user's settings name the vendor: a new tool has no default for it, and older ones lose theirs one after the other. Where a vendor lacks something, the tool takes a fallback or leaves that part out, and says so. No fallback weakens a check: nothing merges but the commit that was reviewed, and private text never goes to a vendor that may train on it, or of which that is unclear. What belongs to one vendor by nature, such as an action for GitHub, says so by name.
- **No packages.** The tools use Python's standard library, git and gh. A command that is handed YAML also takes JSON, which needs no package. The tests use pytest and PyYAML. An action or a command whose job is to run another program installs it at a fixed version.
- **Never put `${{ }}` inside a `run` script.** Pass the value through `env`, so that text from an issue or a branch name cannot run as a command.
- **Text for a model starts with what stays the same.** Instructions, rules and files come first, and the change, the question or the task last, so that the next request finds the beginning in the cache. No times and no counters in instructions. What a tool prints for an agent is short, and always in the same order.
- **Changes come by pull request**, with a test that fails without the change. Run `python3 -m pytest -q`. No test may reach the network.
- **Do not move or rename a folder in `actions/`, or this repository.** GitHub does not redirect calls to an action, so every workflow that uses it would fail.
- **Licences.** Code taken from elsewhere is under a permissive licence, and its notice is kept.

<!-- OPENWIKI:START -->

## OpenWiki

This repository has a generated `openwiki/` evidence index. It is optional just-in-time context, not required startup reading.

- Do not enumerate, preload, or search wikis at task start. Use retrieval when the user asks for it, when unfamiliar architecture or dependency behavior materially affects the task, or when source inspection leaves an important uncertainty. Stop once the question is grounded.
- When those conditions apply and OpenWiki retrieval tools are available, use `openwiki_search` for just-in-time context and `openwiki_read` for the relevant complete sections. If search returns `workspace_required`, ask which listed workspace to use and retry with its ID.
- Use `openwiki_list_workspaces` or `openwiki_list_wikis` when workspace membership itself needs to be discovered.
- If the retrieval tools are unavailable, read `openwiki/quickstart.md` and follow its links to the relevant pages.
- Treat source code and tests as authoritative. A brief's unknowns and review items are verification gaps, not automatic requirements.
- Prefer the narrowest quiet validation that proves the changed behavior. Preserve complete failure output.

Use the repository's documented maintenance process to refresh generated pages after source changes. Check its configuration and completed runs before relying on automatic updates. Do not hand-edit generated OpenWiki pages unless explicitly asked; prefer updating source code/docs and letting OpenWiki regenerate.

<!-- OPENWIKI:END -->
