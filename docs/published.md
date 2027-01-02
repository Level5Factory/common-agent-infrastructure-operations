# What is published already

Looks for private terms in what already stands in a repository on GitHub, beside its files. The [leak guard](leaks.md) stops a push, but a comment typed on the website, the log of a workflow or a commit that was pushed away long ago never passes it. This command reads those and says where a term stands. It never prints the term, and it changes nothing.

Use it before you make a private repository public, and from time to time on a public one, above all after you added a term to your list.

```sh
python3 published.py acme/shop           # what people see there now
python3 published.py acme/shop --past    # what was replaced or deleted and can still be read
```

Each call reads only its own part, so run both. `leaks.py --history` in a clone reads the files, commits and tags.

It takes the same lists as the leak guard, from the same places: `--list FILE`, `LEAKS_LISTS` or `git config leaks.list`. A list that names the repository as `private:` doesn't count there. You need `gh`, signed in to an account that may read the repository. Git uses that too where it knows no password of its own.

## What it reads

| | |
| --- | --- |
| Now | Issues and pull requests with their titles, descriptions, labels and the names of their branches. Reviews, and comments on issues, pull requests, lines and commits. Releases and the names of their files. Milestones, and the repository's labels, description, topics and homepage. The wiki with its history |
| `--past` | Every commit of its branches and pull requests, and those where a branch stood before somebody pushed over it or deleted it. Names of deleted branches. Runs of workflows, their jobs and logs |

Old commits count because GitHub keeps them: whoever knows the number of one can open it. It also lists publicly which ones there were.

## What it says

```text
issue #12, description:3: list 1, line 2
comment on a line https://github.com/acme/shop/pull/14#discussion_r1:1: list 1, line 6
commit 1f0c2d3e4f5a, its message or who made it: list 1, line 2
```

The first number after the place is the line there, and `list 1, line 2` is the line in your own list. If the name of a place holds a term itself, its number stands there instead.

It ends with 0 if nothing was found, with 1 if something was, and with 2 if nothing was found but not everything could be read. Each thing that it could not read stands on a line of its own with `not checked`. Two of these come often:

- **An artifact that has not expired.** It is an archive, and this doesn't look inside. Open it yourself, or delete it.
- **A commit that GitHub names and does not hand out.** Perhaps it is gone for good. Open its address to see.

A log that GitHub deleted after its time, 90 days if you set nothing else, is fine.

It needs at least one request for each pull request, run and job. In a repository with many runs, `--past` takes minutes and can use up the 5,000 requests that GitHub answers in an hour. If GitHub refuses more, it stops, says so, prints what it found until then, and doesn't end with 0.

## What it cannot do

- It doesn't read earlier versions of an edited description or comment, or earlier titles. People can still open these on the website: to remove one, open the list of edits there and delete that version.
- It doesn't read discussions, projects, pictures, attached files, what is inside the files of a release, the summaries and annotations of workflow runs, tags that were deleted or moved, or a commit that was pushed away in somebody's fork.
- It doesn't know what others copied, or what stands in a fork.

If it finds something in a public repository, [tell the owner in private](going-public.md#if-something-may-be-out-already), and change nothing in public first. To remove a commit that no branch holds any more, [ask GitHub's support](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).
