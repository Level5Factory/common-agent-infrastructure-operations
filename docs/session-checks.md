# Checks from a session

`tools/session_checks.py` runs the six kinds of check on a change from the session in which an agent works. It needs no workflow and none of its minutes, and it fails only for what the change brings. So it also fits a repository whose code has old findings that nobody has time to mend.

```sh
cp examples/session-checks.toml .github/session-checks.toml                 # then put your commands and folders in it
git fetch origin
python3 tools/session_checks.py --commit HEAD --report /tmp/checks.txt      # on that commit alone, before you merge
python3 tools/session_checks.py                                             # on the files as they are, while you work
```

It needs Python 3.11 or later on Linux or macOS, git, bash and curl, and Go where gitleaks has no ready program, as on macOS. The first run installs the tools into `~/.cache/session-checks`, at the versions that [`check.py`](../actions/check/check.py) names, and later runs find them there. You can delete that folder at any time.

## This or the action

| | [Checks](checks.md), the action | This command |
| --- | --- | --- |
| Runs | By itself, in a workflow | When a session starts it |
| Fails on | Any finding | A finding that the base does not have |
| Comments such as `noqa`, `nosec` and `type: ignore` | Hide a finding | Hide nothing. A new one that hides something from mypy is itself a finding |
| Skipped tests | Pass | Pass up to the number that you agreed |
| A kind without anything to check | Passes, except code without tests | Fails, unless the settings say that the repository holds only texts |
| A changed file that no check reads | Passes | Fails |
| Secrets | In every commit up to this one | In every commit since the base |
| Workflows | actionlint and zizmor | zizmor |
| Formats of a wiki, shared files | Yes | No |

With `--commit` it checks out the commit in a clean folder, so neither files that you forgot to commit nor anything that an earlier run left behind can help a check pass. Your own files stay as they are.

## The kinds

| Kind | What fails |
| --- | --- |
| `secrets` | [gitleaks](https://github.com/gitleaks/gitleaks) finds a secret in a file as any commit since the base leaves it, also one that a later commit takes out, because whoever gets the commits gets it too. On the files as they are, it also reads what is not committed yet |
| `lint` | [ruff](https://docs.astral.sh/ruff/) has a new finding, a shell script cannot be read, or no check reads a changed file that may be code |
| `types` | [mypy](https://mypy.readthedocs.io) has a new finding, or the change tells it to look away: with `type: ignore`, `no_type_check`, a `mypy:` comment, or code that only runs when nobody checks types. In tests, its findings in functions without annotations don't count |
| `security` | [bandit](https://bandit.readthedocs.io) has a new finding of at least medium severity and confidence, or a new password in the code. In tests only high severity counts. [zizmor](https://docs.zizmor.sh) has a new finding, of any severity, in a changed workflow or action |
| `build` | One of your commands fails |
| `tests` | One of your commands fails, pytest skips more than `skips` allows, or it skips a whole file that `skipped_files` does not name |

A finding is old if the base has the same one in the same file, on a line with the same text. So it may move, and its file may get another name. A second one like it is new.

Where only text and data changed, the tools don't read the Python again. If the base itself cannot be read, for example because of a syntax error, every finding counts as new, so that a repair can pass.

**A repository that holds only texts** says `text = true`. Then `build` fails on a JSON, TOML or YAML file that cannot be read, and `tests` on a link in a Markdown file to a file that is not there. `lint`, `types` and `security` fail on anything that could run: a script, a link, a submodule, a workflow, or settings outside of `.github/` and `docs/`. Name what you vouch for, such as a workflow, under `vouched`. zizmor still reads it. Here only files that git tracks count, so run `git add` before you try it on the files as they are.

## Settings

They are in `.github/session-checks.toml`, and [`examples/session-checks.toml`](../examples/session-checks.toml) has them all. Unknown ones are refused.

**They are read from the base**, so a change cannot loosen its own checks. Only where the base has none do those of the change count, and the report says so. A new setting works from the next change on: put it into a small change of its own first. A change that deletes the file does not pass.

| Setting | Default | What it does |
| --- | --- | --- |
| `build`, `tests` | none, which fails | Commands, run without a shell |
| `lint`, `types`, `security` | none | Commands for another language. Each needs these or a `[[python]]` |
| `install` | none | What the commands and mypy need, as pip takes it. It goes into a new folder for each run. pytest is there already |
| `skips` | `0` | How many tests pytest may skip or expect to fail |
| `skipped_files` | none | Test files that may be skipped as a whole |
| `[[python]]` | none | A `folder` (the top one), its `paths` (all), the `rules` for ruff (`E4`, `E7`, `E9` and `F`; `[]` for those of ruff's own settings), and `apart = true` for scripts that stand alone |
| `vouched` | none | Patterns of files that no check here reads, and that you vouch for |
| `not_passwords` | none | Words that bandit takes for a password |
| `not_secrets` | none | `FILE:RULE`, as patterns, for what gitleaks takes for a secret |
| `own` | none | Owners whose actions and workflows may be named by branch |
| `[[beside]]` | none | A `repository` that the tests need, where to put it (`at`) and which `ref` of it (`main`) |
| `text` | `false` | The repository holds only texts |

A repository under `[[beside]]` is fetched from the same host as your `origin`, with the rights that your session has. With `--commit` this happens by itself. For a run on the files as they are, fetch it once with `--beside`. It never changes a folder that is there already.

## The result

The report holds what the command prints. Its last line is always the same:

```
session-checks: pass head=<sha> base=<sha>
```

It says `fail` if anything failed or could not be checked. On the files as they are, the first SHA ends in `+files`, because such a result says nothing about the commit. The exit status is 0 for a pass, 1 for a failure and 2 for settings that cannot be used.

Where no workflow runs, a commit status tells [the merge from a session](land.md) about the result. Set it only if the last line says `pass` and names the commit that you merge:

```sh
tail -n 1 /tmp/checks.txt
gh api "repos/{owner}/{repo}/statuses/$(git rev-parse HEAD)" -f state=success -f context=session-checks
```

Then name it in `.github/land.toml` as `checks = ["status:session-checks"]`.

## Good to know

- **The commit has to hold all of the base.** Otherwise it would be checked without what is there by now. Bring the branch up to date first. In a clone with a short history, run `git fetch --unshallow`.
- **The result is as honest as the session that runs it.** Nobody stops an agent from setting the status without a run. Where that matters, use the action.
- **It runs the code of the change on your machine**, for the build and the tests. Variables that look like a password or a token are taken out of its environment, but it can still read your files. So don't use it on a change by somebody whom you don't trust.
- **The tools also read their own settings**, such as `pyproject.toml` or `mypy.ini`, and those come from the change. The report names each such file that changed. Have a person merge it, and a change of `.github/session-checks.toml` too: add them under `person` in [`land.toml`](land.md#settings), below `default`.
- **What `install` leaves behind counts.** `.[test]` can make a `build` folder and `*.egg-info` beside your code, so have `.gitignore` name them. mypy's plugins are not installed for it, so leave them out of its settings here, and where a `.pyi` file stands beside a `.py` of the same name, name only one of them under `paths`.
- **Only pytest's skips are counted.** Another test program, or pytest started by `make`, passes with any number of them.
- **Read the report before you post it.** It holds the last lines of your commands. Passwords and secrets that the tools find are left out of it.
