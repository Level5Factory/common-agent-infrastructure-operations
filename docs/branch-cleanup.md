# Branch clean-up

Deletes branches that are done with. Every run lists each branch with what happened to it and why.

## Set it up

1. Copy [`examples/branch-cleanup.yml`](../examples/branch-cleanup.yml) to `.github/workflows/`.
2. If the defaults do not suit you, copy [`examples/branch-cleanup.toml`](../examples/branch-cleanup.toml) to `.github/`.
   An organization can also give the same settings to all its repositories as text, with `settings:` under `with:`. A repository's own file then changes only what it names.
3. To try it first, add `dry-run: "true"` under `with:` in the last step.

## What is deleted

| Branch | What happens |
| --- | --- |
| The default branch, a branch in `keep`, a branch an open pull request uses | Kept |
| Tied to an issue by `issue_branches`, such as `"issue-{number}"` | Deleted when the issue closes |
| Listed in `expire_only` | Deleted after `stale_days` without a commit |
| Its pull request merged | Deleted at once, unless the branch was used again afterwards |
| Its pull request closed without merging | Deleted after `stale_days` without a commit |
| Never had a pull request | Kept |

`issue_branches` and `expire_only` are empty unless you set them. The example file sets them for [agent claims](coordination.md).

Two settings delete more. Both are off unless you turn them on.

- `delete_empty` deletes a branch without a pull request that changes nothing. A branch somebody has just made looks the same.
- `delete_unmerged` deletes work that never merged, after `stale_days`. **That work may exist nowhere else.**

A branch is deleted only if it still points at the commit that was examined, so a push made at the same moment is not lost.
