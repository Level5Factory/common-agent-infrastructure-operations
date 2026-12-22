# Git mend

`tools/git_mend.py` answers in one call what otherwise takes many, or a script written for the occasion. It prints a line or two, so an agent spends little on reading it.

```sh
python3 tools/git_mend.py trace fix-3   # is its work in main, and which commit brought it?
```

To call it as `git mend` from anywhere, make a link to the file under the name `git-mend` in a folder of your `PATH`, and make the file executable. It needs git 2.40 or later. `-C FOLDER` works in another folder, `--onto BRANCH` compares with another branch than the remote's main one, and `--remote NAME` uses another remote than `origin`.

## trace

It fetches every branch of the remote first, and the whole history if the clone is shallow. It deletes nothing, so if git says that an old branch is in the way of a new one, run `git remote prune origin`.

Give it commits, branches, or patterns such as `'fix/*'`. For each it says whether the work is in main and which commit brought it, or how many commits are not. So a commit that a record names can be found after a squash, and so can branches with nothing left in them. A branch that the remote deleted is still answered for if this clone had it, and marked. It exits with 0 when all the work is in.

## What it does not do

It opens and merges no pull request, resolves no conflict and deletes no branch: see [Review and merge](review-and-merge.md) and [Branch clean-up](branch-cleanup.md). A commit counts as merged if merging it into main would change nothing at some point of main's history. So work that was changed by hand while it was merged, or that went into a file which main had renamed, is reported as not merged. What a branch added and took back again before it was merged leaves nothing in main, so the answer for the branch does not mention it.
