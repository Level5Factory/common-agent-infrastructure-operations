# A README for strangers

Somebody who finds your repository by a search or a link knows nothing of you, your other projects or your words, and decides by the first lines whether to stay. This page is for the `README.md` of a repository that anybody may use.

## What it answers, in this order

1. **What is it, and for whom?** One or two sentences in everyday words. Say what it does for the reader, and not how it is built.
2. **When do I need it?** The problem in the words of somebody who has it. Say also when something else fits better.
3. **Can I use it today?** Whether it is finished, early or only planned, and what it needs: system, versions, accounts, keys, and what costs money.
4. **How do I try it?** The shortest way to a first result, to copy and paste, with what it prints. The best first try needs no account and changes nothing.
5. **Where is the rest?** Links to the guides, each with what it is for.
6. **Where do I ask, report or help?** Links to the issues and to the security policy, and how to propose a change.
7. **May I use it?** The licence.

## An outline to copy

````markdown
# Name

What it does, and for whom, in one or two sentences.

**State:** early, and usable. It needs Python 3.11 or later, and no account.

## When it helps

- You have this problem, and it does that about it.
- For that other case, use something else.

## Try it

```sh
the-command --that works
```

It prints:

```text
what the reader will see
```

## Guides

| Read | To |
| --- | --- |
| [Set it up](docs/set-up.md) | use it in your own project |

## Questions, problems and ideas

[Open an issue](../../issues/new/choose). Report a security problem [in private](../../security/policy). To change something, open a pull request: [AGENTS.md](AGENTS.md) has the rules, for people too.

## Licence

MIT, see [LICENSE](LICENSE).
````

## What goes elsewhere

- **Rules for whoever works on it**, such as how a change is reviewed: `AGENTS.md` or `CONTRIBUTING.md`.
- **Every setting and every special case**: `docs/`. The README shows the usual case.
- **Your own words.** Names of stages, roles, tools and other repositories mean nothing to a stranger. Explain one where it first appears, or use a common word.
- **How it came about**: who asked for it, what was decided when, and which plan it belongs to.

**How you run it goes into no public file at all**: what you spend or have left, which accounts and subscriptions you have, who may do what, a key that is not set yet, a gap that is still open. Tell readers what the project needs from them, and not how you manage yours. [Three checks](going-public.md) before each push look for such things.

## If there is little or nothing yet

An empty public repository leaves visitors guessing. Say in three lines what it will be, what works today and what to use until then. Or keep it private until the first part works.

If it is public but made for your own repositories, say so at the top, and link to what others should use.

## The other texts that strangers see

- **Description and topics**, at the top right of the page. Searches and lists show the description, often before the README. Set both in one go: `gh repo edit --description "What it does, for whom" --add-topic one-topic`. The [audit](audit.md) names the repositories that have no description.
- **The issue forms**: see [Issue forms for everybody](issue-forms.md).
- **Your organization's page**, `profile/README.md` in its `.github` repository. It lists what is ready to use first, and says the same about each repository as that one does itself.

## Try it on a stranger

You can't unlearn what you know, so ask somebody who doesn't know it. A new agent with a small model will do. Give it this text first, then the README, and nothing else:

```text
Answer from this page alone, in one line each. Write "not said" where the page doesn't say it.
1. What is it, and what does it do for me?
2. Who is it for, and who should use something else?
3. Can I use it today, what does it need, and what does it cost?
4. Which commands do I run first, and what will I see?
5. Where do I ask a question?
Then list every word or name that the page uses without explaining it and that only insiders would know.
```

Mend what comes back wrong or as "not said". Do this after a larger change, not after each one.
