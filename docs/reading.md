# Read a whole repository

A review sees one change at a time. This action has Claude read the whole repository with one question, such as "Where are the faults?", and keeps the answer in one issue. It uses the Claude API, so it is a way to use what is left of a [monthly API credit](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers) before that expires.

## Set it up

1. Copy [`examples/reading.yml`](../examples/reading.yml) to `.github/workflows/`, and put a commit of this repository in place of `COMMIT`.
2. Add the secret `ANTHROPIC_API_KEY` for GitHub Actions.

It runs once a week, or when you press the button on the Actions page. In a public repository GitHub's runners are free. In a private one every minute is billed, so the example does nothing there. An agent's session can ask itself the same question.

## What it does

- **It has two questions of its own.** `bugs` looks for faults in the code, above all for those that lie between two parts. `docs` compares the documentation with the code. For another question, name a file of the repository under `task`. Its first line is the title.
- **Each question has one issue.** Each reading brings that issue up to date with the newest commit. What was mended goes, and the issue closes when nothing is left. A commit that was read already is not read again, as long as that issue has it.
- **Answer in a comment if a finding is wrong.** The next reading gets the answers of people who belong to the repository, and leaves such a finding out, also when the issue was closed.
- **A public issue does not say how to attack.** A finding that an attacker could use only names the place.
- **A used up credit is no failure.** The run then ends with a warning and reads nothing. Every other error fails.

It changes no file. Check a finding against the code before you mend it, because a reading can be wrong.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `task` | `bugs` | `bugs`, `docs`, or a file with a question of your own |
| `skip` | none | Files to leave out, one pattern on each line, such as generated ones |
| `model` | the one that [reviews](review-and-merge.md) | The full name of the model |
| `effort` | `high` | How hard the model thinks, from `low` to `max`. More finds more, and costs more |
| `max-tokens` | `300000` | How many tokens a reading may read and write in all. A repository that needs more is not read, and the run says so |
| `show-usage` | `private` | Where the log shows the tokens and the cost: in `private` repositories, `always` or `never` |
| `token` | GitHub's own | A token that may write issues |

## What it costs

A repository of 100,000 tokens, which is about 10,000 lines, costs 50 cents to one dollar for each question with the usual model (prices of December 2026). A larger model finds more. `claude-fable-5-2` costs twice as much.
