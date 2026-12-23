# Compare models on finished changes

Which model or vendor is good enough to review your changes? This action has one review versions of finished pull requests in which you know the faults, and shows in the log what it found beside them. It posts nothing and decides nothing, so you can try a vendor that you do not trust yet.

## Set it up

1. List the changes in a file such as [`examples/compare.toml`](../examples/compare.toml). For each one it has the number of the pull request, the commit with the faults, and the faults in a few words. If a review asks for changes and the next version mends them, you have such a commit. Take changes of several kinds, and at least ten faults.
2. Copy [`examples/compare.yml`](../examples/compare.yml) to `.github/workflows/`, and put a commit of this repository in place of `COMMIT`.
3. Add a secret with a key for [each vendor](review-and-merge.md#choose-a-vendor) that you want to try.

Then press the button on the Actions page, once for each model. In a public repository GitHub's runners are free.

## Read the result

The log has a part for each change: first the known faults, then the review. Count for each model:

- **How many of the known faults it found.** Go by what the finding means, not by the line that it names.
- **How many of its other findings are wrong.** Each of them costs somebody a look, and as a reason to refuse a change it costs another round. Some are right, and then your list was not complete.
- **How often there was no answer**, and how long each took. That matters most for free offers, which often have small limits.

A change without a fault, with `faults = []`, shows how easily a model refuses for nothing.

Say how many faults this rests on. With ten of them, one more or less is chance. Three more things to know:

- **The list favours whoever made it.** Faults that a model found itself are easy for it, and nobody knows what it missed. So compare the others with each other, or add faults that only showed after a merge.
- **The titles and descriptions are as they are now.** Nobody keeps the old ones. If one was changed together with the mending, it may give a fault away.
- **A change may be known to a newer model** if it learned from public code. Then use newer changes.

## What it does

- **It gives the model what a review would get**, in the same words: the changes, the description, the issues that it closes, and the rules of the repository as they were before that change.
- **It asks about one change at a time**, and goes on if one gets no answer. It fails only if none got one.
- **In a public repository, the [leak guard](review-and-merge.md#what-a-review-may-say-in-public) searches each answer** before it gets into the log. If it finds something, the log only says how many findings there were.
- **In a private repository, it refuses vendors that may train on what they get.** GitHub bills every minute there, and the checkout has to keep its credentials, because old commits are fetched one by one.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `cases` | none | The file with the changes |
| `only` | all | The numbers of the pull requests to take from it |
| `vendor` | none | Who reviews: one of [these vendors](review-and-merge.md#choose-a-vendor) |
| `api-key` | none | The key for that vendor's API, from a secret |
| `model` | the one that the vendor's file names | The full name of the model |
| `effort` | `high` | How hard the model thinks, from `low` to `max` |
| `max-tokens` | `200000` | How many tokens each review may read and write |
| `spec`, `rules`, `generated`, `private-terms`, `show-usage` | as in the reviews | As in the [reviews](review-and-merge.md#settings). Give the same values as there |
| `token` | GitHub's own | A token that may read the repository, its issues and its pull requests |
