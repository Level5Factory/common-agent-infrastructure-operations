# Leak guard

Stops private terms and keys before they reach a repository or a page that others can read. It looks at what a push would add: lines, names of files, branches and tags, commit messages, notes, authors, time zones and the options of the push. What one commit adds and a later one removes counts too, because git keeps it. It can also check any text, such as the description of a pull request. It says where a term stands and never prints the term.

**It also finds what nobody would see.** A term in other letters, with invisible signs in it, over two lines, in base64, hex or an address, in an archive, a document or the title of a photo is still a term. [`leaks_try.py`](#try-to-get-past-it) tries over 500 such ways.

**What it can't read doesn't pass silently.** A picture, a program or a locked archive, also one within a text or a commit message, [holds the push](#what-it-cannot-read) until somebody has looked. If the list is missing or wrong, if the guard itself fails, or if a text takes far too long, nothing passes either.

## Set it up

It is three files: `leaks.py`, `leaks_forms.py` and `leaks_keys.py`. If you copy them, keep them together.

1. Write the list, and keep it in a private repository or outside of any:

   ```text
   # one term on each line; capitals don't matter
   Blue Heron
   acme/shared-internal
   re:\bhx-\d+
   zone:+0000
   author:.* <.*@(acme\.example|users\.noreply\.github\.com)>
   private:acme/shared-internal
   owner:acme
   public:acme/tools
   ```

   `Blue Heron` is also found as `blue-heron`, `BlueHeron` and `myBlueHeronTool`, but not inside a longer word, such as `blue herons`. Terms with fewer than four letters count only as a word of their own. If a line looks like more than one term, for example because it has quotes, a comma or a remark, the guard refuses the whole list: such a term would never be found, and nobody would know. The same holds for a term that it does not find in the list itself, and for a list with zero bytes in it. A line that starts with `#` is a comment, so write `term:#heron-ops` for the name of a channel. A line can also start with one of these:

   | Line starts with | What it means |
   | --- | --- |
   | `re:` | A regular expression, found anywhere |
   | `term:` | A term exactly as it stands, also with brackets, quotes or a colon in it |
   | `zone:` | Commits may carry only the time zones named this way |
   | `author:` | Only such authors and committers, as `name <address>`: a regular expression for all of it, or the very words |
   | `owner:` | Every repository of this owner is private, also one that is newer than the list, unless a `public:` line names it. It counts as `acme/tools` or `@acme/tools`, as an owner and a name next to each other in settings or code, whichever comes first, and as a page such as `acme.github.io/tools`. A term such as `acme/tools` is found in more forms, for example `acme-tools`, so name those that you know too. The name of the owner alone passes. So does a folder or a branch named like it, also where a diff or the message of a merge names that, but not within an archive |
   | `public:` | Such a repository, as `owner/name`, and all that a link names within it. One named `.github` needs a line too, and so does a team or a package, as in `@acme/name` |
   | `private:` | A repository that this list doesn't guard, because its terms belong there. With the host in front, such as `git.example/acme/tools`, only there; without it, on every host. A port doesn't matter. If every list has such a line for it, nothing looks at a push to it, also not for keys |

   A comment needs a line of its own. If links to chats or sessions with your agents are private, a `re:` line with the start of such an address finds them all.

2. Say where it is: `git config --global leaks.list ~/lists/private-terms.txt`. `LEAKS_LISTS` in the environment comes before that, and `--list` before both. Several lists can hold at once, such as one for each organization.
3. Have git ask it before each push. Put this into `.git/hooks/pre-push`, and make the file executable:

   ```sh
   #!/bin/sh
   check=$(git config leaks.check) && exec $check --push "$@"
   exec python3 "/path/to/leaks.py" --push "$@"
   ```

   With `git config leaks.check` a repository can name [another command](going-public.md#leave-it-to-a-verifier) for this.

   For every repository on the computer, put the file into a folder of its own and run `git config --global core.hooksPath <folder>`. Git then no longer runs the hooks in the repositories themselves.
4. [See that git really asks it](#does-git-ask-it), once in each clone.

### Together with another hook

Git tells its hook on the input what it sends, and only one program can read that. So keep the lines, and give them to each program, here to Git LFS too:

```sh
#!/bin/sh
lines=$(cat)
printf '%s\n' "$lines" | python3 "/path/to/leaks.py" --push "$@" || exit
printf '%s\n' "$lines" | git lfs pre-push "$@"
```

If the guard gets no lines, it can't tell whether nothing is new or another program has read them. It then looks at every branch and tag that isn't at the destination.

### Does git ask it?

A tool for hooks can set `core.hooksPath` for one repository, which comes before your own setting, and git skips a hook that isn't executable. This gives the hook a list that doesn't exist, and looks for the words with which the guard then refuses. Nothing is pushed:

```sh
LEAKS_LISTS=/nowhere git hook run --ignore-missing pre-push -- origin "$(git remote get-url origin)" </dev/null 2>&1 |
  grep -q -e "^leaks: not checked" -e "private terms is missing" && echo "Git asks the guard." || echo "No guard here."
```

The second words are those of the [script for a verifier](going-public.md#leave-it-to-a-verifier). It needs git 2.36 or newer. For agents, set the folder in the environment in which they start. That comes before the settings of every repository:

```sh
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/path/to/folder
```

## Use it by hand

```sh
python3 leaks.py .                    # the files as they are now
python3 leaks.py --history            # all branches, tags and commits here, before you make a repository public
python3 leaks.py - < description.md   # any text
```

In a folder it looks at the files that git keeps or would add. It leaves out what git ignores, and says so if that is all there is, or if a sparse checkout left files out.

One megabyte takes one to three seconds, and a packed file as long as what is in it. A text in an older code takes up to twenty if the list has terms with letters beyond a to z, and a Chinese, Japanese or Korean one up to fifty. If a file with all that is packed in it takes longer than a minute and another ten seconds for each megabyte, it counts as one that [the guard cannot read](#what-it-cannot-read), and what was found until then still counts. Windows has no clock for this, so there it goes on.

It ends with 0 if nothing was found, with 1 if something was, and with 2 if it could not check. Git pushes only after a 0. `list 1, line 6` means line 6 of the first list. Where a name of a file holds a term, `***` stands in its place.

Before a push it asks the destination what it has already, and looks at the rest. A file that is there passes in another place too, and so does the name of a branch that is there. Two things can make it name more than you expect, and it says so:

- Others have pushed there since your last `git fetch`. It can then name their commits too, and a `git fetch` helps.
- You asked for a branch that git then refuses, for example after a rebase. Git may send its commits even so.

`--history` says if the destination has branches that this clone lacks, because nothing looked at them.

## Keys and passwords

It knows private keys, signed tokens, addresses with a password in them, and how the keys of about 50 services look, among them GitHub, GitLab, Bitbucket, AWS, Azure, Google, Anthropic, OpenAI, Hugging Face, Slack, Discord, Telegram, npm, PyPI, Docker, Stripe, Twilio and SendGrid. `LOOKS` in `leaks_keys.py` names them all. It finds them without a list line, and the line says whose key it looks like. If a test needs a real one, somebody looks at the file or the commit message, and lets it pass by the name in brackets, as in the next part.

These pass, because guides and tests are full of them:

- a key that holds a word such as `example`, or `fake` at its start or as a word of its own, or the same few letters again and again
- a variable in the place of a password, but not a password that stands behind it for where nobody sets it, as in `${NAME:-...}`
- a password that only says what stands there, such as `password`, `my-secret` or `some-token`
- the usual ones, such as `postgres` or `admin123`, on this computer or at a host without a dot in its name; at any other host they are found
- any password at a host that nobody can have, such as `git.example`
- a password in an address that has fewer than six signs, starts like a port, as in `8080:`, or holds a plain `/`, or a quote, `<` or `>` that isn't between two letters or digits. An address writes these in another way, such as `%2F`
- a key that stands right behind another letter or digit, unless that belongs to its usual place, as in `storageAccountKey=` or the address of a bot

For keys that have no form of their own, use the `secrets` kind of the [checks](checks.md) too.

## What it cannot read

The words in a picture, a program, a file that Git LFS keeps elsewhere, a locked or broken archive, or packed bytes behind a script: it reads what it can there, such as the title of a photo or the names in an archive, and names the file. It then ends with 2, so git doesn't push:

```text
logo.png in commit 1f2e3d4c5b6a: cannot be read, a picture (8f94139338f9404f26296befa88755fc2598c289)
```

If the guard itself fails on a file, it names the file and the line of its own code. That holds the push too, until somebody has looked at the file, and `leaks.unread` doesn't change it.

A picture that stands inside a text, as in a notebook, a web page or a commit message, has a name of its own, so it counts as seen in the next version of the text too. One that was in the version before doesn't count again.

Look at the file, or have an agent look at it. If it holds nothing private, say so for exactly this content, once in this clone:

```sh
git config --add leaks.seen 8f94139338f9404f26296befa88755fc2598c289
```

`git config leaks.unread name` makes it only name such files, and not hold the push. Take that only where somebody reads what a push says.

## Where else it looks

The [reviews](review-and-merge.md#what-a-review-may-say-in-public) and the [readings](reading.md) that a workflow writes in a public repository, and the reviews that [an agent's session](land.md) posts there, pass this guard first. A workflow gets the list from a secret, and never prints it.

## Try to get past it

```sh
python3 leaks_try.py                               # this guard
python3 leaks_try.py --variable MY_LIST -- my-verifier before-push   # another one
```

It makes a repository for each attempt, hides an invented term or key in it, and really pushes, to a folder on your computer. It names each attempt that gets through, and each harmless text that is stopped. Try any command that you name in `leaks.check` with it. `--variable` names the variable in which your guard expects the file with the terms, and `--terms FILE` gives it the same terms in a form of its own; the usual ones stand in `TERMS` at the start of the program. If you find a new way past the guard, add it there first.

## What it cannot do

- **It knows only the terms in the list**, not a private fact in other words. So it is the first of [three checks before anything becomes public](going-public.md).
- **It undoes what tools do to a text by themselves, and no secret writing.** Who wants to hide a term can do so. Two words with other words or an empty line between them are no term, and what only a picture shows is for the person who looks at it.
- **It sees the options of a push (`-o`) and the branches that git refuses only in the command that runs above it.** If the computer doesn't show that command, it says so.
- **It looks at a submodule's address**, and not at what is in the submodule.
- **`git push --no-verify` goes around it**, and so does everything that isn't a push, such as a comment written on GitHub. Check that text with `leaks.py -` first.
- **A short term can come up by chance.** With four or five letters it doesn't count within a word of more than 20 letters and digits that looks like a hash. Choose `re:` if it stops you for nothing. In a file that is no text, a term with fewer than four letters doesn't count.
