# Coordination

`agent_claims.py` lets agents and people share the issues of one repository when they cannot talk to each other. It needs no server, only a git remote that they can all push to. It is one file, [`coordination/agent_claims.py`](../coordination/agent_claims.py): copy it into your project, or stay in your project and call the one in a clone of this repository, such as `python3 ../agent-tools/coordination/agent_claims.py`. Here it was copied:

```sh
export CLAIMS_AGENT=ann
python3 agent_claims.py claim 12          # exactly one agent can hold issue 12
python3 agent_claims.py release 12
```

| Command | What it does |
| --- | --- |
| `claim 12` | Takes issue 12 for 8 hours. Refused if somebody holds it. |
| `renew 12` | Keeps it for another 8 hours from now |
| `handover 12 --to bob` | Passes it to bob |
| `release 12` | Gives it back |
| `status` | Lists who holds what |
| `status --of ann` | Lists what ann holds, for example to take it over. A claim that cannot be read is listed too, because it may be hers |
| `status 12` | Shows the history of issue 12 |
| `reserve migration 0042` | Takes a number or name that must be used only once |
| `ready` | Lists the open issues nobody holds and that wait for nothing |

Say who you are with `CLAIMS_AGENT` or `--as`. `--hours` changes the time, and `--note` leaves a message for the next reader. `status` and `ready` take `--json`.

A command exits with 0 when it worked, 3 when somebody else holds the issue, and 1 for any other fault. On 3, pick another issue. On 1, nothing is known about the claim, so do not start work.

## An agent's loop

1. `ready`, and pick an issue.
2. `claim` it. On 3, go back to step 1.
3. Work on a branch of your own. `renew` before the time runs out.
4. Merge, then `release`, or `handover` with a note on what is left.

An agent that stops without a word loses its claim when the time runs out, and anybody may then take it over. The computers' clocks must roughly agree. [Several agents in one repository](working-together.md) says how to take over the work of an agent that has stopped.

## Order between issues

`ready` leaves out an issue that waits for another open one. Write that in the issue as a line that begins with "Needs", "Depends on" or "Blocked by", or as a section with such a heading:

```markdown
## Needs

- #7
- #9
```

## How it works

A claim is the branch `held/issue-12`. Each step is an empty commit on it, whose message holds the state. Git refuses a push when the branch is not where the sender last saw it, so when two agents claim at once, exactly one succeeds. A reservation is the branch `used/migration/0042`, which can be made only once.

With the settings in [`examples/branch-cleanup.toml`](../examples/branch-cleanup.toml), [branch clean-up](branch-cleanup.md) deletes a claim when its issue closes, and an old reservation after 30 days. Keep reservations whose names must never return with `keep = ["used/*"]`.

## Fit it to your project

These are read from the environment. All agents of a project must use the same.

| Setting | Unless set | Meaning |
| --- | --- | --- |
| `CLAIMS_ISSUE_BRANCH` | `held/issue-{number}` | The branch of a claim |
| `CLAIMS_RESERVE_BRANCH` | `used/{kind}/{id}` | The branch of a reservation |
| `CLAIMS_WAITS` | `needs, depends on, blocked by` | The words that say an issue waits for another, in any language, apart by commas |

## Keep it private for a public project

Claims are visible to everybody who can read the remote. To keep them out of a public repository, set these in the agents' environment, not in a file there:

- `CLAIMS_REMOTE`: the address of a private repository
- `CLAIMS_PREFIX`: a word for this project, ending in `/`, so that several can share the private repository
