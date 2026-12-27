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

## Keep your lists complete

Lists of repositories have to follow when one is added, renamed or moved: the audit's own, those of other tools, and the terms of the [leak guard](leaks.md). Name the accounts that own them, and the audit compares:

```toml
owners = ["acme"]
leave_out = ["acme/old-*"]          # these need not be in any list, and are only audited if `repositories` names them
named_in = ["budgets.toml"]         # files that must name each repository, whatever their format
guarded_by = ["private-terms.txt"]  # lists of the leak guard that must stop the name of each private one
```

Without `repositories`, the audit takes all that the owners have but those in `leave_out`, and there is one list less to keep. The files are looked for beside the settings. A file names a repository if `acme/widgets` stands in it, even in a comment, in an address or with backslashes, as in a pattern. For the leak guard, too, the name is the full one: a list with the term `acme/vault` is complete here, and still lets a text pass that says only `vault`.

It can only see what your account may see. So it prints a line such as `SEEN acme: 12 repositories, 5 of them private`: compare that with what you expect. An account that may not ask GitHub for the list, as in some agents' sandboxes, gets `NOT READ`. Then hand it in, one repository on each line:

```sh
printf 'acme/widgets public\nacme/vault private\n' | python3 tools/audit.py audit.toml --all -
```

What it prints names private repositories. With `owners`, it refuses to run in a workflow of a public repository, because anybody can read the log there.

## What it reports

| Kind | A line means |
| --- | --- |
| `unlisted` | An owner has it, and `repositories` lacks it |
| `unnamed` | A file in `named_in` does not name it |
| `unguarded` | It is private, and a list in `guarded_by` does not stop its name |
| `moved` | It has another name or owner now. GitHub still forwards the old one. A workflow leaves out the new name of a private repository |
| `description` | The repository has no description |
| `empty` | It has no commits. Nothing else is checked. |
| `default-branch` | Its default branch is not `default_branch` |
| `file` | A file in `public_files` or `private_files` is not at the top of the branch |
| `protection` | The branch can be deleted, or force-pushed. An account that is no administrator also gets this for a branch with classic protection. Not reported where the owner's plan has no rules for private repositories. |
| `security` | A public repository has secret scanning, push protection for secrets or private vulnerability reporting off, or does not show these to your account because it is no administrator |
| `ci` | The latest finished run of a workflow on the branch failed |
| `stale` | An open pull request has not been touched for `stale_days` days |

The branch is `default_branch`, or the repository's own default one where that does not exist. It exits with 0 when there is nothing to report, 1 when there are findings and 2 when a repository or the settings could not be read. Such a repository is listed as `NOT READ`, never as healthy. It looks at the latest 100 runs of the branch, and at the 100 open pull requests that were untouched for longest.
