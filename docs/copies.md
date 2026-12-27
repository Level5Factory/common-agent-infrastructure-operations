# Shared files

Some files must be the same in every repository of an organization, and each repository needs its own copy: workflows that GitHub reads only there, a security policy, a part of the instructions for agents. This tool brings such copies from their source and says when one is not as in its source any more.

Where a call or a link does the job, use that instead. A workflow can [call a shared one](organization-layer.md), and a copy still has to be updated in each repository.

## Set it up

1. In the repository with the copies, write `copies.toml` at the top:

   ```toml
   [shared]                                       # a name of your choice
   from = "https://github.com/your-org/shared"    # or a folder here, such as a submodule
   commit = ""                                    # the update fills it in
   files = ["SECURITY.md", "workflows/checks.yml -> .github/workflows/checks.yml"]
   blocks = ["rules/agents.md -> AGENTS.md"]
   ```

   | Setting | What it names |
   | --- | --- |
   | `files` | Whole files, as `path there -> path here`, or one path if both are the same. Name each file, not a folder |
   | `blocks` | Files of the source that are only a part of a file here |

   Each source has a table of its own.

2. Put two marks where a block belongs, each on a line of its own and in the comments of that file:

   ```markdown
   <!-- copied from shared: rules/agents.md -->
   <!-- end of shared: rules/agents.md -->
   ```

3. Run `python3 copies.py update`, look at `git diff`, and commit it. If a file was there already and is not the same, the update stops and names it. Move what is worth keeping to the source, then add `--overwrite`.

## Use it

```sh
python3 copies.py check             # is each copy as in its source, at the commit in the settings?
python3 copies.py check --latest    # does the source have a newer version of one?
python3 copies.py update            # bring the copies to the newest version
```

The [check action](checks.md) runs `check` as its kind `copies`: add that to the kinds in your workflow, or use `kind: all`. It ends with 0 if every copy is right, with 1 if one is not, and with 2 if it could not check. A change in the source never makes it fail, because it compares with the commit in the settings. `check --latest` does fail then, so run that one on a schedule, or before you start work.

To change a shared file, change it in the source, merge that, and run `update` in each repository. `update` stops before it touches anything if a copy was edited here. `update shared` takes one source only, and `--to` a branch, a tag or an older commit.

## Good to know

- It reads the source with git, as you. For a private source, a workflow needs access to it. The easiest way is a submodule that the checkout brings along; then name its folder in `from`.
- What a copy may do is compared too: a script that is executable in the source must be so here.
- Line ends that git itself converts in your copy make no difference.
- Both repositories keep their objects by SHA-1, as every repository on GitHub does.
- A file that the source no longer has stops the check and the update. Take it out of the settings, and decide yourself whether to delete the copy.
