# Audit

`tools/audit.py` compares the repositories of an organization with a short baseline and prints one line for each difference, such as `acme/widgets file: has no README.md on main`. It only reads.

Copy [`examples/audit.toml`](../examples/audit.toml), name your repositories in it, sign in to `gh` with an account that can read them, and run:

```sh
python3 tools/audit.py audit.toml
```

## The files to expect

By default every repository needs a `README.md`, and a public one also needs a licence file of any kind. If your organization has a rule of its own, name the files in `public_files` and `private_files`. This one also asks for a security policy in public, and for owners of the code in private:

```toml
public_files = ["README.md", "LICENSE*", "SECURITY.md"]
private_files = ["README.md", "CODEOWNERS"]
```

A `*` stands for any text, and ` or ` separates names of which one is enough, as in `"LICENSE* or COPYING*"`. Capital and small letters count as the same. `?` and `[...]` are special too, as in a shell, so write `[[]` for a bracket in a name. Only names are compared: the audit does not open a file, and `LICENSE*` also accepts `license_check.py`.

## What it reports

| Kind | A line means |
| --- | --- |
| `description` | The repository has no description |
| `empty` | It has no commits. Nothing else is checked. |
| `default-branch` | Its default branch is not `default_branch` |
| `file` | A file in `public_files` or `private_files` is not at the top of the branch |
| `protection` | The branch can be deleted, or force-pushed. An account that is no administrator also gets this for a branch with classic protection. Not reported where the owner's plan has no rules for private repositories. |
| `security` | A public repository has secret scanning, push protection for secrets or private vulnerability reporting off, or does not show these to your account because it is no administrator |
| `ci` | The latest finished run of a workflow on the branch failed |
| `stale` | An open pull request has not been touched for `stale_days` days |

The branch is `default_branch`, or the repository's own default one where that does not exist. It exits with 0 when there is nothing to report, 1 when there are findings and 2 when a repository or the settings could not be read. Such a repository is listed as `NOT READ`, never as healthy. It looks at the latest 100 runs of the branch, and at the 100 open pull requests that were untouched for longest.
