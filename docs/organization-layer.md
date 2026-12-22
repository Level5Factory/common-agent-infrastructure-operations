# A layer for your organization

An organization with several repositories needs only some of these tools, and wants the same settings everywhere. Put that choice in one repository of its own, between this one and the rest:

```text
common-agent-infrastructure-operations    every tool
your-org/shared                           the tools you use, with your settings, at one commit
your-org/app, your-org/library, ...       short workflows that call your-org/shared
```

A tool that you do not use never appears in your repositories. Raising a tool to a newer commit is one pull request in `shared`.

## Set it up

1. Mount this repository in `shared` as a submodule. You run the commands and read the guides from it.

   ```sh
   git submodule add https://github.com/Level5Factory/common-agent-infrastructure-operations common
   ```

2. Add one reusable workflow for each tool that you use. It holds the whole job and your settings. This is `.github/workflows/branch-cleanup.yml`:

   ```yaml
   name: branch clean-up
   on:
     workflow_call:
   jobs:
     tidy:
       runs-on: ubuntu-latest
       permissions:
         contents: write
         pull-requests: read
         issues: read
       steps:
         - uses: actions/checkout@v5
           with:
             ref: ${{ github.event.repository.default_branch }}
             fetch-depth: 0
         - uses: Level5Factory/common-agent-infrastructure-operations/actions/branch-cleanup@COMMIT
   ```

3. Run `python3 common/tools/pins.py set common main`. It writes the commit in place of `COMMIT`, there and in every other workflow.
4. Run `python3 common/tools/pins.py check common` on every pull request, with `submodules: true` in the checkout.

The submodule alone is not enough. GitHub Actions downloads a repository without its submodules, so a workflow cannot reach an action through `common/`. The tool keeps both at the same commit.

## Use it in a repository

A repository says when a workflow runs and what it may do:

```yaml
name: branch clean-up
on:
  pull_request:
    types: [closed]
  workflow_dispatch:
permissions:
  contents: write
  pull-requests: read
  issues: read
jobs:
  tidy:
    uses: your-org/shared/.github/workflows/branch-cleanup.yml@main
```

`@main` brings a change in `shared` to every repository at once, so let a person merge changes to its workflows. Name a full commit instead if each repository should choose for itself. If `shared` is private, allow your other repositories to use it in its Actions settings.

A repository that already has its own jobs can call a small action in `shared` instead of a whole workflow. Such an `action.yml` has the same `uses:` line under `runs.steps`, and `pins.py` keeps it at the same commit too.
