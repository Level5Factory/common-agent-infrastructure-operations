# Going out

Lets nothing become public that was not read for leaks. The [leak guard](leaks.md) knows only the words on your lists. This tool runs it first, then collects everything that a push or a post would make public, so that you and a second reader can read it, and stops a push of what nobody has read. [Before anything becomes public](going-public.md) says why there are three checks, and what a reader looks for.

## Use it

Run it in the clone, before the push:

```sh
python3 going_out.py packet ../packet HEAD --text description.md   # what would go to `origin`
python3 going_out.py passed ../packet                              # once both answers are there
```

1. `packet` asks the guard and stops if that finds something. Then it makes the new folder. `HEAD` stands for your branch. Write `v1.2` for a tag, or `HEAD:topic` if the branch gets another name there. `--text` names a text that you are going to post, or a file to attach, and can be given several times. With a text alone, no commit is in the packet. `--to` names another remote or an address.
2. Read `out/` yourself, and write `author.md` in the folder. Its first line is `clean` and the name of the packet, if nothing in it is private.
3. Give the path of `BRIEF.md` to somebody who wrote none of it and knows nothing of the work, such as a new agent. Their answer goes into `reader.md`.
4. `passed` refuses unless both answers are clean for exactly this packet. If a file in it changed since, they no longer count. If the second reader only has a doubt that you can settle, tell them what you know, and let them answer again. If something has to change, make a new packet after it.

Nothing is left to read if all of it is there already or was read before. `packet` then says so, makes no folder and ends with 0.

For git to refuse what nobody has read, [set up the hook](leaks.md#set-it-up) and name this tool in it:

```sh
git config leaks.check "python3 /path/to/going_out.py"
```

Each command ends with 0 if it passed, with 1 if something may not go out, and with 2 if it could not check.

## What is in a packet

| File | What it holds |
| --- | --- |
| `BRIEF.md` | What a reader looks for and how to answer, and your own list of what is private |
| `out/commits.txt` | The names of new branches and tags, and each new commit: its message, who made it, the names of its files and its changes |
| `out/texts/` | Each text as it will be posted |
| `out/files/` | What shows no lines in a change, such as pictures, also if Git LFS keeps it |

Of a merge, only what it adds itself is shown. Of a signature, you see the words in it and not its letters, so remember that the key that signs becomes public too.

## Your settings

| Setting | What it says |
| --- | --- |
| `git config leaks.list <file>` | The [private lists](leaks.md#set-it-up). Without one, nothing passes. A repository that one of them names with `private:` needs the guard, and no reader |
| `git config leaks.brief <file>` | A text of your own for the readers: what is private here that no list of words can say. It is private itself, so keep it where the lists are |

## When something has to be read again

A note holds for one destination and for exactly what a thing makes public. A commit keeps it after a rebase or with a new date, because only its people, its words and its files count. It needs a new reading if one of its files is another one now, also through somebody else's change, because the same line can say something else there. A commit that another branch there has already needs none.

The notes are in `going-out/read.txt` in the folder `.git`, for all worktrees of the clone. In a new clone there are none.

## What it cannot do

A command that makes a new commit or branch and pushes it at once, such as one that hands out numbers, is refused by the hook, because nobody has read what it makes. Point such a command at a private repository. And the guard looks for keys and tokens only in the texts that you post, so use a search for secrets beside it.

The notes don't prove that anybody has read anything: whoever can write the answers can write them without reading. What a [hook can't see](leaks.md#what-it-cannot-do) goes past it too, such as `git push --no-verify` or a comment written on a website. A submodule is a repository of its own, so its commits are not in the packet: run this there as well, and give it the hook.
