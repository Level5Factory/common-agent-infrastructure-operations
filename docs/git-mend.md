# Git mend

`tools/git_mend.py` answers in one call what otherwise takes many, or a script written for the occasion. It has three commands, and each covers several cases. Each prints a line or two, so an agent spends little on reading it.

```sh
python3 tools/git_mend.py look          # what is wrong here, and the command that mends it
python3 tools/git_mend.py sync -m "Say what changed"   # commit, bring up to date, push
python3 tools/git_mend.py trace         # who else changes the same files
python3 tools/git_mend.py trace fix-3   # is its work in main, and which commit brought it?
```

To call it as `git mend` from anywhere, make a link to the file under the name `git-mend` in a folder of your `PATH`, and make the file executable. It needs git 2.40 or later. `-C FOLDER` works in another folder, and `--remote NAME` uses another remote than `origin`. With `sync` and `trace`, `--onto BRANCH` compares with another branch than the remote's main one. The folder alone says which clone is meant: `GIT_DIR` and `GIT_WORK_TREE` are not used.

## look

Give it folders or nothing. In a folder it looks at every clone and submodule at once. It changes no branch and no file.

| It says | Because |
| --- | --- |
| Files not committed, commits only here, changes in the stash, commits on no branch, a merge half done | They are lost if this computer or container goes. A branch whose work is in main is left out. |
| A submodule is not downloaded, not at the recorded commit, or holds commits that its remote lacks | Others then get an empty folder, another version or an error |
| The disk has errors (Linux with ext4) | It can read files back as zeros, and git then says that nothing has changed |
| The branch lacks commits of main, or main has all of its work already | Checks and reviews then run on something else than what would be merged |

`--offline` asks no server.

## sync

It brings the current branch up to date and pushes it. `-m TEXT` first commits every change, and `--branch NAME` first starts a branch. It takes several folders at once.

- **After a squash or a rebase** main holds the work as new commits, and git no longer sees that it is the same. A plain merge then finds conflicts in work that is already in. `sync` finds the last commit whose work main has, and takes only what came after it for new. That also helps a branch that was built on another one. If the branch is not on the remote any more, as many code hosts delete it after the merge, or has nothing there that is not in main's history, the new commits move on top of main. Otherwise a merge joins the two, and the older commits stay in the list.
- **If main took back a part of that work since**, `sync` leaves the part out too, as git does after a merge. But it keeps your commits, names the files and says how to bring the part again. It can't tell this where git knew of the merge already, because main got the work with a true merge or the branch took main in before. Then main's side counts without a word, as in every merge.
- **It tries before it acts.** If files conflict with main, it names them and doesn't touch them. What you committed is still pushed, so it is safe. If they conflict with what somebody else pushed to the same branch, nothing is pushed, and your commit is only here. In both cases a `git merge` by hand then shows the real conflicts only, because `sync` first takes in as much of the other side as already has work of yours.
- **It never replaces a commit on the remote.** Commits that somebody else pushed to the branch are taken in. If somebody replaced commits there, for example to remove something from the history, it stops, so that it doesn't bring them back. After you changed commits yourself, with an amend or a rebase, push by hand with `--force-with-lease`.
- **New files that look like secrets**, such as `.env`, `.npmrc` or `*.pem`, stop it before the commit. So do conflicts that are not resolved yet, and a clone inside the clone.
- **Submodules go along** to the commits that main records. Git alone leaves them behind, and the next commit then takes back what somebody else recorded. So one that lacks the recorded commit, or is at one that was recorded earlier, is not committed for you.
- On the main branch it only moves forward to what the remote has.

It pushes to the branch of the same name on the remote, whatever upstream the branch has, and makes that one its upstream. `--no-push` leaves out the push. To go back, the branch's earlier commit is in `git reflog`.

## trace

It fetches every branch of the remote first, and the whole history if the clone is shallow. It deletes no old branch, unless your git is set to do so with `fetch.prune`. If git says that one is in the way of a new branch, run `git remote prune origin`.

Give it commits, branches, patterns such as `'fix/*'`, or names that only the remote has, such as GitHub's `'pull/*/head'`. For each it says whether the work is in main and which commit brought it, or how many commits are not and where they conflict with yours. So a commit that a record names can be found after a squash, and so can branches with nothing left in them. A commit from the middle of a branch may have been changed again by later ones, so for it the answer is only which commit brought the branch. If main took back a part of the work later, it names the files. A branch that the remote deleted is still answered for if this clone had it, and marked.

Without a name it lists the branches that change the same files as you, committed or not. What you both have, such as a branch that both are built on, does not count, and neither does a branch that the remote deleted. A local branch of your own that was on the remote and is not any more is listed and marked, because it may hold newer work. Only files of the same name count, not a file where the other side has a folder. Conflicts are looked for in what you committed.

It exits with 0 when all the work is in, or when nobody changes the same files.

## In your instructions for agents

```text
Before you start and before you stop, run `git mend look`. To save work, run `git mend sync -m "what changed"`.
Before you change a shared file, run `git mend trace`.
```

## What it does not do

It opens and merges no pull request, resolves no conflict and deletes no branch: see [Review and merge](review-and-merge.md) and [Branch clean-up](branch-cleanup.md). A commit counts as merged if merging it into main would change nothing at some point of main's history. So work that was changed by hand while it was merged, or that went into a file which main had renamed, is reported as not merged. What a branch added and took back again before it was merged leaves nothing in main, so the answer for the branch does not mention it.
