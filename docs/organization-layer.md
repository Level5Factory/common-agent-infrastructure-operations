# A layer for your organization

An organization with several repositories needs only some of these tools, and wants the same settings everywhere. Put that choice in one repository of its own, between this one and the rest. The others call only that one:

```text
common-agent-infrastructure-operations    every tool
your-org/shared                           the tools you use, with your settings, at one commit
your-org/app, your-org/library, ...       short workflows that call your-org/shared
```

A tool that you do not use never appears in your repositories. Raising a tool to a newer commit is one pull request in `shared`.

## Keep private things in a private one

If `shared` is public, nothing private may go through it: no private workflow, setting, name or rule. Give those a private repository beside it:

```text
your-org/shared             public    tools and settings that anybody may see
your-org/shared-internal    private   workflows and settings that only you may see
```

A private repository can call both. A public one can call only `shared`, because GitHub [does not let it use a private workflow](https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations). `shared-internal` is set up in the same way, with a submodule and pins of its own. Its workflows may also call those in `shared` and add to them. `shared` never mentions what is in it.

What cannot be called, such as a security policy or a part of the instructions for agents, can be [copied and kept equal](copies.md).

## Set it up

1. Mount this repository in `shared` as a submodule. You run the commands and read the guides from it.

   ```sh
   git submodule add https://github.com/Level5Factory/common-agent-infrastructure-operations common
   ```

2. Copy the workflows that you use from [`examples/organization-layer/`](../examples/organization-layer) to `.github/workflows/`, always with `pins.yml`. Each holds the whole job, so put your settings there: what to delete and when, which runner, how long a job may take.

   | Workflow | What it calls |
   | --- | --- |
   | `checks.yml` | [Checks](checks.md). A private repository calls it with `one-job: true`, and pays for one job |
   | `branch-cleanup.yml` | [Branch clean-up](branch-cleanup.md) |
   | `code-scanning.yml` | Nothing here: GitHub's CodeQL. See [code scanning](checks.md#githubs-own-code-scanning) |
   | `main-guard.yml` | [Main guard](main-guard.md) |
   | `pins.yml` | Nothing. It checks the layer itself |

   For another tool, turn its workflow in [`examples/`](../examples) into one like these: `on: workflow_call`, and the permissions in the job. If your repositories can name files of their own for `by-hand` of [review and merge](review-and-merge.md), put `default` on a line above theirs, because what a repository names would take its place.

3. Run `python3 common/tools/pins.py set common main`. It writes the commit in place of `COMMIT`, in every workflow.

4. Copy [`.github/dependabot.yml`](../.github/dependabot.yml) too, with only `/` under `directories`. The workflows name other people's actions by commit, so they stay at one version until somebody raises it. Dependabot does that in one pull request each month. The workflows on its pull requests [get none of your secrets for Actions](https://docs.github.com/en/code-security/reference/supply-chain-security/troubleshoot-dependabot/dependabot-on-actions), so have these [reviewed in a session](land.md).

The submodule alone is not enough. GitHub Actions downloads a repository without its submodules, so a workflow cannot reach an action through `common/`. The tool keeps both at the same commit.

## See whether it is up to date

```sh
python3 common/tools/pins.py behind common
```

It says how many commits this repository has that your layer lacks, such as `common is at COMMIT, 12 commits behind the default branch.` It changes nothing. Name a branch at the end to compare with that one. To catch up, run `set` as in step 3, in a pull request.

It works for any other submodule too, also in a repository that has no workflow.

## Use it in a repository

A repository says when a workflow runs and what it may do:

```yaml
name: branch clean-up
on:
  pull_request:
    types: [closed]
  workflow_dispatch:
permissions: # as many as the called job has, or GitHub refuses to start it
  contents: write
  pull-requests: read
  issues: read
jobs:
  tidy:
    uses: your-org/shared/.github/workflows/branch-cleanup.yml@main
```

`@main` brings a change in `shared` to every repository at once, so let a person merge changes to its workflows. Name a full commit instead if each repository should choose for itself. In a private repository, first allow your other repositories to use it, in its Actions settings.

A repository that already has its own jobs can call a small action in `shared` instead of a whole workflow. Such an `action.yml` has the same `uses:` line under `runs.steps`, and `pins.py` keeps it at the same commit too.
