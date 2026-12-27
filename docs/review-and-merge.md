# Review and merge

A model reviews each pull request. If the review approves it, and the build, the types, the tests, the linter and the scans for secrets and security holes all pass, it merges without anybody pressing a button.

Agents that work in sessions of their own can do the same without a workflow and without a key: see [Review and merge from a session](land.md). The two fit together. This workflow comes first, and a session does what it leaves undone: when a credit is used up, when there is no key, and in private repositories, where GitHub bills every minute of a workflow.

## Set it up

1. Copy [`examples/review-and-merge.yml`](../examples/review-and-merge.yml) to `.github/workflows/`, and put a commit of this repository in place of `COMMIT`, three times.
2. Add one secret for GitHub Actions. For an organisation, add it once in the organisation's settings. On GitHub's free plan, private repositories cannot read those, so each private repository needs its own.
   - `CLAUDE_CODE_OAUTH_TOKEN` uses a Claude subscription. Run `claude setup-token` to make one.
   - `ANTHROPIC_API_KEY` uses the Claude API, and is billed there. The [API credit that comes with a Claude plan](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers) pays for it too.

   If both are there, the first one is used.
3. Under `CHECKS`, name the job that covers each of `build`, `types`, `tests`, `lint`, `secrets` and `security`. One job may cover several, and the [check action](checks.md) can run all six. Until all six are named, pull requests are reviewed but none merges by itself.

The example reviews in public repositories only, where GitHub's runners are free. In a private one its jobs are skipped, which costs nothing. To have it review there too, take out the line about that.

A review that did not happen never looks like one that approved: without a secret, or when the API gives no answer, the `review` check fails and says why. An agent's session can then [do it instead](land.md).

## What happens to a pull request

| Pull request | What happens |
| --- | --- |
| A draft | Nothing, until it is marked ready |
| All checks pass, and the review approves it | It merges, in the way that `method` names |
| The review finds something that would do harm | The findings are posted, and the `review` check fails. The next push is reviewed afresh |
| A check fails, or one that you named is skipped or never runs | It is not reviewed, the `review` check fails and says why, and it stays open. If the check passes when you repeat it, run the failed `review` job again |
| It conflicts | It is not reviewed, and stays open |
| A run is repeated after the review asked for changes, and nothing has changed | The review counts again. Push a commit, or change the description and run the job again, to get a new one |
| It now goes into another branch than the one it was reviewed for | It stays open until a new commit is pushed, so that everything runs again |
| It changes a file in `.github/workflows/`, and `by-hand` lets it | It is reviewed, and merges like any other. GitHub can still refuse this to its built-in token. Then [a session merges it](land.md), or `merge` needs a `token` of your own that may |
| A person asked for changes and has not approved since | It is not reviewed, and stays open |
| It has the label `hold`, or another one that `hold-label` names | It is not reviewed, and stays open. Take the label off and run the job again |
| It changes more lines than `max-lines` | It is reviewed, and a person merges it |
| It changes a workflow, a lockfile, the settings of a linter or scanner, or a file that tells agents how to work, such as `AGENTS.md` or `.claude/` | It is reviewed, and a person merges it, unless `by-hand` says otherwise. The full list is `BY_HAND` in [`merge.py`](../actions/merge/merge.py) |
| Changes for the same issue were reverted as often as `reverts` says | It is reviewed, and a person merges it. If it names no issue, all reverts count |
| It comes from a fork | A person reviews and merges it. GitHub gives such runs no secrets |
| A bot opened it | The review refuses to run, so a person reviews and merges it |

Only the commit that was reviewed and checked can merge. If a newer one arrives in between, that one is reviewed first.

## What the reviewer sees

Each review starts afresh, and its brief is to find the reason why the change must not merge. It sees three things and nothing else of the repository:

- **The change**, with 20 lines around each part of it. What `.gitattributes` and `.gitmodules` say about showing it makes no difference. This takes git 2.41 or later, which GitHub's runners have.
- **The spec:** the title and description, the issues that the description closes (`Closes #12`), and the files that you name under `spec`.
- **The rules:** every `AGENTS.md`, `CLAUDE.md` and `REVIEW.md`. Put what only a review needs in `REVIEW.md`, such as "Every change to the parser needs a test". If you keep rules in another file, name it under `rules`. If a tool makes other files for agents out of a guide, name only the guide, or the reviewer reads the same text twice. The reviewer is told to take care with a change to a file that you name there. If only a person may merge such a change, name the file under `by-hand` too.

Once a review has asked for changes, the next one also gets its text. In a session, that is the last one from either the session or the workflow. The reviewer checks first whether all of that is mended. An approval never gets there.

A change that moves a submodule, an action or a reusable workflow to another commit shows only the number of that commit, so the reviewer refuses it. Name the repository under `trusted` if its default branch is reviewed already. The reviewer is then told when the commit is on that branch, and what lies between the old and the new one. It also accepts a call that follows that branch. Do not name a private repository there in a public one, because the titles of its commits can show up in the review.

The rules and the files under `spec` are read from the branch that the change goes into, so a pull request cannot loosen its own review.

Where a change touches what runs checks, pins packages or tells agents how to work, the reviewer is told so. It then has to say what that does, and to refuse it if a check gets weaker or somebody gains a right without a reason. Those files are `BY_HAND` in [`merge.py`](../actions/merge/merge.py).

It goes through eight areas one after the other: correctness, corner cases, tests, security, secrecy, rules, performance and quality. Each finding names its area. The review also lists what it could not judge from what it saw.

## What a review may say in public

The reviewer sees titles of commits, issues and pull requests, and a model can also write what nobody expected. So in a public repository the [leak guard](leaks.md) searches each review before it is posted, and before it gets into the log.

- **Name your private terms** in a secret with the name `PRIVATE_TERMS`, in the [form of the guard's list](leaks.md#set-it-up). For an organisation, one secret for all its public repositories is enough. Then give it to the review as `private-terms`. If you have no such terms, give it the word `none`: the guard then only looks for keys and tokens.
- **Without a list that can be used, only the verdict and the places are posted**: which files and lines of the change a finding is about, and its area, such as `tests`. The run does not say what is the matter with the list. Try it with [`leaks.py`](leaks.md).
- **The secret is a copy.** It does not change with your list, and nothing tells you that it is old. If nobody sees to that, leave `private-terms` out.
- **If it finds something, only the verdict and the places are posted.** The same happens if the guard could not check. The verdict counts as always. Neither the review nor the log says what was found, because that would be the leak.
- **To learn what such a review asks for**, have the commit [reviewed in a session](land.md). There the agent reads the whole review, and what the guard found in it.

GitHub keeps no copy of a review that was held back.

**If the model gives no answer, a public log does not say what its vendor said instead.** That can be about your account. The log only says who gave no answer, and with an API key also whether the vendor blames its own servers. In a private repository, it says all.

## Settings

Set these under `with:` in the workflow.

| Action | Setting | Default | What it does |
| --- | --- | --- | --- |
| `review` | `vendor` | none | Who reviews with `api-key`, which needs this: one of [these vendors](#choose-a-vendor) |
| `review` | `api-key` | none | The key for that vendor's API, from a secret. `anthropic-api-key` is the older way to say `vendor: claude` and this in one |
| `review` | `model` | With a key, the one that the vendor's file names: `claude-opus-5-6` for `claude`. With a token, Claude Code's own | The model that reviews. With a key, give its full name |
| `review` | `effort` | `high` | With a key: how hard the model thinks, from `low` to `max`. More finds more, and costs more |
| `review` | `careful-model`, `careful-effort` | the same as above | With a key: another model or effort for a change to a file that decides what runs, is trusted or tells agents how to work |
| `review` | `light` | none | Files that are easy to review, one pattern on each line, such as `*.md` |
| `review` | `light-model`, `light-effort` | the same as `model` and `effort` | With a key: another model or effort for a change to only `light` files. Where `careful-model` applies, it comes first |
| `review` | `max-tokens` | `100000` | With a key: how many tokens a review may read and write. A change that needs more is not reviewed |
| `review` | `daily` | `0`, no limit | How many reviews the repository gets in 24 hours. [After that, a session reviews](#what-a-review-costs) |
| `review` | `rounds` | `3` | From which review on that asks for changes it also says to [change the method](improving.md#the-third-time). `0` for never |
| `review` | `show-usage` | `private` | Where to show the tokens and the cost of each review: in `private` repositories, `always` or `never` |
| `review` | `spec` | none | Files that say what the software must do, one pattern on each line |
| `review` | `rules` | none | More files with rules for working in the repository, one pattern on each line. `careful-model` is for a change to one of them too |
| `review` | `trusted` | none | Other repositories, as `owner/name`, one on each line, whose default branch counts as reviewed |
| `review` | `private-terms` | no list, so in public only the verdict and the places are shown | Words that must not become public, from a secret, for [the leak guard](#what-a-review-may-say-in-public), or `none` if you have no such words |
| `review` | `generated` | none | Files that a tool writes, one pattern on each line. [The reviewer gets them shorter](#what-a-review-costs) |
| `merge` | `method` | the only one that the repository allows | `squash`, `merge` or `rebase` |
| `merge` | `checks` | none | The check that covers each kind, as `kind: name`, one on each line. The name is the one that GitHub shows. For a commit status, which tools outside GitHub Actions often set, write `kind: status:name` |
| `merge` | `max-lines` | `0`, no limit | How many lines may change, added and deleted ones together |
| `merge` | `reverts`, `revert-days` | `2`, `90` | After how many reverts for the same issue, in how many days, a person decides. `0` for never |
| `merge` | `by-hand` | `default` | Files that only a person may merge a change to, one pattern on each line. `default` stands for what runs checks, pins packages or tells agents how to work, and `none` for no file. What you name takes the place of `default`, so repeat that word to add to it |
| `merge` | `hold-label` | `hold` | The label that keeps a pull request open, or several, one on each line. For work that is not finished, mark it as a draft instead |
| `merge` | `patience` | `1200` | How many seconds to wait for the other checks |
| `merge` | `only-wait` | `false` | `true` to merge nothing, and to fail unless every check has passed and nothing else is in the way of a review |

## Choose a vendor

With a key, `vendor` says who reviews. Each one is a file in [`vendors/`](../vendors), which also says where its terms and prices stand:

| `vendor` | Asks | `api-key` | For private repositories | What it lacks |
| --- | --- | --- | --- | --- |
| `claude` | The Claude API | An API key | Yes | |
| `gemini` | The Gemini API | An API key | No, because Google may use what a key without billing sends | Efforts above `high`, which count as that |
| `cloudflare` | Cloudflare Workers AI | The number of the account and an API token, with a colon between them | Yes | A fixed form of answers, and efforts above `high`, which count as that |
| `kilo` | A free model that the gateway of Kilo Code picks, so far only to [compare](compare.md) | None, and its limit holds for each internet address | No, because what it gets may be used for training | A fixed form of answers, and a setting for the effort |

In a private repository, the run refuses a vendor that is not for one. Another vendor may find less than the one you have, so [compare](compare.md) them on finished changes before it decides on new ones.

## Add a vendor

Put a file with its name into `vendors/`, beside [`claude.py`](../vendors/claude.py). [`asking.py`](../vendors/asking.py) says what the file has to do. The vendor may be a model that is asked directly, or an agent that gets the files in a folder. It may lack a setting for the effort, a cache or a fixed form of answers. The run then says what happens instead. An answer that does not have the right form never counts, whoever gives it. If it understands the form of OpenAI's Chat Completions, as most do, [`shared/chat.py`](../vendors/shared/chat.py) does nearly all of that, and the file is as short as [`gemini.py`](../vendors/gemini.py). Only a file with `PRIVATE = True` may get a private repository. Write that if the vendor's terms make sure that it does not train on what it gets. If that is not clear, leave it out.

## Moving from a version before commit `b5f99cf` of 22 December 2026

This is only for those who used `merge` before that commit. Three of its defaults are no longer the same, so look at your workflow when you raise its pin:

- `by-hand` used to add to the usual files. Now it takes their place. If you name files of your own, put `default` on a line above them, or changes to workflows, lockfiles and rules for agents no longer wait for a person. The job says so for as long as you have neither `default` nor `none` there, and so does a comment on each pull request that merges with such a file.
- `max-lines` was `300`, and now there is no limit unless you set one.
- `method` was `squash`. Now it is the only way that the repository allows, and you have to set it if that allows several.

## What a review costs

With a key and the usual model, a review that reads 20,000 tokens and writes 10,000 costs 28 cents (prices of December 2026). What Claude thinks counts as written. To keep that low:

- **Need few rounds.** Each round is a whole review, and what Claude writes costs five times as much as what it reads. So the reviewer names everything at once, and blocks for a case that hardly ever happens only if something is lost or revealed. In the next round it also gets what the last review asked for. You help with a short description, because the reviewer holds the change to every sentence of it. Mend everything in one push, and never push for remarks that are not in the way. From the third refusal on, the review also says to [change the method](improving.md#the-third-time), because what it finds then often came with a mend.
- The review waits for the checks, and does not start if one fails.
- What a review asked to change is not reviewed again until something is different: the change with its surroundings, the description, the issues, the rules, what `generated` leaves out, the model or the effort. An approval is not remembered, because a workflow that somebody pushes could post one under the same name. Only `land.py finish` without an answer goes by an approval that was posted, so it trusts everyone who may push to the repository, as it does for its own reviews. If you give `review` a `token` of your own, nothing is remembered, because only reviews by GitHub's own bot count for this.
- `max-tokens` is a limit for each run, and all its attempts count. One answer, the thinking included, can take 32,000 of them, or a quarter of a larger limit up to 64,000. A strong model that thinks hard can need that. Claude is only asked if that many are left, because an answer that is cut short costs money for nothing. So the usual limit leaves 68,000 for the change and what goes with it, and a second attempt only follows if the first one left enough. An answer that breaks off counts with the most that it could have, so the real cost can be lower than the one shown.
- **`daily` makes a credit last.** It says how many reviews the repository gets in 24 hours. After that nobody is asked, and the job fails with a note, so nothing looks reviewed that was not. An agent then has the change [reviewed in its session](land.md), or somebody runs the job again later. Only posted reviews count, not those that ended without an answer, and with a `token` of your own none do.
- A cheaper `model` or a lower `effort` costs less, and can miss more. `light-model` has it only for the files that you name under `light`.
- The rules and the spec come before the change, and stay in [Claude's cache](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) for five minutes. A review in that time, of any pull request into the same branch, reads them for a twentieth with the usual model. It saves little where the rules are short, and it only costs more, a quarter of that part, if less than one review in five follows that soon. The change itself is never put there, because nothing reads it twice.
- Name under `generated` the files that a tool writes, if they hold hashes or other encoded data. There the reviewer gets a length and the start of a checksum in place of each unbroken run of more than 80 letters, digits and the signs `+/=_-`, if a digit is in it. It is told so. The notes in a [wiki](documentation.md) shrink to less than half this way. Do not name files that run. The check for secrets still reads everything.

In a private repository, the summary of the run and the posted review say what it took. The review also has it in a hidden line for programs, `<!-- usage: {…} -->`, and the action has it as the output `usage`. In a public repository everybody could read that, so only the output has it, unless you set `show-usage` to `always`. Claude Code, which reviews when you use a token, writes its cost into the log in every case.

## Know before you rely on it

- **Keep the two jobs in a workflow file of their own.** The other jobs in that file do not count as checks, because the job that merges cannot wait for itself. Every other workflow that runs on the commit is waited for to its end.
- **Say in `AGENTS.md` what may be public.** The reviewer does not know what the owner has decided. So one review can ask about a name or a link, such as the line that says who wanted a change, and the next one lets it pass. If a rule of the repository settles it, all of them go by that.
- **A check belongs to a commit, not to a pull request.** If the same commit was checked for another branch, that result counts here too. To move a pull request to another branch, push a commit afterwards.
- **Anybody who can push can set a commit status.** A check can only come from an app. So name a status only if you trust all of them. If one of your checks has a name that begins with `status:`, give it another, because it looks like a status here. A status that you do not name is still waited for, once it is there.
- **A review can miss things.** Anybody who can push a branch can get a change merged if the reviewer sees nothing wrong with it. Keep real tests beside it, and list in `by-hand` whatever must never merge unseen, such as `default` and `pyproject.toml` if that holds settings of your checks.
- **The reviewer can only read.** With a token, Claude Code reads the files and has no shell and no web access. With a key, everything goes to the vendor's API in one request, without any tools, so a change too large for that is not reviewed. The job that merges runs without the reviewer.
- **Some organizations need another model.** `claude-opus-5-6` is not there for an organization that lets Anthropic keep no data, unless Anthropic has allowed it. Name another one under `model`.
- **A safety filter can stop a review**, most likely of code about security. With a key, the API then has another model do it where it can. If that does not help, the change counts as not approved, and a person looks at it.
- **A revert counts if git or GitHub wrote its title**, as in `Revert "Add a greeting"`. A change taken back in other words is not seen. With `rebase` or `merge`, each commit that is taken back counts as one.
- **Protect your main branch too.** GitHub runs the workflows of a branch as they are on that branch. So whoever can push one can also push a workflow that merges without any review, or that reads your secrets. These actions cannot stop that. A ruleset for the main branch that asks for a pull request, and for the checks and the `review` to pass, stops everything short of a forgery. Leave out the `review` if sessions review too, because it fails where they step in. A job that is skipped, as in the example in a private repository, counts as passed for a ruleset. [`examples/ruleset.json`](../examples/ruleset.json) is one to import, once the names in it are those of your checks: a check that never reports stops every merge. It does not ask for the `review`, so add that if no session reviews. The number beside each says that it has to come from GitHub Actions. On GitHub's free plan only public repositories can have one.
- **A merge made this way starts no other workflow.** GitHub does this for everything done with its built-in token. If a workflow must run on the push to your main branch, such as a release, start it by name in the job's last step, as [Release](release.md#what-starts-it) shows, or give `merge` a `token` from a GitHub App of your own.
