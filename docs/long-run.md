# A long run that can be resumed

A build or test run of hours, on one machine outside an agent's sandbox, that goes on from where a stopped run of the
same commit stopped. Two files: a workflow, below, and the driver [`examples/stages.sh`](../examples/stages.sh). For
many machines at once and shorter slots, use [Split](split.md); to be told of a job that runs elsewhere, [Offload](offload.md).

- **The workflow** is started by hand. It picks a GitHub-hosted runner, a runner service or a self-hosted machine; puts
  back the states of a stopped run, but only of a run of this very commit; keeps every log and state as an artifact,
  also when the run stops; and posts the result to a pull request, so that whoever started it is told without polling.
- **What is kept.** The states are kept when the job itself ends the run: a failed stage, the step's time limit or a
  cancel. A machine that is lost keeps nothing, so a stage that runs for hours should save its own state often and
  cut its work into stages that can be skipped. Only `$STAGE_STATE` comes back on a fresh checkout: a stage whose
  results later stages need keeps them there.
- **The driver** runs the stages listed in a file, one `name: command` a line (`!name` stops the run when that stage
  fails). It logs each pass with the code (the tree of `HEAD`) it passed on, and passes over what an earlier run of the
  same code finished. A stage keeps its own state in `$STAGE_STATE`, so a long stage can go on from its last saved
  point. No stage reads standard input. It checks the whole file before the first stage runs, and records passes only on
  a checkout without changes to tracked files. Put `run-state/` into `.gitignore` where you run it by hand. Its tests
  are in `tests/test_long_run.py`.

## The stages

```text
!gate: make bench-gate
!suite: make test
fuzz: make fuzz STATE=$STAGE_STATE
other-pythons: make test-matrix
```

## The workflow

It stands here and not in `examples/`, because every example there calls an action of this repository and this
workflow needs none. Copy it into `.github/workflows/`, with `stages.sh` and `stages.txt` at the top of your repository, and set the label of
your runner service in place of `RUNNER-SERVICE-LABEL`.

```yaml
# One long build or test run on a machine outside the agents' sandboxes, which can go on from where a stopped run of the
# same commit stopped. Started by hand or by an agent; nothing starts it by itself.
#   machine   service: a hosted runner service (set its runner label below);
#             hosted: a GitHub-hosted runner; self-hosted: a runner of your own with the label `builds`
#   pr        the pull request that hears the result as a comment, so that whoever started it is told without polling
#   resume    the number of a stopped run of this very commit: its logs and states are put back first, and the driver
#             skips what that run finished
# Every log and state is kept as the artifact `long-run`, also when the run stops partway.
name: Long run

on:
  workflow_dispatch:
    inputs:
      machine:
        description: Where it runs
        type: choice
        options: [service, hosted, self-hosted]
        default: hosted
      pr:
        description: The pull request to tell the result (a number), or empty
        required: false
        default: ''
      resume:
        description: The run of a stopped build to go on from (its number), or empty
        required: false
        default: ''

permissions:
  actions: read                    # the artifact of the run to go on from
  contents: read
  pull-requests: write

env:
  STATE: run-state                 # where the driver keeps its log and the state of each stage

jobs:
  run:
    runs-on: ${{ inputs.machine == 'self-hosted' && fromJSON('["self-hosted", "builds"]') || inputs.machine == 'service' && 'RUNNER-SERVICE-LABEL' || 'ubuntu-latest' }}
    timeout-minutes: 355
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - name: Check the stopped run, which must be of this very commit
        if: inputs.resume != ''
        env:
          GH_TOKEN: ${{ github.token }}
          RESUME: ${{ inputs.resume }}
        run: |
          case "$RESUME" in *[!0-9]*) echo "resume is no number: $RESUME" >&2; exit 1 ;; esac
          sha=$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$RESUME" --jq .head_sha)
          [ "$sha" = "$(git rev-parse HEAD)" ] || { echo "run $RESUME was of $sha, not of this commit" >&2; exit 1; }
      - name: Fetch its states
        if: inputs.resume != ''
        uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2
        with:
          name: long-run
          run-id: ${{ inputs.resume }}
          github-token: ${{ github.token }}
          path: ${{ runner.temp }}/resume
      - name: Put them back
        if: inputs.resume != ''
        env:
          FROM: ${{ runner.temp }}/resume
          RESUME: ${{ inputs.resume }}
        run: |
          # the artifact holds the contents of the state folder at its top
          [ -f "$FROM/run.log" ] || { echo "run $RESUME kept no run.log: nothing to go on from" >&2; exit 1; }
          rm -rf "$STATE" && mkdir -p "$STATE" && cp -a "$FROM/." "$STATE/"
      - name: Run
        timeout-minutes: 320       # well under the job's limit, so that the states are kept and the pull request told
        run: bash stages.sh stages.txt
      - name: Keep the logs and states
        if: always()
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
        with:
          name: long-run
          path: ${{ env.STATE }}/
          include-hidden-files: true
          if-no-files-found: warn
      - name: Tell the pull request
        if: always() && inputs.pr != ''
        env:
          GH_TOKEN: ${{ github.token }}
          PR: ${{ inputs.pr }}
          RESULT: ${{ job.status }}
          RUN: ${{ github.server_url }}/${{ github.repository }}/actions/runs/${{ github.run_id }}
        run: |
          case "$PR" in ''|*[!0-9]*) echo "pr is no number: $PR" >&2; exit 1 ;; esac
          last=$(tail -n 3 "$STATE/run.log" 2>/dev/null || echo '(no log)')
          gh api "repos/$GITHUB_REPOSITORY/issues/$PR/comments" \
            -f body="$(printf 'Long run on %s: %s (%s).\n\n```\n%s\n```\n' "$(git rev-parse --short HEAD)" "$RESULT" "$RUN" "$last")" --jq .html_url
```

## Safety

- Started by hand or by an agent (`workflow_dispatch`); nothing starts it by itself.
- The stages come from `stages.txt` in your repository, never from the inputs of a run, and states are taken back only
  from a run of the same commit, checked before anything is fetched.
- The comment on the pull request carries the result and the last lines of `run.log`, which name stages and never
  their output: a stage's output stays in the artifact.
- A self-hosted runner should serve only your private repositories: see Offload (`docs/offload.md`).
