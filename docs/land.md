# Review and merge from a session

`tools/land.py` lets the agent that wrote a pull request have it reviewed and merge it, from its own session. It needs no workflow and no API key. The review is done by a second agent that knows nothing of the work, and it uses the plan or the model that your sessions use. To have GitHub Actions do the same with an API key, see [Review and merge](review-and-merge.md). [Both together](#beside-the-workflow) work too.

```sh
python3 tools/land.py start 12                      # once the checks have passed
python3 tools/land.py finish 12 /tmp/…/answer.json  # once the reviewer has answered
```

Run it in a clone of the repository that the pull request belongs to. It needs Python 3.11 or later, git 2.41 or later, and gh. The address of `origin` tells which code host it is on. If it does not, as behind a proxy, set the environment variable `CODE_HOST` to `github`, the only one so far.

## The steps

1. **Mark the pull request ready, and let the checks pass.** The checks can be GitHub Actions, another app or commit statuses. `start` waits 20 seconds for them, or as long as `--wait` says, and otherwise tells you what is missing. Where no workflow runs them, run [the checks from your session](session-checks.md) and, if the last line of the report says `pass` for this commit, set a commit status with gh, which counts here as `status:name`.
2. **`start` writes one file** with all that a reviewer needs: the change, its description, the issues that it closes, the spec, and the rules as they are on the base branch. It prints the task for the reviewer in one line.
3. **Give that task to an agent with a fresh context.** In Claude Code this is a subagent, elsewhere a new session. Say nothing else about the work, or it starts to see it as you do. It only has to read one file and write one. The fewer other tools it gets, the less the review costs.
4. **`finish` posts the answer** on the pull request and merges. The merge names the commit that was reviewed, so nothing newer can slip in. `--message FILE` gives the commit message, title first. If something else stopped it after the review was posted, run `finish` again without the answer.

If the review asks for changes, mend them, push once, and begin again. One commit with one description is only reviewed once. If a finding is wrong, show why in the description: that counts as something new to review. An approval no longer counts once the description, an issue that it closes, the rules or the branch that it goes into have changed. A newer commit on that branch does not matter, unless you set `level`. A refusal stands until the change itself or its description is another one.

## Beside the workflow

Where a repository has the workflow of [Review and merge](review-and-merge.md), that one comes first, and this tool does only what it left undone. `start` finds out by itself:

| The workflow, for this commit | What `start` does |
| --- | --- |
| still runs | It says so. Come back only if it ends without a review |
| has approved | It says so. The workflow merges too. If GitHub did not let the workflow do it, which can happen with a change to a file in `.github/workflows/`, then `finish` without an answer merges it. If the workflow left it open for a reason of its own, such as its `max-lines`, `finish` names that reason beside its own ones and needs a person's yes. If the reason is gone, run that job again instead. The workflow must have read what is there now: this commit with its description, going into this branch, by these `rules` and this `spec`. So give both the same `rules` and `spec`; otherwise, or with an older version of the action, it asks for a review of its own |
| has refused this change, also under an earlier commit | It names that review. Only another change or another description gets a new one |
| ended without a review, for example because the API credit is used up, or because the repository is private | It goes on, and does not count the workflow as a failed check |
| did not run | It goes on |

So every commit is reviewed once, and nothing has to be switched when a credit ends or comes back. The workflow itself knows nothing of the reviews in sessions. If it runs again after a session refused a change, it reviews that change as if it were new.

## What keeps it open

| Reason | What helps |
| --- | --- |
| A check failed or still runs, or none has passed | Mend it. Nothing overrides this |
| There is no review of this very commit, its answer cannot be used, or it has a blocking finding | A new review after the mend. Nothing overrides this |
| It is a draft, conflicts, comes from a fork, has the hold label, or a person asked for changes | What the message says |
| It is larger than `max_lines`, changes a file under `person`, or follows too many reverts | A person's yes to all the reasons that it gives, and then `--agreed` with the code that it shows. `finish` also needs `--where`, which says whose yes that is and where it can be found, such as `--where "the owner, in the session"`, and posts it on the pull request. Name no person there if everybody can read it. If a reason changes, it asks again: for one more file, or for another number of lines, but not for a later version of the same files. `start` says so before the review costs anything |

## Settings

Every setting has a default that fits any repository. An organization keeps its own in one file and passes it with `--settings FILE`. A repository can have a `.github/land.toml`, which comes before that file. It is read from the base branch, so a pull request cannot loosen its own rules. [`examples/land.toml`](../examples/land.toml) has them all.

| Setting | Default | What it does |
| --- | --- | --- |
| `method` | the only one that the repository allows | `squash`, `merge` or `rebase` |
| `max_lines` | `0`, no limit | A change with more lines, added and deleted ones together, needs a person's yes |
| `person` | `["default"]` | Patterns of files that need a person's yes, `[]` for none. `default` stands for what runs checks, pins packages or tells agents how to work: `BY_HAND` in [`merge.py`](../actions/merge/merge.py). In a repository's own file, `organization` stands for the list in the organization's file, so `["organization", "lists/*"]` adds to that. The reviewer is told to take care with the default ones and with yours |
| `reverts`, `revert_days` | `2` and `90` | After that many reverts for the same issue in that many days, the next change for it needs a person's yes. `reverts = 0` for no limit |
| `checks` | `["*"]`, any check | The names of the checks that must have passed, `status:name` for a commit status. One has to pass in any case. All others that ran must have passed too, except those that were skipped |
| `workflow` | `review-and-merge.yml` | The file name of the workflow that reviews first. Its checks do not count, so name no other one here. `""` if there is one of that name that does something else |
| `level` | `false` | Whether the branch must hold all of the branch that it goes into |
| `spec` | none | Patterns of files that say what the software must do, for the reviewer |
| `rules` | none | Patterns of files with rules for agents, besides every `AGENTS.md`, `CLAUDE.md` and `REVIEW.md`. The reviewer reads them, and is told to take care with a change to one. If such a change needs a person's yes, name the file under `person` too |
| `trusted` | none | Other repositories, as `owner/name`, whose default branch counts as reviewed |
| `generated` | none | Patterns of files that a tool writes. The reviewer gets a length and the start of a checksum in place of the encoded data in them, as [Review and merge](review-and-merge.md#what-a-review-costs) says. Do not name files that run. A refusal still stands when this setting changes, until the change or its description is another one |
| `light` | none | Patterns of files that are easy to review, such as `*.md`. For a change to only these, `start` says that a small and cheap model is enough. For a change that needs care, it asks for the strongest one |
| `rounds` | `3` | From which review on that asks for changes it also says to [change the method](improving.md#the-third-time), and not only the place. `0` for never |
| `before` | none | Commands that must succeed before a review starts and before the merge, such as `python3 tools/pins.py check shared`, or the question whether a [numbered build](numbered-builds.md#dont-merge-while-a-build-runs) still runs. They run without a shell where you call this tool, and in the folder that you are in. If that holds the branch of the pull request, a script of the repository is the one of the change: put such a script under `person`, or call one from elsewhere. `{branch}`, `{commit}` and `{number}` stand for those of the pull request. Somebody else chose the name of the branch, so `{branch}` has to be a word of its own, or the value in `--option={branch}`, and a script gets it as `sh -c '... "$1"' - {branch}`. A name with other signs than letters, digits and `_ . / + # @ -` is not handed on, and keeps the pull request open. A command that fails or gives no answer within ten minutes keeps it open, and nothing in this tool overrides that. The workflow that reviews and merges does not know this setting |
| `hold_label` | `["hold"]` | The labels that keep a pull request open. For work that is not finished, mark it as a draft instead |

## Good to know

- **It shows what was done, and does not prove it.** The review is a comment, and whoever can write to the repository can write one. Comments by others do not count, so gh must be signed in as an account that may write to the repository. What an agent merges without this tool, nobody checks. A ruleset for the main branch can at least ask for the pull request and the checks.
- **A review can miss things.** Keep real tests beside it, and list under `person` what must never merge unseen.
- **Nothing private leaves by itself, but the review is public where the repository is.** The reviewer only gets what belongs to the pull request. In a public repository the [leak guard](leaks.md) searches the review, your `--message` and your `--where` before they go there, with the lists that `leaks.list` or `LEAKS_LISTS` name. If it finds something, only the verdict is posted, and you see the rest and the reason. With such a commit message or `--where` nothing merges.
- **A review of the workflow can come without its reasons**, because the guard [held them back](review-and-merge.md#what-a-review-may-say-in-public). Then `start` lets you review the same commit again, so that you learn what to mend.
