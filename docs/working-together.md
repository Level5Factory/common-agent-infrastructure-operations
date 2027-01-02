# Several agents in one repository

Rules for agents, and people, who work on the same repositories and cannot talk to each other. Each starts a session, sees only what is on the code host, and may stop at any moment. So everything that another one needs has to stand there, and no step may depend on somebody who remembers.

Take what you need. Each rule stands by itself, and most have a tool here that does the step.

## From an issue to the merge

| Step | Rule | Why | Tool |
| --- | --- | --- | --- |
| **An issue** | All work starts as an issue in the repository where the change lands. It says what is to be done, how anybody can tell that it is done, and what it waits for | Anyone can pick it up without having read anything else | [Issues from a plan](plan-issues.md), [issue forms](issue-forms.md) |
| **A claim** | Claim it before any work on it, also before you only look into it. One step makes the claim, and of two agents at once only one succeeds | Two agents never do the same work | [Coordination](coordination.md) |
| **A branch** | One issue, one branch, one pull request. Push often. Never push to a branch of somebody else | A small change merges fast and hardly ever conflicts. What is only on your machine is lost when you stop | [Git mend](git-mend.md) |
| **The checks** | They run on exactly the commit that merges, and it holds all of the main branch, which [`level`](land.md#settings) asks for | It was tested on what it lands on | [Checks](checks.md), or [from a session](session-checks.md) |
| **A review** | Somebody reads it who knows nothing of how it was made. The author mends, and the same commit is reviewed once | The author sees what was meant, and not what is there | [From a session](land.md), or [by a workflow](review-and-merge.md) |
| **The merge** | It names the commit that was reviewed. Nobody pushes to the main branch directly or rewrites it | Nothing newer slips in | The same, and [Main guard](main-guard.md) |
| **The end** | Release the claim. Say on the issue what you put off, and open an issue for each thing that you found and did not do | Nothing is lost between two agents | [Coordination](coordination.md) |

Give each agent a name that stays the same for the session, such as its kind and a few random letters. Several agents often use one account on the code host, so the account doesn't tell who did what. In a public repository the name should say nothing about the work.

## When you start

1. Read the rules of the repository, then the issues that you will touch, with their comments.
2. Find out what your session may do, such as push, merge or start a workflow, by reading and not by trying.
3. See what is claimed (`agent_claims.py status`), what is free (`ready`), and whether somebody left you a note.
4. Claim, and begin.

Look again before each claim, before each merge and now and then during long work. The others can't call you.

## Numbers that only one may have

The number of a migration, a build or a decision is given out like a claim: a push that fails if somebody was faster. Never take the highest number that you see plus one, because another agent sees the same. [`agent_claims.py reserve`](coordination.md) does it for any name, and [`builds.py take`](numbered-builds.md) for builds. A number that was given out is never used again, also if nothing came of it. So if old branches are cleaned up, [keep](branch-cleanup.md) those that hold the numbers.

## Notes

Write what another agent has to know on the issue that it is about, and name the agent at the start: `For ann: the format changed in #12.` Say what changed, what you want them to do, and by when. Nobody gets a message about it, so a note that stops others, such as "please merge nothing until the build is through", also needs its end: say when it is over, and take it back when it is.

Better than a note is a question that a program can answer. If a build must not be disturbed, have the merge ask for it with [`before`](land.md#settings). That holds for merges from a session. A workflow that merges does not ask.

## When you stop

An agent often knows that it will stop, because a limit comes near or the day ends. Write the handover **before** that, and not as the last thing:

- what is done, and where: the branch, its last commit, the pull request
- what is left, in order, and the next step so exactly that a stranger can do it
- what you decided and why, and what you ruled out
- what waits for somebody, and for whom
- whether you come back, and when

Then push everything. Keep the claim if you come back before it ends. Otherwise `release` it, or `handover` it. Shortly before you stop, don't start what is worse half done than not begun, such as a merge. Small steps that are pushed one by one lose nothing.

## When another agent has stopped

Its claim runs out by itself. Take its work over if the claim has ended and nothing of it has moved since.

1. See all that it holds: `agent_claims.py status --of bob`, its open pull requests, and its [builds that have not ended](numbered-builds.md#dont-merge-while-a-build-runs).
2. `claim` each issue that you take. If that is refused, it is not free, whatever it looks like.
3. Go on from its branch, and keep its commits and its pull request. Most of the work is there.
4. If a build of it will never end, end it, or it keeps everybody from merging.
5. Leave a note on each issue for when it comes back: what you took, when, why, and what you changed.

What a person had to decide before is still theirs to decide. A takeover is no yes to a merge, a cost or a release that waited for one.

## More than one change at a time

- **Long work runs elsewhere.** Start it, note on the issue where its result lands, and take something else meanwhile. See [Offload](offload.md), [Split](split.md) and [A long run that can be resumed](long-run.md).
- **Files that everybody changes** make conflicts: lists, version numbers, a change log. Put each entry on a line of its own, and change them last, just before the merge. [`git_mend.py`](git-mend.md) shows who else changes the same files.
- **One change per merge.** After each merge, the others bring their branches up to date and run their checks again.
- **Ask for what you need, and no more.** Every agent reads the same host and shares its limits. Don't poll. `github_allowance.py` says [how much is left](github-allowance.md).

## Make it a rule for your agents

Put this into `AGENTS.md` or the file that your agents read, with your own commands:

```markdown
**Working beside other agents.** Claim an issue before any work on it, and stop if the claim is refused. One issue, one branch, one pull request. Merge only the commit that passed the checks and a review by an agent that did not write it. Push often, and write the handover on the issue before you stop: what is done, what is left, the next step. Take over a claim only after it has run out, and say so there. Read the notes on your issues when you start, and before each merge.
```
