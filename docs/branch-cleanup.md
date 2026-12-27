# Branch clean-up

Deletes branches that are done with. Every run first lists each branch with its last commit, what will happen to it and why.

## Set it up

1. Copy [`examples/branch-cleanup.yml`](../examples/branch-cleanup.yml) to `.github/workflows/`.
2. If the defaults do not suit you, copy [`examples/branch-cleanup.toml`](../examples/branch-cleanup.toml) to `.github/`.
   An organization can also give the same settings to all its repositories as text, with `settings:` under `with:`. A repository's own file then changes only what it names.
3. To try it first, add `dry-run: "true"` under `with:` in the last step.

## What is deleted

| Branch | What happens |
| --- | --- |
| The default branch, a protected branch, a branch in `keep`, a branch an open pull request uses | Kept |
| Tied to an issue by `issue_branches`, such as `"issue-{number}"` | Deleted when the issue closes |
| Listed in `expire_only` | Deleted after `stale_days` without a commit, unless it holds unmerged work |
| Its pull request merged | Deleted at once, unless the branch was used again afterwards |
| Its pull request closed without merging | Deleted after `stale_days` without a commit. GitHub keeps the commits with the pull request |
| Has later commits than its closed pull request | Kept |
| Never had a pull request | Kept |

`issue_branches` and `expire_only` are empty unless you set them. The example file sets them for [agent claims](coordination.md).

Two settings delete more. Both are off unless you turn them on.

- `delete_empty` deletes a branch without a pull request that changes nothing. A branch somebody has just made looks the same.
- `delete_unmerged` deletes work that never merged, after `stale_days`. **That work may exist nowhere else.**

A branch is deleted only if it still points at the commit that was examined, so a push made at the same moment is not lost.

## Delete only what is surely merged

With `only_merged = true`, the branch of a pull request goes only if all of this holds:

- The pull request was merged when the branch was at its present last commit, and the history of the default branch still has that merge. How it was merged does not matter: merge commit, squash or rebase.
- No tag is on a commit of its pull requests, because a release may be built from such a branch. [Which tags count](#which-tags-count) also says which ones are not seen.
- No open pull request uses it.
- No workflow run, check or status on it is still going. The branch then stays until the next run of the clean-up. A build that does not report to the code host is not seen.

All of this is looked at again before the first branch goes. A dry run also says which branches would stay because something is still going on them. If something cannot be found out, the branch stays and the run says why. Branches of pull requests closed without merging stay too, however old. They are named at the end like other unmerged work.

`issue_branches` and `expire_only` still work as in the table above. `delete_empty` and `delete_unmerged` cannot be combined with `only_merged`.

In a private repository, the workflow needs three more permissions for this: `actions: read`, `checks: read` and `statuses: read`. If it calls a workflow of your organization, the calling one needs them first, or GitHub refuses to start it.

### Which tags count

A tag keeps the branch if it is on a commit that one of its pull requests held when it was merged or closed. This looks at all pull requests from a branch with this name, also if the branch began anew in between.

A tag on the default branch's own line of commits, which `git log --first-parent` shows, does not count. Every branch that starts after it has that commit too. If git cannot tell the commits of a pull request from older ones, for example after a fast-forward, any tag in the history of that pull request keeps the branch.

So a tag may go unseen in these cases:

- Its commit was taken out of the branch before the pull request was merged or closed, for example by a rebase, by `git commit --amend` or by a reset.
- Its commit got into the default branch in another way than through a pull request from this branch, for example because somebody pushed the branch there directly.
- There is no tag yet, because the release comes later.

**If one of these can happen to a branch that you release from, name the branch in `keep`.**

## Keep the list of branches somewhere else

If your project already has a file with its rules, the branches to keep can stand there. `keep_list` names the file and the place in it:

```toml
keep_list = "project.yaml#cleanup.keep_branches"
```

```yaml
cleanup:
  keep_branches:
    - "release/*"
    - demo
```

These names and patterns count together with those in `keep`. The file is read from the default branch, and can be TOML, JSON or YAML. YAML is read without a package, so write the list in the plain form above, or as `["release/*", demo]`. Elsewhere in the file, a text in quotes or a list in brackets must end on the line on which it begins. If not, the run stops and names the line.

**Until the list is filled in, nothing is deleted.** The run still shows what would go. Write `[]` if there is no branch to keep. A list that cannot be read stops the run.

## Unmerged work

The end of the list names the branches that stay because they hold work the default branch lacks. The tool never decides about those: merge them, or delete them yourself. Commits that change no file do not count, nor do changes that the default branch already has as a commit of its own. If you merge by squash, a branch without a pull request may be named although its work is in.

## Bring a branch back

Take its last commit from the list and make the branch again. This works as long as GitHub still has the commit:

```sh
gh api 'repos/{owner}/{repo}/git/refs' -f ref=refs/heads/NAME -f sha=COMMIT
```
