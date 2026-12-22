# Git mend

`tools/git_mend.py` answers in one call what otherwise takes many, or a script written for the occasion. It prints a line or two, so an agent spends little on reading it.

```sh
python3 tools/git_mend.py trace         # who else changes the same files
```

To call it as `git mend` from anywhere, make a link to the file under the name `git-mend` in a folder of your `PATH`, and make the file executable. It needs git 2.40 or later. `-C FOLDER` works in another folder, `--onto BRANCH` compares with another branch than the remote's main one, and `--remote NAME` uses another remote than `origin`.

## trace

Give it commits, branches, patterns such as `'fix/*'`, or names that only the remote has, such as GitHub's `'pull/*/head'`. For each it says whether the work is in main and which commit brought it, or how many commits are not and where they conflict with yours. So a commit that a record names can be found after a squash, and so can branches with nothing left in them.

Without a name it lists the branches that change the same files as you, committed or not.

It exits with 0 when all the work is in, or when nobody changes the same files.

## In your instructions for agents

```text
Before you change a shared file, run `git mend trace`.
```

## What it does not do

It opens and merges no pull request, resolves no conflict and deletes no branch: see [Review and merge](review-and-merge.md) and [Branch clean-up](branch-cleanup.md). A commit counts as merged if merging it into main would change nothing at some point of main's history. Work that was changed by hand while it was merged is therefore reported as not merged.
