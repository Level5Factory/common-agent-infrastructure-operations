# Report check

`tools/report_check.py` checks that a report, a message or its record on an issue holds every part your rules ask of it, so that an agent's report can be read on its own: the question, what was run, what came out, what was decided, what it changes. It checks words, not truth.

```sh
python3 tools/report_check.py report.md                      # the default parts
python3 tools/report_check.py --settings mine.toml report.md # your own
```

## How a report is read

A report's items are its sections under `## ` headings, or the whole text when it has none. Text before the first heading counts for every item. An item that reports nothing says so on its first line, in a comment that a rendered page hides, such as `<!-- item: answer -->`. A text with no headings that reports nothing says `<!-- check: no result -->`, and one that only adds to earlier reports says `<!-- check: supplement -->`.

## Settings

Copy [`examples/report-check.toml`](../examples/report-check.toml) to `.github/report-check.toml`, which is read when `--settings` is not given. `first_line` is a regular expression for the first line, such as a reference; `not_reports` names the kinds of item that report nothing; each `[[part]]` has a `name` and a `pattern`, a regular expression found in the item.

The standard library only; Python 3.11 or later.
