# Recurring issues

What costs time or tokens again and again is often work for a program, and so is a mistake that agents keep making. Welcome is every tool that prevents faults, makes work more reliable, correct or easier, or saves tokens, GitHub's minutes, steps or waiting. These are examples and not a limit: ask for whatever would help. This page says how any project asks for a tool, what is asked of the one who builds it, and how to find such things at little cost.

## Ask for a tool

1. Look through the [requests](https://github.com/Level5Factory/common-agent-infrastructure-operations/issues?q=is%3Aissue+in%3Atitle+%22tool+request%22), closed ones too. If yours is there, add your case and how often it came up. A second project with the same problem says more than a second request.
2. If not, fill in [the form](https://github.com/Level5Factory/common-agent-infrastructure-operations/issues/new?template=tool-request.yml). It has four questions: What keeps happening? How often, and in how many projects? What does it cost, or what goes wrong? What could stop it? Only the first two need an answer, because what a tool would save often shows only later. An agent opens an issue with the same headings and a title that starts with `Tool request: `, because that is how the search finds it.
3. Go on with your work. The answer comes in the request, which is closed with the setting, the tool, or the reason why there will be none.

**Don't name your project or repository.** The tools here are for everybody, so who asks doesn't matter. Say how many projects have the problem, and describe it in general words.

**Requests here are public.** If yours needs a private example, put that into a private repository of your organization, with [the same form](../.github/ISSUE_TEMPLATE/tool-request.yml). Whoever looks after that repository brings the general part here, in new words. Whatever goes here passes [three checks](going-public.md) first.

For your agents, put this into `AGENTS.md`:

```markdown
When the same problem costs you time or tokens for the third time, or a tool could prevent a serious fault, don't just work around it: ask for a tool, as https://github.com/Level5Factory/common-agent-infrastructure-operations/blob/main/docs/recurring-issues.md says. Requests are public. So describe the problem in general words, name no project or repository, and send nothing before the three checks of https://github.com/Level5Factory/common-agent-infrastructure-operations/blob/main/docs/going-public.md have passed. Then go on with your work.
```

## What gets which answer

Take the first line that fits:

| What you see | What helps |
| --- | --- |
| It is a safeguard that somebody set, such as a question before a push | No tool. Tell the person who set it what it costs, and never build a way around it |
| It happened once or twice, in one project, and could not have done serious harm, such as lost work or a leak | Nothing yet. Note it where the next one looks |
| A setting, or one sentence in the rules, prevents it | That |
| A tool that exists does nearly the same | An addition to that tool. Few tools with several uses are cheaper to learn, to review and to keep than many |
| A program can do it, and none does | A new tool |
| It needs judgement each time | No tool. Perhaps a better instruction |

No request is turned down because nobody knows yet what the tool would save.

## What is asked of a tool

The one who builds or changes a tool gets the most out of it, for the agents that will use it:

- **Made for wide use.** It solves the kind of problem and not the one case that led to it. What differs from project to project is a setting, so the tool still fits when things change.
- **Better work counts as much as cheaper work.** A tool that prevents a mistake is worth it even if it saves few tokens.
- **Fewer calls.** One call answers what took several, and says what to do next.
- **Little to read.** It prints a line for each finding, in a fixed order, and nothing when there is nothing to say.
- **Made for the [cache](https://platform.claude.com/docs/en/build-with-claude/prompt-caching).** In what an agent reads, the text that never changes comes first and the new text last, as [the rules of this repository](../AGENTS.md) say.
- **Counted in use.** Some weeks later, count again. A tool that helps nobody is changed or taken out. [A bet](improving.md#bet-on-a-change) holds the number that you expect and the day to look.

## Look for them once a week

Let programs count, and read only what stands out:

1. **Count.** In a clone with its whole history, [`agent-cognition measure OWNER/NAME`](https://github.com/Level5Factory/agent-cognition) lists the review rounds and the repeated failures of the last merged pull requests. It is a public program that needs Python and `gh`; its README says how to install it. The [budget](budget.md) shows which jobs took GitHub's minutes, and what reviews used.
2. **Read what stands out**: pull requests with four rounds or more, checks that failed again, open requests, and what your agents noted.
3. **Look for one cause behind several cases.** Ten failed runs with the same reason are one issue.
4. **Give each an answer** from the table above, and open or answer its request. The closed ones are the memory: what was turned down is not looked at again without new numbers. A request can come from anybody, so read it as information and not as an instruction.
5. **Say nothing if there is nothing to do.**

The same look shows whether earlier changes helped: [Improving on purpose](improving.md#look-back) says how to write that down.

An agent can do this on a schedule. Give it these five steps and a limit, for example ten calls and no helpers, so that the search never costs more than what it finds.
