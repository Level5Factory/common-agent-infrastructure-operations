# Documentation

**To update a wiki, do not read this page.** Run `python3 COMMON/tools/wiki.py due` at the top of the repository, where `COMMON` is the folder with this one. It says whether an update is worth it, and then all that you need to know for it. This page is for the first wiki, and for whoever wants to know how it works.

A repository keeps its own documentation, as Markdown. An agent writes a wiki of the code into one folder, `openwiki/`, and that folder meets three things at once:

| What | What it adds |
| --- | --- |
| [Open Knowledge Format](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md) (OKF) | The format of a page: Markdown with a few fields at the top, such as its type, title, description and sources |
| [OpenWiki](https://github.com/langchain-ai/openwiki) | Plans the pages of the wiki, and remembers the lines of code that each statement rests on. When those lines change, it names the statements to look at again |
| [AI-XF](https://github.com/DavidROliverBA/ai-xf-format/blob/main/SPEC.md), level 2 | A permanent id for each page of the wiki, a name for the whole of it, and links that say how two pages are related |

AI-XF contains all of OKF, and OpenWiki writes OKF. So there is one set of files, and no copy of anything.

[`tools/formats.toml`](../tools/formats.toml) has the version of each. It is the latest one: see [New versions](#new-versions).

## Where things go

| Place | What it holds | Who writes it |
| --- | --- | --- |
| `openwiki/` | How the code works now, starting at `quickstart.md` | An agent, through OpenWiki. Do not edit it by hand |
| `openwiki/INSTRUCTIONS.md` | What the wiki should cover, if you want to say so | You. OpenWiki reads it and leaves it alone |
| `docs/` | What people decide and explain: specifications, plans, guides | You, or an agent that you ask |
| `README.md` | What this is and how to begin, in a public repository [for strangers](public-readme.md) | You, or an agent that you ask |
| `AGENTS.md` | As before | As before |

The wiki links to `docs/` and does not repeat it. What is in `docs/` needs no change. To have it checked too, give it an `index.md` with `okf_version: "0.3"` at the top, and give each page a `type`.

A repository describes only itself. What concerns another one goes there.

## Write the wiki

[`tools/wiki.py`](../tools/wiki.py) runs OpenWiki from inside a coding agent. The agent reads the code and writes the pages itself. It needs Linux or macOS (or WSL), Python 3.11, PyYAML, git and Node.js 22.22 or later, and no key. (Without PyYAML it takes JSON.)

Start on a new branch from your main branch, with nothing else in it. OpenWiki remembers the commit that is checked out, and compares the next update with it. A commit of the branch itself is missing from every new clone after a squash merge, and then the next update asks for a full review of each page. Run everything at the top of the repository. `COMMON` stands for the folder where you have this repository.

1. **Start:** `python3 COMMON/tools/wiki.py begin`. If a run was interrupted, this goes on with it.
2. **Plan.** Read the code first. Then hand in the pages with `wiki.py plan plan.yaml`. Choose them by subject, not by folder, and always include the quickstart. A small repository needs 3 to 6 pages, and one that is almost empty fewer.

   ```yaml
   pages:
     - path: /openwiki/quickstart.md
       title: Quickstart
       purpose: Where to start, and which page answers what
       seedPaths: [README.md]
       relatedPages: [/openwiki/concepts/orders.md]
     - path: /openwiki/concepts/orders.md
       title: Orders
       purpose: How an order moves from placed to shipped
       seedPaths: [src/orders.py]
   ```

3. **Write each page.** `wiki.py next` names it. Write that file, and then hand it in with `wiki.py submit claims.yaml`, until `next` answers `complete`. The claims are the statements in the page that matter and that the code could prove wrong. Each one cites its lines, in one range if that is enough, because OpenWiki notes about 700 characters for each range.

   ```yaml
   claims:
     - statement: An order that is not paid within a day is cancelled.
       evidence:
         - resource: repo://src/orders.py#L40-L58
   ```

   Keep both files outside of the repository, or OpenWiki takes them for source. `-` stands for the standard input.

4. **Finish:** `wiki.py finish`. The first time, it prints the `namespace` of the wiki. Check it now, because it [must not change later](#merging-it).
5. **Say what the wiki is about.** Add a `title`, a `description` and a `license` under `okf_version` in `openwiki/index.md`. They stay when the index is written again.
6. **Check:** `python3 COMMON/actions/check/check.py docs`, after `git add`.
7. **Read it against the code**, with a fresh agent that did not write it. Its whole task is to run `wiki.py proof` and do what that says: it prints what is new in the pages, and the lines that the statements cite. The check looks at the format only, and OpenWiki only at whether the cited lines exist. Such a reading still finds statements that are wrong, misleading or not shown by their lines, after everything else has passed.

A page starts like this. OpenWiki adds `generated`, `verified` and `sources`, and the tool adds the `id`. Never change an id, even if the page moves. If a page has another id than in the last commit, the tool puts the old one back.

```yaml
---
type: concept
title: Orders
description: How an order moves from placed to shipped, and what can stop it.
tags: [orders]
links:
  - rel: depends-on
    to: concepts-payments
---
```

- `type` is one of `guide`, `concept`, `component`, `process` and `reference`. Take another word only where none of these fits.
- `links` is for relations that matter. `rel` is a word from [AI-XF's list](https://github.com/DavidROliverBA/ai-xf-format/blob/main/SPEC.md#62-relationship-vocabulary), such as `depends-on`, `part-of` or `supersedes`. `to` is the id of the other page, which is its path in the wiki with `-` between the words. The text must link to that page too.
- In the text, link to another page by its path from the top of the repository, such as `/openwiki/concepts/orders.md`. OpenWiki makes it a relative link.
- Leave out what the code says better, such as lists of functions.
- Each page needs at least one claim, or OpenWiki refuses it.

OpenWiki's [own instructions for agents](https://github.com/langchain-ai/openwiki/blob/main/integrations/openwiki/SKILL.md) say more about good pages and claims. `openwiki_begin` and the others there are the commands above.

## Levels

Most repositories have one wiki, and can skip this. A large one with parts that are projects of their own can give each part its own wiki, at each level:

```text
openwiki/                 the whole: what the parts are, and how they fit together
research/openwiki/        this part, without the parts below it
research/data/openwiki/   this part
```

A level is there as soon as it has a wiki. No file lists them.

- Put `--level` first in every command: `wiki.py --level research begin`. Without it, you write the wiki of the whole.
- Start with the lowest level and go up. The one above then describes its parts from their finished wikis, and does not read their code again.
- Each level sees its own files, and the `README.md` of the levels right below it. A change in one level leaves the others as they are.
- With `--level`, the tool changes OpenWiki's settings for the length of one command. If a command is killed in the middle, the next one puts them back. In one checkout only one command runs at a time.
- Link up and down on each quickstart, with the full address, because OpenWiki knows only one wiki at a time and would call a relative link broken. The name of another wiki is the `namespace` in its `manifest.ai-xf.yaml`:

  ```yaml
  links:
    - rel: part-of
      to: acme-shop/quickstart
  ```

  ```markdown
  Part of the [shop](https://github.com/acme/shop/blob/main/openwiki/quickstart.md).
  ```

`docs/` can be at each level too.

## Keep the wiki true

Run `wiki.py due` once a week or after a larger change, not after each pull request. It takes a second, needs no model and starts nothing. It answers `Not due` if nothing has changed that the wiki rests on, or if the last update is less than 7 days old and fewer than 10 statements are concerned. `due 3` waits only 3 days, and `due 0` not at all. For the wiki of a level, it is `wiki.py --level research due`, and the commands that it prints name the level too.

If an update is due, it prints the statements whose lines have changed, how these lines have changed, the new files, and three more steps:

1. The agent edits the pages, and writes what it decided about each of these statements into a small file. It opens other code only for what is new.
2. `wiki.py update <file>` hands it all in at once. If something is wrong, it says so and puts back what it has written.
3. A fresh agent runs `wiki.py proof`, as in the last step above. After an update that shows only what is new or rests on changed lines.

To change what a page says although the code is the same, edit it and run `wiki.py update` with a file that holds `{}`, or the corrected statements under `claims`. After the first run there are only updates. `init` would delete the wiki, with its ids and links, so `wiki.py` refuses it.

`begin update`, `plan`, `next` and `submit` work for an update too. For a page that is there already, `submit` then takes the statements that still hold under `confirmedClaimIds`, those that are gone under `retractedClaimIds`, and changed ones under `claims` with their `id`.

## What it costs

No key and no bill. The agent that writes the wiki uses its own plan, and most of what it takes is reading the code once. A repository of about 3,000 lines gets about six pages. An update takes much less: after a large change, `due` prints about a tenth of the differences, and nothing else of the old code has to be read. A check is one short job in GitHub Actions.

In a pull request with a wiki, two lines in three are OpenWiki's own notes, in `openwiki/.claims/` and two more files with a dot. Nobody has to read those. For the [review](review-and-merge.md), give the setting `generated` the value `"*openwiki/.claims/*"`, for this wiki and those of all levels. Or an update of several pages can be too large for it.

Do not use the scheduled workflow that OpenWiki offers. It runs a model of its own with an API key, and in a private repository it uses up Actions minutes. `wiki.py` removes it.

## Merging it

- The first run adds a section about the wiki to `AGENTS.md`, between `<!-- OPENWIKI:START -->` and `<!-- OPENWIKI:END -->`. It touches nothing outside of these marks. A person merges that change, because the file tells agents how to work. If a part of your `AGENTS.md` is copied from elsewhere, keep this section outside of it. The levels below the top add nothing.
- A new wiki has more lines than [review and merge](review-and-merge.md) merges by itself, so a person merges it.
- `manifest.ai-xf.yaml` gives the wiki its `namespace`, which other wikis use to link to it: the owner and the repository, such as `acme-shop`. For a level, each folder follows after two dashes, such as `acme-shop--research--data`. So no level can have the name of another repository, such as `acme/shop-research`. The namespace must never change after the first merge. The tool asks GitHub, through `gh`, what the repository is called now, because a clone can still have an old name. If it says that it could not ask, look yourself.
- The [check action](checks.md) has a kind `docs`. It runs the validators of OKF and AI-XF on every folder that says it has one of these formats. A repository without any passes.

## New versions

Once a week, [a workflow here](../.github/workflows/formats.yml) looks for newer versions. If there is one, it writes a small wiki with it, runs the check, and opens a pull request that says how that went. You get the new versions when you move to a newer commit of this repository. Your repositories need no schedule of their own.

The next update then brings a wiki to the new version.

The version of OpenWiki also fixes what OpenWiki itself is made of: `before` in the file is the moment when that version came out, and npm takes nothing newer.

To look at once, run `python3 tools/formats.py update` and then `python3 tools/formats.py try`.

## Private repositories

Everything stays in the repository, and only the agent that you already use reads the code. OpenWiki reports each run to its makers unless it is told not to. `wiki.py` tells it not to. If you run OpenWiki in another way, set `OPENWIKI_TELEMETRY_DISABLED=1`.

List files that the wiki must not describe in `.openwikiignore`, which is written like `.gitignore`.
