# Before anything becomes public

What reaches a public repository can't be taken back: others copy it, and git keeps it. So three checks come first, each by itself. Nothing is pushed or posted unless all three pass. A check that could not run has not passed.

1. **The guard.** [`leaks.py`](leaks.md) compares what goes out with your private lists. It doesn't get tired, but it knows only the terms on the lists.
2. **Your own reading.** Read everything that goes out once more, only for this. Look past the names: a plan, a decision, a number, a customer, a path on a computer, or an example that comes from real work gives something away too. So does how you run things: what you pay and what credit is left, who has access to what, a secret that nobody has set yet, and a gap that isn't closed. A guide may say what a check looks for, but not where you are open today.
3. **A second reader.** Somebody who didn't write it, and who looks only for leaks. For an agent, that is a new agent that knows nothing of the conversation. If the text is about a tool for others, this reader also says [whether it is general](#keep-it-cheap).

A review on GitHub is none of the three, because it comes after the push.

## What counts as going out

- Files and their names, commit messages, authors, and the names of branches and tags.
- Issues, pull requests, reviews, comments, releases and wikis, with their titles.
- What a workflow writes by itself, such as a review by a model or a weekly report. Nobody can read that first, so there [the guard alone decides](#what-a-workflow-writes-by-itself).
- What a workflow prints. In a public repository [everybody can see the logs](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility). So before you push a workflow, or a script that one runs, ask what it could print.

How you guard your private terms is no secret, and neither is the name of a setting or of a secret that holds them, such as `PRIVATE_TERMS`. The list, its terms and what a search with them finds are private.

When in doubt, it is private. What is public already, such as a quote from the same repository, needs no second check.

## Keep it cheap

**The guard comes first.** It costs no tokens, so nobody reads anything before it has passed.

**One read covers a push**: its commits, the name of the branch, and the text of the pull request, here in `description.md`. This puts them into one file, runs the guard on it, and stops at the first step that fails:

```sh
(keep=$(git rev-parse --git-dir)/going-out && mkdir -p "$keep" && new=$(mktemp -d "$keep/XXXXXX") && trap 'rm -r "$new"' EXIT &&
{ git branch --show-current &&
  git --attr-source="$(git hash-object -t tree /dev/null)" -c core.attributesFile=/dev/null \
    log -p --no-textconv --ignore-submodules=none --no-relative --no-color --cc --reverse --format='%nauthor %an <%ae>, committer %cn <%ce>%n%B' origin/main..HEAD &&
  cat description.md; } > "$new/text" &&
python3 /path/to/leaks.py --mark https://github.com/acme/tools "$new/marked" "$new/text" &&
id=$(git hash-object "$new/text") && mv "$new/marked" "$keep/$id.txt" && ls "$keep/$id".*)
```

It names `<hash>.txt`, which the reader gets, and `<hash>.read` if exactly this was read before. In that file, `= ` stands before each line that is public already, because the same line stands in the main branch at the address that you give, here `https://github.com/acme/tools`. The reader passes over those. The guard still searches them, because a private term that is public already is a leak too. It refuses an address that holds a name or a password or asks for one, and each address that your list knows. If a proxy signs in for you, only the list can tell. If the block names no file, a step failed, and nothing may go out. The files lie in `.git`, so they never go out themselves. After the first push, `origin/<your branch>..HEAD` is enough. A tag with a message needs a read of its own, `git cat-file -p <tag>`. What a diff leaves out because `.gitattributes`, `.gitmodules` or a setting of yours says so is in it all the same. That takes git 2.41 or later. So `Binary files ... differ` stands for a picture or another file that isn't text, or for one that `.git/info/attributes` or the attributes of the whole computer name: look at each of them yourself.

**The reader is small.** [`examples/leak-reader.md`](../examples/leak-reader.md) says what to look for. Write your own list of what is private into it. In Claude Code, put it into `~/.claude/agents/` before the session starts: it then runs on a small model, with one tool and [without your project's instructions](https://code.claude.com/docs/en/sub-agents). Everywhere else, start a new agent on a small model with the same text first and the path of the file last, so that the part that never changes can be cached.

**The same read answers a second question.** If you write tools for others, the reader also says whether a stranger would understand the text and could use it. If it answers `not general`, write the lines that it names again, in general words. That costs no read of its own.

**Its answer is kept for exactly this content**, beside the file:

```sh
echo "nothing found, up to commit $(git rev-parse HEAD)" > .git/going-out/<hash>.read
```

So the same content is never read twice. After a change, have only the new part read, `diff -u` between the old file and the new one, and add `after <old hash>` to the note. A program can follow these notes. Where there is none for exactly what goes out, nothing goes out.

If a check finds something, take it out of every commit that would go out, not only out of the last one, because git sends them all. If the reader is only unsure, look for yourself: a place may stay if the same is public already, or if it is advice that anybody could give.

## What a workflow writes by itself

For text that a program posts without anybody in between, such as a review, a reading or a weekly report, the guard is the only check, and it decides alone. Two things make that good enough:

- The program that posts it runs the guard first. If the guard finds something, fails or can't read its list, only the bare result goes out, such as `approve`, and never the reason.
- What the model was given to read holds nothing private that it could repeat.

**What an agent writes or pushes itself keeps all three checks**, also a change to a wiki or a guide, and an answer to a review. There somebody can read first.

## Leave it to a verifier

A rule holds better when a program asks for it. If you have a verifier, for example one that also asks for the note of the second reader, name its command in one place:

```sh
git config leaks.check "my-verifier before-push"
```

The [hook for each push](leaks.md#set-it-up) then runs it instead of `leaks.py`. The command gets what `leaks.py` gets: `--push`, the remote and its address, with git's lines about the push on its input. Git pushes only if it ends with 0. Check other text, such as a comment, with the verifier's own command for that.

Any program will do. `leaks.py` stays the choice that needs nothing installed. One that has been tried in its place is [Agent Verifier](https://github.com/Level5Factory/agent-verifier), at commit `4be49e8`. Its pack `disclosure` reads the same lists, and its pack `readings` holds a push until each reader has left a note. Install it with both packs, and write a `verifier.toml` in a folder of its own:

```toml
[pack.readings]
settings = { by = ["leaks/author", "leaks/reader"] }

[suite.leaks]
all = ["disclosure"]

[suite.going-out]
gate = ["suite:leaks", "readings"]
```

Then name this script in `leaks.check`:

```sh
#!/bin/sh
lists=${LEAKS_LISTS:-$(git config --type=path --get-all leaks.list | paste -s -d : -)}
(IFS=:; cat -- ${lists:-/nowhere}) > /dev/null || { echo "A list of private terms is missing." >&2; exit 2; }
sent=$(cat)
[ -n "$sent" ] || exec python3 /path/to/leaks.py "$@"  # nothing is new, or another program has read git's lines
export AGENT_VERIFIER_DISCLOSURE="$lists"
printf '%s\n' "$sent" | verify --config /path/to/that/folder run going-out --quiet "$@"
```

The notes take the place of the `.read` files. Git keeps them in your clone, one for each commit, and the one on the last commit also names the branch:

```sh
git notes --ref=leaks/reader add -m "nothing found, my-branch too" HEAD
```

`leaks/author` is for the author's own reading. A note with any other words holds the push. A note proves that somebody wrote it, not that they read. For another text, put the note on `git hash-object -w FILE`, and run `verify run going-out --message FILE`. [`leaks_try.py`](leaks.md#try-to-get-past-it) shows what your version of a verifier lets through.

## If something may be out already

Tell the owner at once, in private, where it is. Write nothing about it in public: no commit, issue, pull request or comment, because that shows others where to look. The owner decides what is removed. A key or password counts as known, so revoke it first.

## Make it a rule for your agents

Put this into `AGENTS.md` or the file that your agents read, with your own list of what is private:

```markdown
**Before anything goes to a public repository, three separate checks pass:** the leak guard, your own reading, and a second reader who looks only for leaks. This holds for code, commits with their messages, names of branches, everything written in issues and pull requests, and what a workflow is written to print or post. If one fails or can't run, push and post nothing. Report a leak that may be out already to the owner in private, never in public.
```
