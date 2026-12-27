# Common agent infrastructure

Small tools for repositories where several agents and people work at once. They keep releases, branches and shared work in order. Any project may use them, public or private.

| Tool | What it does | How you use it | Guide |
| --- | --- | --- | --- |
| Release | Checks that a pull request leaves every part ready to release, and makes the releases when it merges | GitHub action | [docs/release.md](docs/release.md) |
| Branch clean-up | Deletes branches that are merged or whose issue is closed, and says why for each one | GitHub action | [docs/branch-cleanup.md](docs/branch-cleanup.md) |
| Main guard | Opens an issue when a push goes around your pull requests or rewrites history | GitHub action | [docs/main-guard.md](docs/main-guard.md) |
| Review and merge | Has Claude review each pull request, and merges it when the review, the tests and the scans all pass | Two GitHub actions | [docs/review-and-merge.md](docs/review-and-merge.md) |
| Review and merge from a session | Lets an agent have its pull request reviewed by a second agent with a fresh context, and merge it when the review and all checks pass. It needs no key | Command, `tools/land.py` | [docs/land.md](docs/land.md) |
| Reading | Has Claude read the whole repository for faults, or for documentation that does not fit the code, and keeps what it finds in one issue | GitHub action | [docs/reading.md](docs/reading.md) |
| Compare | Has another model or vendor review finished changes whose faults you know, and shows what it finds beside them | GitHub action | [docs/compare.md](docs/compare.md) |
| Checks | Runs the build, types, tests, linter, scans for secrets and security holes, and checks of the documentation that fit what is in the repository | GitHub action | [docs/checks.md](docs/checks.md) |
| Audit | Lists what each repository of an organization lacks: files, protection, security settings, passing workflows | Command, `tools/audit.py` | [docs/audit.md](docs/audit.md) |
| Leak guard | Stops a push that would carry private terms, and checks any text for them. It never prints the term | Command and git hook, `tools/leaks.py` | [docs/leaks.md](docs/leaks.md), and [the two checks that go with it](docs/going-public.md) |
| Shared files | Keeps copies of files that several repositories share equal to their source, and brings them up to date | Command, `tools/copies.py` | [docs/copies.md](docs/copies.md) |
| Budget | Shows what GitHub Actions and the reviews used, where it went and whether the pace fits. It needs no key. For private repositories | GitHub action | [docs/budget.md](docs/budget.md) |
| Documentation | Has an agent write a wiki of the code that says which lines each statement rests on, in open formats: OpenWiki, OKF and AI-XF | Command, `tools/wiki.py` | [docs/documentation.md](docs/documentation.md) |
| Model choice | Says which model and effort a step gets, from how hard it is to work out and to do. Vendors, models, levels and steps are your settings | Command, `tools/models.py` | [docs/models.md](docs/models.md) |
| Git mend | Shows in one call whether work is in the main branch and which commit brought it, even after a squash, and who else changes the same files | Command, `tools/git_mend.py` | [docs/git-mend.md](docs/git-mend.md) |
| Bets | Keeps the changes that should improve something, with the number that you expect, and says when to look whether it came true | Command, `tools/bets.py` | [docs/improving.md](docs/improving.md), with ways to look back, to choose and to stop in time |
| Coordination | Lets agents claim issues, hand them over and take a number that nobody else can take, without a server | Command, `coordination/agent_claims.py` | [docs/coordination.md](docs/coordination.md) |
| Offload | Runs a long job on a GitHub-hosted machine or on a runner of your own, keeps its outputs when it stops and tells an issue when it ends, so an agent neither waits nor polls | GitHub action `actions/offload`, with the workflow `examples/offload.yml` and the setup script `tools/runner_setup.sh` | [docs/offload.md](docs/offload.md) |
| Split | Cuts a long build or test run into slots of 50 minutes or less, each on a machine of its own choosing, and checks that every slot ran and passed | GitHub action `actions/split`, with the workflow `examples/split.yml` | [docs/split.md](docs/split.md) |

**Do several repositories of one organization use these?** Then they do not call this repository. They call one of the organization's own, which holds its choice of tools and settings: see [A layer for your organization](docs/organization-layer.md).

Each tool works alone. They need Python 3.11 or later, git and the [gh](https://cli.github.com) command, and no other package. There are some exceptions: the wiki also needs Node.js and PyYAML, the review a Claude subscription or API key, the reading and most comparisons an API key, the model choice PyYAML if your files are YAML, and the checks install the tools that they run. GitHub is the only code host so far, and [`hosts/hosting.py`](hosts/hosting.py) says what a file for another one has to do.

## Use an action

This is for a repository on its own, or for the one that holds your organization's choice.

1. Copy its workflow from [`examples/`](examples) into your `.github/workflows/`.
2. Replace `COMMIT` with the full name of a commit of this repository, such as [the newest one](https://github.com/Level5Factory/common-agent-infrastructure-operations/commits/main). A fixed commit means that a change here reaches you only when you choose it.
3. Add the settings file if the tool takes one.

Private repositories can use these actions too.

## Use the coordination tool

Copy `coordination/agent_claims.py` into your project, or mount this repository as a submodule. Then:

```sh
export CLAIMS_AGENT=ann
python3 agent_claims.py claim 12          # exactly one agent can hold issue 12
python3 agent_claims.py release 12
```

## What belongs here

Tools that any project could use, which read their settings from the project that uses them. A rule, name or setting that belongs to one project stays in that project.

Does something cost you time or tokens again and again, go wrong too often, or take too many steps? [Ask for a tool](docs/recurring-issues.md).

To change something here, see [AGENTS.md](AGENTS.md).

## Licence

Licensed under either of the Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE)) or the MIT licence ([LICENSE-MIT](LICENSE-MIT)), at your option (SPDX: `MIT OR Apache-2.0`).

Unless you explicitly state otherwise, any contribution intentionally submitted for inclusion in the work by you, as defined in the Apache-2.0 licence, shall be dual licensed as above, without any additional terms or conditions.
