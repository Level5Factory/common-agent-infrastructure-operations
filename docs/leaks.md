# Leak guard

Stops private terms before they reach a repository or a page that others can read. It looks at what a push would add: lines, names of files, branches and tags, commit messages, authors and time zones. What one commit adds and a later one removes counts too, because git keeps it. It can also check any text, such as the description of a pull request. It says where a term stands and never prints the term.

## Set it up

1. Write the list, and keep it in a private repository or outside of any:

   ```text
   # one term on each line; capitals don't matter
   Blue Heron
   acme/shared-internal
   re:\bhx-\d+
   zone:+0000
   author:.* <.*@(acme\.example|users\.noreply\.github\.com)>
   private:acme/shared-internal
   ```

   `Blue Heron` is also found as `blue-heron` and `BlueHeron`, but not inside a longer word, such as `blue herons`. A line can also start with one of these:

   | Line starts with | What it means |
   | --- | --- |
   | `re:` | A regular expression, found anywhere |
   | `zone:` | Commits may carry only the time zones named this way |
   | `author:` | Only such authors and committers, as `name <address>` |
   | `private:` | A repository that this list doesn't guard, because its terms belong there. With the host in front, such as `git.example/acme/tools`, only there; without it, on every host |

   A comment needs a line of its own.

2. Say where it is: `git config --global leaks.list ~/lists/private-terms.txt`. `LEAKS_LISTS` in the environment comes before that, and `--list` before both. Several lists can hold at once, such as one for each organization. If you have no such terms, write `none` in place of the file. Without any of these, it counts as not checked.
3. Have git ask it before each push. Put this into `.git/hooks/pre-push`, and make the file executable:

   ```sh
   #!/bin/sh
   check=$(git config leaks.check) && exec $check --push "$@"
   exec python3 "/path/to/leaks.py" --push "$@"
   ```

   With `git config leaks.check` a repository can name [another command](going-public.md#leave-it-to-a-verifier) for this.

   For every repository on the computer, put the file into a folder of its own and run `git config --global core.hooksPath <folder>`. Git then no longer runs the hooks in the repositories themselves.

## Use it by hand

```sh
python3 leaks.py .                    # the files as they are now
python3 leaks.py --history            # all branches, tags and commits here, before you make a repository public
python3 leaks.py - < description.md   # any text
```

Before a push it asks the destination what it has already, and looks at the rest. If others have pushed there since your last `git fetch`, it can name their commits too; it then says so, and a `git fetch` helps. It ends with 0 if nothing was found, with 1 if something was, and with 2 if it could not check. Git pushes only after a 0. `list 1, line 6` means line 6 of the first list.

## Where else it looks

The [reviews](review-and-merge.md#what-a-review-may-say-in-public) and the [readings](reading.md) that a workflow writes in a public repository, and the reviews that [an agent's session](land.md) posts there, pass this guard first. In them it also looks for the usual forms of keys and tokens. A workflow gets the list from a secret, and never prints it. Without a list, they only say what the result was.

## What it cannot do

It knows only the terms in the list, not a private fact in other words. So it is the first of [three checks before anything becomes public](going-public.md). It doesn't look into archives, pictures, submodules or files that Git LFS keeps elsewhere, and it reads text as UTF-8, UTF-16 with its mark, or Latin-1. `git push --no-verify` goes around it, and so does everything that isn't a push, such as a comment written on GitHub. For passwords and keys, use the `secrets` kind of the [checks](checks.md).
