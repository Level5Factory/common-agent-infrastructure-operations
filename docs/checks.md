# Checks

One action that runs the six kinds of check that [review and merge](review-and-merge.md) asks for, one for documentation and one for shared files. It looks at what is in the repository and runs what fits.

| Kind | What it does |
| --- | --- |
| `build` | Reads every Python, JSON, TOML and YAML file, and builds the package if `pyproject.toml` describes one |
| `types` | [mypy](https://mypy.readthedocs.io) on the Python files |
| `tests` | [pytest](https://docs.pytest.org). Code without any test fails |
| `lint` | [ruff](https://docs.astral.sh/ruff/) on the Python files, [actionlint](https://github.com/rhysd/actionlint) on the workflows |
| `secrets` | [gitleaks](https://github.com/gitleaks/gitleaks) on every commit up to this one, and on the files |
| `security` | [bandit](https://bandit.readthedocs.io) on the Python files, [zizmor](https://docs.zizmor.sh) on the workflows and actions, from medium severity |
| `docs` | The validators of [OKF](https://github.com/open-knowledge-format/open-knowledge-format) and [AI-XF](https://github.com/DavidROliverBA/ai-xf-format), on each folder that says it has that format: an `index.md` with `okf_version`, or a `manifest.ai-xf.yaml`. See [Documentation](documentation.md) |
| `copies` | The copies that `copies.toml` names are as in their source. See [Shared files](copies.md) |

A kind that finds none of its files passes and says so. So a repository that holds only text passes `types` today, and the check starts to count with the first line of code.

## Set it up

1. Copy [`examples/checks.yml`](../examples/checks.yml) to `.github/workflows/`, and put a commit of this repository in place of `COMMIT`.
2. In the workflow that merges, name the jobs under `checks`, as the [example](../examples/review-and-merge.yml) does.

**In a private repository, run them all in one job.** GitHub bills [each job as at least a whole minute](https://docs.github.com/en/billing/reference/actions-runner-pricing), and most kinds take a few seconds. Take out `strategy` and `name`, and set `kind: all`. The log has a section for each kind, and its last line says which ones failed. The name of the job then covers all kinds in the workflow that merges. A repository that calls [your organization's layer](organization-layer.md) gives `one-job: true` instead. Jobs of their own show sooner what failed, and cost nothing in a public repository.

In one job all kinds share one Python, one time limit and one machine. The code of a pull request runs there too, for `build` and `tests`, and could disturb the scans that follow. So keep separate jobs if people whom you don't know may open pull requests.

If the repository has a job of its own for a kind, such as tests on several versions, take that kind out of the list and name your job instead.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `kind` | | The kind of check to run, or `all` for every kind one after the other |
| `skip` | none | Files to leave out of every kind but `secrets`, one pattern on each line |
| `install` | none | What `types` and `tests` need besides their own tool, as pip takes it, one on each line, such as `.[test]` |

Each tool also reads its own settings from your repository. ruff uses its standard rules unless you select some. A change to those settings can switch a check off, so a person merges it. Add `pyproject.toml` to `by-hand`, below `default`, if it holds any.

A workflow has to name every action and workflow of somebody else by commit. One that belongs to the same owner as your repository may be named by branch, so that your repositories can follow [your organization's layer](organization-layer.md). A `zizmor.yml` of your own replaces this rule.

Only Python code gets types, tests and a security scan so far. For another language, add jobs of your own.

## GitHub's own code scanning

In a public repository, also turn on GitHub's [code scanning](https://docs.github.com/en/code-security/code-scanning/introduction-to-code-scanning/about-code-scanning), which is free there. It follows data through the code, so it finds faults that `security` cannot see, and it knows more languages. There are two ways, and only one of them at a time:

- **A switch**, best for a few repositories. Somebody who administers the repository opens its settings: **Advanced Security**, **CodeQL analysis**, **Set up**, **Default** ([GitHub's guide](https://docs.github.com/en/code-security/how-tos/find-and-fix-code-vulnerabilities/configure-code-scanning/configure-code-scanning)). It needs no file, and GitHub keeps it up to date.
- **A workflow**, best for many repositories, or if agents set them up, because it needs nobody at the settings. [Your organization's layer](organization-layer.md) holds [`code-scanning.yml`](../examples/organization-layer/code-scanning.yml), and each repository calls it as below. It scans workflows, and Python where there is any. Name other languages under `languages`, if CodeQL [can read them without a build](https://docs.github.com/en/code-security/code-scanning/creating-an-advanced-setup-for-code-scanning/codeql-code-scanning-for-compiled-languages). It does nothing in a private repository, because GitHub asks for a paid plan there. If you have one, take the job's `if` out of your layer's copy, and add `actions: read` to the permissions there and in each caller. The workflow names CodeQL's action by commit, so [let Dependabot raise it](organization-layer.md#set-it-up).

```yaml
name: code scanning
on:
  pull_request:
  push: # what GitHub compares a pull request with
    branches: [main]
  schedule: # new rules find faults in code that nobody has changed
    - cron: "41 5 * * 2"
permissions: # as many as the called job has, or GitHub refuses to start it
  contents: read
  security-events: write
jobs:
  scan:
    uses: your-org/shared/.github/workflows/code-scanning.yml@main
```

Either way, GitHub adds a check with what the scan found. It [fails](https://docs.github.com/en/code-security/how-tos/manage-security-alerts/manage-code-scanning-alerts/triage-alerts-in-pull-requests) if the change brings a finding of the severity error, critical or high, and like every check that fails, that stops [the merge](review-and-merge.md). Milder findings are shown on the pull request and stop nothing. If a finding is wrong, somebody who may write to the repository dismisses it there and says why.

The merge waits for every workflow that runs on the commit, and the scan ends only once GitHub has worked out the findings. But nobody would notice a scan that never started. So also name the scan itself under `checks`: for this workflow as `code scanning: scan / scan`, and for the switch with a line for each language, such as `code scanning: Analyze (python)`. Except for the six kinds that the merge asks for, what stands before the colon is only a label of your own. What follows it is the name that GitHub shows for the check. Do this only where the scan runs, because the merge takes a named check that was skipped as one that did not run.

A merge by the workflow of [review and merge](review-and-merge.md#know-before-you-rely-on-it) starts no scan of your main branch, because GitHub starts nothing for its built-in token. The change was scanned in its pull request, and the main branch follows with the weekly scan.
