# Common agent infrastructure

Small, free tools that keep a GitHub repository in order while AI coding agents and people work in it at the same time. They review and merge pull requests, run checks, stop private words from becoming public, share out the work and tidy up afterwards.

They are for anybody who lets agents such as Claude Code, Codex or Cursor work on a project, alone or in a team, in public or in private. Each tool works alone, so take one or take them all.

**State:** usable, and still growing. There are no numbered versions: you choose a commit, and nothing changes for you until you choose a newer one.

## When it helps

| You have this problem | Start with |
| --- | --- |
| Agents open more pull requests than you can read | [Review and merge](docs/review-and-merge.md), and [Checks](docs/checks.md) to go with it |
| Two agents do the same work, or overwrite each other's | [Coordination](docs/coordination.md) and [Git mend](docs/git-mend.md) |
| Something private could end up in a public repository | [Leak guard](docs/leaks.md) |
| Somebody has to fill in every release by hand | [Release](docs/release.md) |
| Old branches pile up | [Branch clean-up](docs/branch-cleanup.md) |
| Reviews and repairs go round in circles, or nobody knows whether a new rule helped | [Improving on purpose](docs/improving.md) |
| Nobody knows what the automation in your private repositories costs | [Budget](docs/budget.md) |
| The same files and settings drift apart in many repositories | [Shared files](docs/copies.md) and [A layer for your organization](docs/organization-layer.md) |

To build an agent of your own, use something else: nothing here is a framework for that. These tools work around the agents that you have already.

## Try it

The leak guard needs no account and no key, and changes nothing in your repository. This looks for a private word in one of your own git repositories. Run it in a new, empty folder that belongs to no repository. To see it find something, put in a word that you know is there:

```sh
git clone https://github.com/Level5Factory/common-agent-infrastructure-operations agent-tools
echo "Blue Heron" > private-terms.txt     # a word that must stay private
python3 agent-tools/tools/leaks.py --list private-terms.txt path/to/your/repository
```

If a file has the word, you see where, and never the word itself. If none has it, nothing is printed.

```text
path/to/your/repository/notes.md:1: list 1, line 1
leaks: 1 found.  The number is the line in the private list.
```

The [guide](docs/leaks.md) shows how git asks the guard before every push.

## What you need

- **Python 3.11 or later and git.** Some tools need nothing else. Those that read or change something on GitHub also need its [gh](https://cli.github.com) command, signed in.
- **GitHub**, for everything that deals with issues, pull requests or workflows. It is the only code host so far. [`hosts/hosting.py`](hosts/hosting.py) says what a file for another one has to do.
- **An AI model for some of them**, marked ◆ below. A review by a workflow uses a Claude subscription, or an API key for Claude, Gemini or Cloudflare, which can cost money. The reading and most comparisons need an API key. A review that your agent starts by itself, from the conversation in which it works, uses the plan that the agent runs on.
- **More for a few.** The documentation tool needs Node.js. It, the model choice and the issues from a plan need PyYAML too, if your files are YAML. The checks install the programs that they run.

GitHub's standard machines run workflows for public repositories free of charge. In a private one they use up the minutes of your plan.

## The tools

This is the whole list, so look here before you build a tool of your own. If nothing fits, [ask for one](docs/recurring-issues.md).

- **Kind:** an *action* is a step in a GitHub workflow. A *command* is a script that you or an agent runs.
- **Owner:** all of them belong to this repository. [Its issues](#questions-problems-and-ideas) are the place for faults and wishes.
- **Version:** the commit that you name. [Pin it](#use-an-action), and it changes only when you choose another one.
- **What it saves** depends on your work. No figures are published yet, so measure it on a few cases of your own.

**Changes and releases**

| Tool | What it does | Use something else if | Kind |
| --- | --- | --- | --- |
| [Checks](docs/checks.md) | For Python: build, types, tests, linter and a search for security holes. For any repository: a search for secrets, and checks of the workflows, the format of a wiki and shared files. For another language, you add jobs of your own | You only want the build and tests of another language than Python: an ordinary job of your own does that | Action |
| [Checks from a session](docs/session-checks.md) | The six kinds of check on one commit from the conversation in which an agent works, without a workflow or its minutes. Only what the change brings fails, also where comments would hide it, and a kind that is missing never counts as passed | Workflows run for free, as in a public repository, and the code has no old findings: Checks does it there, and nobody has to start it | Command |
| [Review and merge](docs/review-and-merge.md) ◆ | Has a model review each pull request, and merges it when the review and all checks pass | A person should merge each change: then take the review alone. Where a workflow's minutes cost money, as in a private repository, review from a session | Two actions |
| [Review and merge from a session](docs/land.md) ◆ | The same from the conversation in which an agent works, without a workflow or a key: a second agent, which knows nothing of the work, reviews the change | No agent's session is there to start it, such as for changes that people write | Command |
| [Main guard](docs/main-guard.md) | Opens an issue when a push goes around your pull requests or rewrites history | Your plan has rulesets or branch protection: set those up, because they stop such a push | Action |
| [Release](docs/release.md) | Checks that a pull request leaves every part ready to release, and prepares each release when it merges, with tag, text and files. A person publishes it, or whoever you trust publishes at once | Unfinished work may be in your main branch | Action |
| [Numbered builds](docs/numbered-builds.md) | Adds builds such as `1.4.0+0123` to your releases, and checks that the record of a full build fits the code that stands there | The full build fits into each pull request: run it there | Command, and hooks for the release action |

**Work that is shared out**

| Tool | What it does | Use something else if | Kind |
| --- | --- | --- | --- |
| [Coordination](docs/coordination.md) | Lets agents claim issues, hand them over and take a number that nobody else can take, without a server | Only one agent works at a time | Command |
| [Several agents in one repository](docs/working-together.md) | Rules for a team of agents that cannot talk to each other: from the issue to the merge, how to hand work over, and how to go on where another one stopped | One agent works at a time, or your agents have a place to talk | Guide |
| [Issues from a plan](docs/plan-issues.md) | Opens an issue for each package of a plan, says what each one waits for, and changes them when the plan changes | You have a handful of tasks, or change them on the issues themselves and not in a file: open them by hand | Command |
| [Git mend](docs/git-mend.md) | One call to commit, bring a branch up to date and push, even after a squash; to find the commit that brought work into the main branch; and to see who else changes the same files | Your main branch gets merge commits only: then `git pull origin main` brings a branch up to date, and after `git fetch`, `git branch -r --merged origin/main` lists the branches that were merged | Command |
| [Branch clean-up](docs/branch-cleanup.md) | Deletes branches whose pull request was merged, or was closed some time ago (30 days by default), and says why for each one. If you set it, also those of closed issues | Branches should only go when their pull request merges: GitHub has a setting for that | Action |

**What becomes public**

| Tool | What it does | Use something else if | Kind |
| --- | --- | --- | --- |
| [Licence check](docs/licences.md) | Fails when a dependency, an import or a code file brings in code under a licence that is not permissive | You need a full inventory of every licence: use a dedicated scanner | Command |
| [Leak guard](docs/leaks.md) | Stops a push that would carry private words, and checks any text for them. [Two more checks](docs/going-public.md) go with it | You look for passwords and keys, and not for words of your own: [gitleaks](https://github.com/gitleaks/gitleaks) knows their usual forms and can run before each commit. Checks runs it too, but only after the push | Command and git hook |
| [Going out](docs/going-out.md) | Collects all that a push or a post would make public for two readers, and refuses a push of what they have not read | A list of private words is enough for you: then take the leak guard alone. This one costs a reading each time | Command and git hook |
| [What is published already](docs/published.md) | Looks for the same private words in what stands in a repository on GitHub beside its files: issues, reviews, comments, releases and the wiki, and what was deleted or replaced and can still be read, such as old commits and logs | Only the files and commits matter: `leaks.py --history` reads those without asking GitHub | Command |
| [Report check](docs/report-check.md) | Says which parts a report, a message or its record on an issue lacks, by rules you set | Your reports are free text that nobody checks | Command |
| [Issue forms](docs/issue-forms.md) | Forms for problems, wishes and questions that any project can reuse, and how to add one of your own | You need an answer every time that these don't ask for: add a form of your own, in the way that the guide shows | Files to copy |
| [A README for strangers](docs/public-readme.md) | What the first page of a public repository has to answer, with an outline and a way to try it out | Only your own people read the repository | Guide |

**Quality over time**

| Tool | What it does | Use something else if | Kind |
| --- | --- | --- | --- |
| [Reading](docs/reading.md) ◆ | Has a model read the whole repository for faults, or for documentation that does not fit the code, and keeps what it finds in one issue | You want one change read: that is a review | Action |
| [Documentation](docs/documentation.md) ◆ | Has an agent write a wiki of the code that says which lines each statement rests on | A README and a few pages by hand say enough | Command |
| [Compare](docs/compare.md) ◆ | Shows how well a model or vendor reviews, on finished changes whose faults you know | You have no such changes yet: collect about ten faults first | Action |
| [Improving on purpose](docs/improving.md) | Ways to look back, choose between alternatives and stop in time, and a list of improvements that says when to look whether they helped | You plan improvements as issues already: add the number that you expect and the day to look there | Guide and command |

**Cost and long jobs**

| Tool | What it does | Use something else if | Kind |
| --- | --- | --- | --- |
| [Budget](docs/budget.md) | Shows what GitHub Actions and the reviews used in your private repositories, where it went and whether the pace fits | You need a limit that stops the spending: set it at GitHub or at the vendor | Command, or an action in a private repository |
| [GitHub allowance](docs/github-allowance.md) | Says in one line what is used of GitHub's storage for artifacts, caches and LFS and of this session's requests, and whether that is enough, to ration, or a reason to stop | You only want to know what Actions cost: that is the budget. Or you can open the billing page, which has the exact figures of the storage | Command |
| [Model choice](docs/models.md) | Says which model and effort a step gets, from how hard it is. Vendors, models and steps are your settings | One model with one effort does all the work | Command |
| [A long run that can be resumed](docs/long-run.md) | Runs a build or test run of hours on one machine, goes on from where a stopped run of the same commit stopped, and tells a pull request the result | The run fits under the runner's time limit, or you want many machines: use Split | Guide, workflow and script |
| [Offload](docs/offload.md) | Runs a long job on another machine, keeps the outputs that you name and tells an issue when it ends, so that an agent neither waits nor polls | The job takes a minute or two | Action |
| [Split](docs/split.md) | Cuts a long build or test run into slots of 50 minutes or less, and checks that every slot ran and passed | The run fits into one job | Action |

**Several repositories**

| Tool | What it does | Use something else if | Kind |
| --- | --- | --- | --- |
| [A layer for your organization](docs/organization-layer.md) | Holds your choice of tools and settings in one repository, which all others call | You have one repository: call the actions directly | Guide and workflows |
| [Shared files](docs/copies.md) | Keeps copies of files equal to their source, and brings them up to date | A link, or a call to a shared workflow, does the job | Command |
| [Audit](docs/audit.md) | Lists what each repository lacks: files, protection, security settings, passing workflows. Also says which repositories your lists of them have forgotten | You want faults mended: it only reads, and lists them | Command |

## Use an action

1. Copy its workflow from [`examples/`](examples) into `.github/workflows/` of your repository.
2. Replace `COMMIT` with the full name of a commit of this repository, such as [the newest one](https://github.com/Level5Factory/common-agent-infrastructure-operations/commits/main).
3. Add the settings file and the secret, if the guide names them.

[Main guard](docs/main-guard.md) is a good first one: it needs no settings and no key, and only ever opens an issue.

Do several repositories of one organization use these? Then let them call one repository of your own, which holds [your choice of tools and settings](docs/organization-layer.md).

## Use a command

Clone this repository, or mount it as a submodule, and run the script with `python3`. Most are in [`tools/`](tools), the one for coordination is in [`coordination/`](coordination), and the guide of each says how. Tell your agents about it in the file that they read, such as `AGENTS.md`. Several guides have a paragraph to copy.

## Questions, problems and ideas

[Open an issue](https://github.com/Level5Factory/common-agent-infrastructure-operations/issues/new/choose). There is a form for a problem, a change and a question, and one to [ask for a new tool](docs/recurring-issues.md). Report a security problem [in private](https://github.com/Level5Factory/common-agent-infrastructure-operations/security/policy).

Pull requests are welcome, written with or without an agent. [AGENTS.md](AGENTS.md) has the rules, for people too. The main one: a tool here fits any project, and what belongs to one project becomes a setting. A person looks at a pull request from a fork, so it can take a while.

## Licence

Licensed under either of the Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE)) or the MIT licence ([LICENSE-MIT](LICENSE-MIT)), at your option (SPDX: `MIT OR Apache-2.0`).

Unless you explicitly state otherwise, any contribution intentionally submitted for inclusion in the work by you, as defined in the Apache-2.0 licence, shall be dual licensed as above, without any additional terms or conditions.
