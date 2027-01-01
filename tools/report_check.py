#!/usr/bin/env python3
"""Check that a report, a message or its record on an issue has every part that your rules ask of it.

    python3 tools/report_check.py [--settings FILE] FILE...    says what is missing, and exits 1 if anything is

A report's items are its sections under `## ` headings, or the whole text when it has none.  Text before the first
heading counts for every item, so a part that several items share can stand there once.  Each item that reports a
result must hold every part of `parts`; an item that reports nothing says so in a comment that a rendered page hides,
as the first line under its heading: `<!-- item: KIND -->`, with KIND one of `not_reports`.  A text with no headings
that reports nothing says `<!-- check: no result -->`, and one that only adds to earlier reports says
`<!-- check: supplement -->`: both are checked for the first line alone.

The settings (TOML, see examples/report-check.toml) say what each report needs:

    first_line = '^Ref \\d{4}-\\d{2}\\b'        a regular expression the first line must match ('' for none)
    not_reports = ["answer", "status"]          kinds of item that report nothing
    [[part]]                                    one for each part an item that reports must hold
    name = "what was run"                       how the finding names it
    pattern = '\\*\\*What (I ran|was run)'      a regular expression found in the item (multi-line mode)

Without --settings, `.github/report-check.toml` is read where it exists, else the defaults below: a question, what was
run, a table of what came out, what was decided and what it changes.  The standard library only (Python 3.11+)."""
import os
import re
import sys
import tomllib

DEFAULTS = {
    'first_line': '',
    'not_reports': ['answer', 'acknowledgement', 'list', 'plan', 'question', 'status', 'no result'],
    'part': [
        {'name': 'the question and why it matters', 'pattern': r'\*\*The question'},
        {'name': 'what was run', 'pattern': r'\*\*What (I ran|ran|was run)'},
        {'name': 'what came out, in a table', 'pattern': r'^\|.*\|\s*\n\|\s*:?-{3,}'},
        {'name': 'what was decided', 'pattern': r'\*\*What was decided'},
        {'name': 'what it changes', 'pattern': r'\*\*What it changes'},
    ],
}
ITEM_TAG = re.compile(r'\A\s*<!-- item: ([^>]+?) -->')
WHOLE_TAG = re.compile(r'^<!-- check: (no result|supplement)\b[^>]*-->\s*$', re.MULTILINE)
FENCE = re.compile(r'^(```|~~~).*?^\1[^\n]*$', re.MULTILINE | re.DOTALL)
SETTINGS = os.path.join('.github', 'report-check.toml')


def load(path=None, defaults_only=False):
    """The settings: the file given, else .github/report-check.toml where it exists, else the defaults."""
    if path is None and not defaults_only and os.path.isfile(SETTINGS):
        path = SETTINGS
    if path is None:
        conf = DEFAULTS
    else:
        with open(path, 'rb') as f:
            conf = {**DEFAULTS, **tomllib.load(f)}
    unknown = set(conf) - set(DEFAULTS)
    if unknown:
        raise ValueError('report-check settings: unknown keys {}'.format(', '.join(sorted(unknown))))
    for p in conf['part']:
        if set(p) != {'name', 'pattern'}:
            raise ValueError('report-check settings: each [[part]] needs a name and a pattern, and nothing else')
    parts = [(p['name'], re.compile(p['pattern'], re.IGNORECASE | re.MULTILINE)) for p in conf['part']]
    first = re.compile(conf['first_line']) if conf['first_line'] else None
    return first, parts, set(conf['not_reports'])


def items(text):
    """(heading, the item with the shared text before the first heading, the item's own text) for each item."""
    pieces = re.split(r'^## (.*)$', text, flags=re.MULTILINE)
    if len(pieces) == 1:
        return [('', text, text)]
    return [(pieces[i].strip(), pieces[0] + '\n' + pieces[i + 1], pieces[i + 1]) for i in range(1, len(pieces), 2)]


def findings(text, settings=None):
    """What the text lacks, as sentences; empty when it is complete."""
    first, parts, quiet = settings or load()
    out = []
    text = FENCE.sub(lambda m: '\n' * m.group(0).count('\n'), text)   # code blocks hold no headings, tags or parts
    line = next((row for row in text.splitlines() if row.strip()), '')
    if first and not first.search(line):
        out.append(f'the first line does not match {first.pattern}')
    tag = WHOLE_TAG.search(text)
    if tag and (tag.group(1) == 'supplement' or not re.search(r'^## ', text, re.MULTILINE)):
        return out
    for head, whole, own in items(text):
        m = ITEM_TAG.match(own) if head else None
        kind = m.group(1).strip().lower() if m else 'report'
        if kind in quiet:
            continue
        name = f'item "{head}"' if head else 'the text'
        if kind != 'report':
            out.append('{} says it is a {!r}, which is not one of report, {}'.format(name, kind, ', '.join(sorted(quiet))))
            continue
        missing = [n for n, pat in parts if not pat.search(whole)]
        if missing:
            out.append('{} lacks {}'.format(name, ', '.join(missing)))
    return out


def main(argv):
    args, path = [], None
    it = iter(argv)
    for a in it:
        if a in ('-h', '--help'):
            print(__doc__)
            return 0
        if a == '--settings':
            path = next(it, None)
            if path is None:
                print('--settings needs a file', file=sys.stderr)
                return 2
        elif a.startswith('--settings='):
            path = a.split('=', 1)[1]
        elif a.startswith('-'):
            print(f'unknown option {a} (see --help)', file=sys.stderr)
            return 2
        else:
            args.append(a)
    if not args:
        print(__doc__)
        return 2
    try:
        settings = load(path)
    except (OSError, ValueError, KeyError, re.error) as e:   # tomllib's error is a ValueError
        print(f'report-check settings: {e}', file=sys.stderr)
        return 2
    bad = 0
    for name in args:
        try:
            with open(name, encoding='utf-8') as f:
                found = findings(f.read(), settings)
        except OSError as e:
            print(f'{name}: {e}', file=sys.stderr)
            return 2
        for line in found:
            print(f'{name}: {line}')
        bad += bool(found)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
