# Main guard

Opens an issue when a push reaches the default branch without a merged pull request, or rewrites its history.

GitHub can refuse such pushes itself with [rulesets or branch protection](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets). Use those where your plan has them. This guard is for repositories that have neither: it cannot stop a push, but it makes sure somebody hears of it.

Copy [`examples/main-guard.yml`](../examples/main-guard.yml) to `.github/workflows/`. The text in `note` is added to the issue.

- The first push to an empty repository is not reported.
- GitHub connects a commit to its pull request a few seconds after the merge. The guard waits up to 60 seconds for that. Change it with `patience`.
- When GitHub gives no answer, the log says so and no issue is opened about it.
- It never fails the job.
