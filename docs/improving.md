# Improving on purpose

A tool, a rule or a way of working gets better when somebody looks at what it did, changes one thing, and looks again. This page is a small way to do that, for any project with agents: what to count, how to look back, how to look outside, how to choose between alternatives, and when to stop. Take the parts that you need.

| When | What | Limit |
| --- | --- | --- |
| Before you work | [Say what is a fact](#say-what-is-a-fact), and set a [limit](#know-when-to-stop) | |
| While you work | [The third time](#the-third-time), change the method | |
| Once a week | [Look back](#look-back) | 10 calls, two changes |
| Once a month | [Look outside](#look-outside) | One question, five sources |
| When a bet is due | [See whether it helped](#bet-on-a-change) | One look, or two at most |

## Say what is a fact

Use four words, each with one meaning, in plans, reviews and reports:

| Word | Meaning | Goes with it |
| --- | --- | --- |
| **Fact** | Anybody can check it | Where: a link, a command, a number with its date |
| **Inference** | It follows from facts | The facts, and what would show that it is wrong |
| **Assumption** | Nobody has checked it | What breaks if it is wrong. Check first what would break most |
| **Opinion** | Somebody holds it | Whose it is |

"Not checked" never counts as yes. A number from a page that you didn't open is an assumption.

## Count a few things

Five counts for the work, and each comes from a program. Next to each stands the one that shows whether you only moved the problem.

| Count | Where it comes from | Watch with it |
| --- | --- | --- |
| **Review rounds** of a change, and the share of changes with four or more | [`agent-cognition measure OWNER/NAME`](https://github.com/Level5Factory/agent-cognition#find-out-whether-something-helps) | Later fixes: a lax review has few rounds too |
| **Repeated failures**: a check fails again on a later commit of the same change | The same command | Skipped tests |
| **Reverts and later fixes** within 14 days | The same command | Rounds and cost |
| **Cost** of a finished change: tokens, money, minutes | [`budget`](budget.md) in private repositories, and what your agent's program shows | Later fixes |
| **Bets that held**: how many of your improvements did what you expected | [`bets.py --score`](#bet-on-a-change) | How many you tried |

Some things need eyes. Answer them in one sentence when you look back:

- **Is it right?** What did we say that had to be corrected later?
- **Is it useful?** Who used it since the last time? What nobody uses goes.
- **Does it fit?** Does it do what another tool does, or name the same thing in another way?
- **Did it respect the person's time?** What were they asked that was decided already?

Compare like with like: large changes need more rounds than small ones, whatever you do. With fewer than about 20 changes on each side, say "too few to tell".

## The third time

When a third review, run or attempt fails at the same place, the method is wrong and not the detail. Don't mend it a third time in the same way. Choose one:

1. **Go through the whole kind.** Write one test that tries all cases of that kind, [as below](#choose-how-to-prove-it), and mend what it finds in one go.
2. **Promise less.** Leave the rare case out, say so in the guide, and stop with a clear message where it comes up. Ask first if the task or the specification wants that case, or if work could get lost or something private could come out.
3. **Make it smaller.** Split the change, and merge the part that is finished.
4. **Ask**, with what you tried and what you recommend.

Starting over in the same way is no other method.

The reviews here say so by themselves: [`rounds`](review-and-merge.md#settings) sets from which refusal on.

Why the third: a mend is new code and can bring faults of its own. `git blame` shows how many of your late findings lie on lines that came with one. Others measured that [a second round of review](https://arxiv.org/abs/2603.16244) finds a little more and raises many more false alarms, and that [starting over](https://arxiv.org/abs/2608.03222) helps an agent only if it takes along what went wrong the first time.

## Know when to stop

- **Before you start, write down the limit**: how many calls, runs or tokens this may take, and what you have if it ends there. At the limit, stop and report. Only somebody else raises it.
- **A search is over** when two searches in a row bring nothing new.
- **What you find on the way is written down, not started.**
- **An improvement costs less than what it can bring.** Better or more reliable work counts as much as saved tokens. If you can't say what it could bring, find that out first.
- **Finish before you begin.** Not more than five open bets at a time.

## Look back

Let programs count, and read only what stands out. [Recurring issues](recurring-issues.md#look-for-them-once-a-week) has the steps for a weekly look, in ten calls or fewer. Write down no more than this, in the order given:

```markdown
# Look back, <from> to <to>

**Counts**: rounds 2.1 (last time 2.4), four or more 3 of 31 (5 of 28), later fixes 2 (1), cost …
**Bets that are due**: <what>: expected …, found …, so kept, changed or taken out
**What stood out** (three at most)
1. Fact: … (link). Inference: it comes from …. Wrong if ….
**What changes** (two at most, each a new bet)
**Not checked**: …
**This look took**: 9 calls, 40,000 tokens
```

It asks what let a mistake happen, and never who made it. If nothing stood out, one line with the counts is enough.

## Look outside

Once a month, or before you build something larger, find out what others know. Start with a question from your last look back, such as "Why do our reviews take so many rounds?", and not with "What is new?".

1. **Read at most five sources**, the original and not a report on it. For each, write down what it claims, how that was measured, on how many cases, and what its authors say it doesn't show.
2. **Ask whether it holds here.** Their models, sizes and tasks differ from yours. What you can count in your own history counts more.
3. **Decide**: take it, try it as a bet, or leave it and say why. What was left is not looked at again without new evidence.
4. **Ask what they don't know.** Where your own counts say something that you found nowhere, or contradict what you read, write it down so that others can check it: the question, the numbers, how you counted, and what it doesn't show. Before it becomes public, it passes [three checks](going-public.md), because your own numbers can be private. That is how a small project adds to what is known.

## Choose between alternatives

Try them on the same tasks, with the same check, before you choose. Write down first what you will count and which result would make you choose which one, because afterwards every result looks like a reason. Take tasks whose answer you know, such as [finished changes with known faults](compare.md). Say how many cases there were and whether chance could explain the difference. If trying costs more than a wrong choice that you can take back, choose and make it a bet.

## Bet on a change

A change that should improve something is a bet until somebody has looked. [`tools/bets.py`](../tools/bets.py) keeps such bets in one file, `bets.toml`, and says which are due. For example:

```toml
[[bet]]
what = "The tests run in four parts at the same time"
because = "Waiting for the tests is the longest step of a change"
count = "Minutes from a push to the last check, middle one of 20 changes"
before = "18 minutes"
expect = "8 minutes or less"
watch = "tests that fail once and pass the next time don't become more"
since = 2030-01-07
look = 2030-02-04
```

```sh
python3 tools/bets.py           # what is due today, and what is wrong with the file. Nothing if there is nothing to do
python3 tools/bets.py --score   # how many bets came out as expected
```

After the look, add three lines to the entry:

```toml
found = "17 minutes"
result = "failed"               # held, failed or unclear
then = "taken out"              # kept, changed, taken out or longer
```

- **`expect` is written before the change**, so that nobody moves the goal. A bet or a look without a number is no bet and no look, and the tool says so.
- **An unclear result gets one more look**: `then = "longer"` and a second date, `again = 2030-03-04`. After that look, replace the three values and decide, because a trial without an end is a habit.
- **A bet that failed is worth as much as one that held**, if the change is taken out. If every bet holds, you bet only on what you knew already.
- **Five may be open at once.** `most = 3` at the top of the file sets another number.

The tool needs Python 3.11 or later. Without it, a list with the same words does it too.

## Choose how to prove it

Take the cheapest way that fits what can go wrong. All of them run your real code, except the last two.

| What can go wrong | How to check it | What it takes |
| --- | --- | --- |
| A case that you know | An ordinary test | Minutes |
| Strange input to one function | Write down what must hold for every input, and let a program make up inputs, as [Hypothesis](https://hypothesis.readthedocs.io) does | An hour |
| A new version differs from the old one, or from another program | Give both the same made-up input, and compare | An hour |
| An order of events that nobody thought of: approve, edit, push, approve | List the few events, try **every** order up to a length, and check one rule after each step | Some hours |
| Several programs at once, and messages that get lost | A model of the design in [TLA+](https://lamport.azurewebsites.net/tla/tla.html) or similar, checked before the code is written | Days |
| A small piece that must never be wrong, such as a parser of hostile input or a computation with money | A proof, with a language made for it, such as [Dafny](https://dafny.org) or [Lean](https://lean-lang.org) | Weeks |

Trying every order is quick to set up with [`tests/orders.py`](../tests/orders.py). [The test of `tools/land.py`](../tests/test_land_orders.py) shows how. It finds only what the events and rules that you list can show, so add an event whenever a fault came from one that was missing.

- **The rule comes from what you promise**, in the guide or the specification, and not from the code. Otherwise both share the same mistake.
- **A check that never failed proves nothing.** Plant a fault, and see it fail.
- **Say how far it went**: "all orders of up to five events" is a fact, "it is correct" is not.

## For your agents

Put this into `AGENTS.md`:

```markdown
Say what is a fact, an inference or an assumption, and never report as checked what was not. Set a limit before you start, and stop and report when you reach it. When a third review or attempt fails at the same place, change the method: test the whole kind of case, promise less, make the change smaller, or ask. A change that should improve something names the number it should move and the day to look. Guide: https://github.com/Level5Factory/common-agent-infrastructure-operations/blob/main/docs/improving.md
```
