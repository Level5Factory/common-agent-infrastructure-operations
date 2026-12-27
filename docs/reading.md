# Read a whole repository

A review sees one change at a time. This action has a model read the whole repository with a question, such as "Where are the faults?", and keeps the answer in one issue. It uses an API that you have a key for, so it is a way to use what is left of a [monthly API credit](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers) before that expires.

## Set it up

1. Copy [`examples/reading.yml`](../examples/reading.yml) to `.github/workflows/`, and put a commit of this repository in place of `COMMIT`.
2. Add the secret `ANTHROPIC_API_KEY` for GitHub Actions.

It runs once a week, or when you press the button on the Actions page. In a public repository GitHub's runners are free. In a private one every minute is billed, so the example does nothing there. An agent's session can ask itself the same question.

## What it does

- **It has two questions of its own.** `bugs` looks for faults in the code, above all for those that lie between two parts. `docs` compares the documentation with the code. For another question, name a file of the repository under `task`. Its first line is the title.
- **Each question has one issue for good.** Each reading brings that issue up to date with the newest commit. What was mended goes, the issue closes when nothing is left, and it opens again when something new is found. It also says which commit was read, so the same one is not read twice, unless somebody answered in the meantime. That is why there is a closed issue even if nothing was ever found.
- **Answer in a comment if a finding is wrong**, and name the finding. Each later reading gets the answers of people who belong to the repository, and leaves such a finding out. Closing the issue alone says nothing.
- **A public issue does not say how to attack.** A finding that an attacker could use only names the place.
- **An issue in a public repository is searched first.** If the [leak guard](review-and-merge.md#what-a-review-may-say-in-public) finds something in it, or could not check it, the issue only says how many things were found. An agent's session can then read the repository itself.
- **A question that fails does not stop the others.** What goes wrong before anything is asked, such as a wrong name under `task`, stops all of them.
- **In a private repository, a used up credit is no failure.** The run then ends with a warning and reads nothing. Every other error fails. In a public one it fails too, and looks like any other error, because everybody can see how a run ended.

It changes no file. Check a finding against the code before you mend it, because a reading can be wrong.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `task` | `bugs` | `bugs`, `docs`, or a file with a question of your own. For several, one on each line |
| `skip` | none | Files to leave out, one pattern on each line, such as generated ones |
| `vendor` | none | Who reads with `api-key`, which needs this, one of [these vendors](review-and-merge.md#choose-a-vendor) |
| `api-key` | none | The key for that vendor's API, from a secret. `anthropic-api-key` is the older way to say `vendor: claude` and this in one |
| `model` | the one that the vendor's file names: `claude-opus-5-6` for `claude` | The full name of the model |
| `effort` | `high` | How hard the model thinks, from `low` to `max`. More finds more, and costs more |
| `max-tokens` | `300000` | How many tokens each question may read and write. A repository that needs more is not read, and the run says so |
| `private-terms` | no list, so in public an issue only says how much was found | Words that must not become public, from a secret, or `none` if you have no such words. [The leak guard](review-and-merge.md#what-a-review-may-say-in-public) looks for them in each issue |
| `show-usage` | `private` | Where the log shows the tokens and the cost: in `private` repositories, `always` or `never` |
| `token` | GitHub's own | A token that may write issues |

## What it costs

A repository of 100,000 tokens, which is about 10,000 lines, costs 50 cents to one dollar for the first question with the usual model (prices of December 2026). A larger model finds more. `claude-fable-5-2` costs twice as much.

Each further question in the same step costs about 40 cents less, because it finds the files in [Claude's cache](https://platform.claude.com/docs/en/build-with-claude/prompt-caching), where they cost a twentieth with the usual model. For that, the first question goes alone, and the others follow as soon as its answer begins. With one question alone nothing is put there, because that costs a quarter more and nothing would read it again.
