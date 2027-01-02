# Before anything becomes public

What reaches a public repository can't be taken back: others copy it, and git keeps it. So three checks come first, each by itself. Nothing is pushed or posted unless all three pass. A check that could not run has not passed.

1. **The guard.** [`leaks.py`](leaks.md) compares what goes out with your private lists. It doesn't get tired, but it knows only the terms on the lists.
2. **Your own reading.** Read everything that goes out once more, only for this. Look past the names: a plan, a decision, a number, a customer, a path on a computer, or an example that comes from real work gives something away too.
3. **A second reader.** Somebody who didn't write it, and who looks only for leaks. For an agent, that is a new agent that knows nothing of the conversation. If the text is about a tool for others, this reader also says [whether it is general](#keep-it-cheap).

A review on GitHub is none of the three, because it comes after the push.

## What counts as going out

- Files and their names, commit messages, authors, and the names of branches and tags.
- Issues, pull requests, reviews, comments, releases and wikis, with their titles.
- What a workflow writes by itself, such as a review by a model. Nobody can read that first, so there [the guard alone decides](review-and-merge.md#what-a-review-may-say-in-public).
- What a workflow prints. In a public repository [everybody can see the logs](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility). So before you push a workflow, or a script that one runs, ask what it could print.

Before you make a repository public that was private so far, search [what stands there already](published.md) too: its issues, comments and logs become public with it.

When in doubt, it is private. What is public already, such as a quote from the same repository, needs no second check.

## Keep it cheap

**The guard comes first.** It costs no tokens, so nobody reads anything before it has passed.

**One read covers a push**: its commits, the name of the branch, and the text of the pull request, here in `description.md`. [`going_out.py`](going-out.md) asks the guard, and then puts all of it into a new folder, the packet, without what the destination has already:

```sh
python3 /path/to/going_out.py packet ../packet HEAD --text description.md
```

If it ends with something else than 0, nothing may go out. The folder holds what is private, so it lies outside of every repository.

**The reader is small.** `BRIEF.md` in the packet says what to look for and how to answer. Write your own list of what is private into a file outside of any public repository, and name it with `git config leaks.brief <file>`: each packet then has it too. Give the path of `BRIEF.md` to a new agent on a small model, and nothing else. For a text alone, [`examples/leak-reader.md`](../examples/leak-reader.md) says the same in short. In Claude Code, put it into `~/.claude/agents/` before the session starts: it then runs on a small model, with one tool and [without your project's instructions](https://code.claude.com/docs/en/sub-agents).

**The same read answers a second question.** If you write tools for others, the reader also says whether a stranger would understand the text and could use it. If it answers `not general`, write the lines that it names again, in general words. That costs no read of its own.

**The answers are kept for exactly this content.** Yours goes into `author.md` in the packet, and the one of the second reader into `reader.md`. This notes in `.git` that what was read may go out, if both are clean:

```sh
python3 /path/to/going_out.py passed ../packet
```

So the same content is never read twice: after a change, the next packet has only what has not passed yet. Where there is no note for exactly what goes out, nothing goes out, and [the hook](#leave-it-to-a-verifier) sees to that. Post a text from the file in the packet, because that is the one that was read.

If a check finds something, take it out of every commit that would go out, not only out of the last one, because git sends them all. If the reader is only unsure, look for yourself, and let them answer again: a place may stay if the same is public already, or if it is advice that anybody could give.

## Leave it to a verifier

A rule holds better when a program asks for it. `going_out.py` runs the guard and then refuses a push with anything in it that has no note of both readers. Name it in the repository, or with `--global` for all of them:

```sh
git config leaks.check "python3 /path/to/going_out.py"
```

If you have a verifier of your own, name its command there instead.

The [hook for each push](leaks.md#set-it-up) then runs it instead of `leaks.py`. The command gets what `leaks.py` gets: `--push`, the remote and its address, with git's lines about the push on its input. Git pushes only if it ends with 0. Check other text, such as a comment, with the verifier's own command for that.

## If something may be out already

Tell the owner at once, in private, where it is. Write nothing about it in public: no commit, issue, pull request or comment, because that shows others where to look. The owner decides what is removed. A key or password counts as known, so revoke it first.

## Make it a rule for your agents

Put this into `AGENTS.md` or the file that your agents read, with your own list of what is private:

```markdown
**Before anything goes to a public repository, three separate checks pass:** the leak guard, your own reading, and a second reader who looks only for leaks. This holds for code, commits with their messages, names of branches, everything written in issues and pull requests, and what a workflow is written to print or post. If one fails or can't run, push and post nothing. Report a leak that may be out already to the owner in private, never in public.
```
