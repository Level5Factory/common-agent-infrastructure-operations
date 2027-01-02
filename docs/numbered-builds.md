# Numbered builds

`actions/release/builds.py` adds builds to the [release](release.md) action, for projects whose full build or test run takes too long for each pull request. It does two things:

- **Numbered builds.** A line has builds beside its versions, written `1.4.0+0123`. No two builds share a number, and the numbers only go up. Each build gets a tag.
- **Verification builds.** A folder in the repository holds the record of a full build: its logs, its results and the code that it ran on. A pull request passes only while that is the code which stands there, so a version can't be released on the strength of a build of other code.

If your full run fits under the time limit of your runner, run it on each pull request instead. A run of several hours may fit too, see [A long run that can be resumed](long-run.md).

## Set it up

1. Set up the [release](release.md) action.
2. Add the hooks and the table `[line.extra.builds]` from [`examples/numbered-builds.toml`](../examples/numbered-builds.toml) to your `.github/release-lines.toml`.
3. In the job `publish` of your workflow, take out `persist-credentials: false`, because the hook pushes tags and deletes branches with git.
4. If something deletes old branches for you, such as [Branch clean-up](branch-cleanup.md) or GitHub's setting to delete a branch when it merges, have it keep `build/*`, or switch it off. Such a branch holds its number until the build has its tag.

The release action tells each command in your settings where it stands, in `RELEASE_ACTION`. To use the commands below by hand, clone this repository beside your own and call `python3 ../agent-tools/actions/release/builds.py`.

## Make a build

1. **Take a number** with `builds.py take app`. It pushes a branch such as `build/app/0124`, which starts at the commit that you stand on. Only one can push it, so nobody else gets this number.
2. **Work on that branch** (`git fetch`, then `git switch build/app/0124`), commit the code, and run the full build on exactly that commit.
3. **Commit the record** in a commit of its own that changes only the folder: the logs, the file with the build, such as `1.4.0+0124`, and a `README.md` that names the code:

   ```markdown
   Verified commit `1f2e3d4c5b` (tree `9a8b7c6d5e` of `app`).
   ```

   `git rev-parse HEAD HEAD:app` prints both names, before you commit the record. Write *commit* and *tree* as above, with the brackets. The first place of this form counts.
4. **Open the pull request.** The hook `check` holds the record against the code.
5. **Merge it.** The hook `publish` tags the build `app/build-0124` and deletes the branch, because the tag holds the number now. If two builds of a line merge at nearly the same time, GitHub may run the hook for the later one only. Then say `end` for the earlier one.

If you stop a build, or its result is of no use, say so with `builds.py end app 124`. Its number is not used again.

The name of a tree stays the same when a rebase gives the commit a new name. Name the tree of the line's folder, as above, and the record also stays true when something else in the repository changed in between. Where a line has files in several places, name the tree of the whole commit: ``(tree `9a8b7c6d5e`)``. After a merge as one commit (*squash*), the tree is in no commit of the main branch. Then later checks compare with the commit that brought the build, whose own check saw the tree.

## Don't merge while a build runs

A merge that changes the line makes the running build worthless: it verifies code that is not what you would release. So ask first:

```sh
python3 builds.py open                           # names each verification build that has not ended; exit 1 if there is one
python3 builds.py open --but build/app/0124    # the same, without the build that you want to merge
```

Use it as a step before a merge. A build is over when it is tagged, or when `end` said so. If the question can't be answered, the exit code is not 0 either.

## Settings

In the table `extra.builds` of a line:

| Key | Unless set | Meaning |
| --- | --- | --- |
| `file` | needed | The file with the current build, `x.y.z+number`: a file with nothing else in it, or a `pyproject.toml`. Builds that verify nothing can use the line's own `version` file, because the release action ignores the number. Name it under `unversioned` too, or a second build of a version is refused |
| `folder` | none | The folder of the verification build. It must hold `file`, and none of the line's code. Without it, builds are numbered and nothing else |
| `record` | `README.md` | The file in the folder that names the code. `""` leaves out the comparison, and the check says so each time |
| `archive` | none | A folder in the folder with the records of earlier builds, which `pack` leaves out. You can do without: each record is under the tag of its build |
| `requires_file` | none | A file that has to be there from the start and says what the build was made with, as lines `<line> <x.y.z>`. It must say the same as the line's `requires` |
| `digits` | `4` | How many digits a number has |
| `branch` | `build/{line}/{number}` | The branch that takes a number. Don't change it while a build is open |
| `tag` | `{line}/build-{number}` | The tag of a build. Don't change it later, because it shows which numbers are used |

## What a pull request is refused for

- The build goes down, or a new one has no higher number than the last. A lower number may have been given out before, and its branch deleted since.
- Nobody took the number.
- The record changed, and the build is the same.
- The record doesn't name the code, or names code that is not in this history.
- A file of the line changed since the build. Files in `unversioned` count too, apart from the folder. Keep what the build doesn't cover outside the line's `paths`.
- The version goes up, and the build is of another version. This comes from `builds.py line app` in the line's `check`.

It compares the files of the line, and no others. If a build depends on another line, raise `requires` and use `requires_file`, or build again yourself. And it can't know whether the build really ran: it believes the record, so look at the logs when you review one.

## What is deleted

Only branches of builds, after a push to the default branch, and only if no build can take their number again: the build has a tag, or it has ended and its number is lower than the current one. A branch with work that the default branch lacks stays, and the log names it. Such a branch may also stay when its pull request was merged as one commit while the main branch had moved on. Then delete it yourself.
