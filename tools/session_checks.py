#!/usr/bin/env python3
"""Run the six kinds of check on a change from your own session: secrets, lint, types, security, build and tests.  It needs no
workflow, and it fails only for what the change brings.

    session_checks.py --commit SHA [--base REF] [--report FILE]
                       on that one commit, in a clean folder of its own, with what the settings install
    session_checks.py [--base REF] [--report FILE]
                       on the files as they are
    session_checks.py --beside
                       fetch the repositories that the tests need, for a run on the files as they are

    --base REF         what the change goes into, fetched before (origin/main).  The commit must hold all of it
    --report FILE      write there what is printed too.  The last line of both is always
                       session-checks: pass|fail head=SHA base=SHA
                       with `+files` behind the first SHA if it ran on the files as they are

The settings are in .github/session-checks.toml, as examples/session-checks.toml shows them.  They are read from the base.  A
kind that they leave out fails.  The exit status is 0 if all six passed, 1 if not, and 2 if the settings cannot be used.  See
docs/session-checks.md.
"""
import argparse
import ast
import collections
import fcntl
import fnmatch
import hashlib
import importlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse

ACTION = os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', 'actions', 'check')
sys.path.insert(0, ACTION)
action = importlib.import_module('check')                       # the versions of the tools are written down there, and only there

SETTINGS = '.github/session-checks.toml'
LISTS = ('install', 'build', 'tests', 'lint', 'types', 'security', 'skipped_files', 'not_passwords', 'not_secrets', 'vouched', 'own')
DEFAULTS = {'text': False, 'skips': 0, 'python': [], 'beside': [], **{key: [] for key in LISTS}}
PYTHON = {'folder': '.', 'paths': ['.'], 'rules': ['E4', 'E7', 'E9', 'F'], 'apart': False}
BESIDE = {'repository': '', 'at': '', 'ref': 'main'}
PINS = {pin.split('==')[0]: pin for kind in action.TOOLS.values() for pin in kind}
HOME = os.path.join(os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache'), 'session-checks')
TOOLS_BIN = PROJECT_BIN = os.path.dirname(os.path.abspath(sys.executable))      # main sets both

# What is known to be text or data.  Any other file is code, or nobody knows, so that a check has to read it
TEXT = ('.md', '.txt', '.rst', '.csv', '.tsv', '.json', '.yml', '.yaml', '.css', '.svg', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico',
        '.pdf', '.gz', '.zip', '.lock')
SETS_TOOLS = ('.toml', '.ini', '.cfg')                          # text as well, but it may change what the tools find
PLAIN = re.compile(r'(.*/)?((LICEN[CS]E|NOTICE|README|AUTHORS)(-[\w.-]+)?|CODEOWNERS|py\.typed|\.(gitignore|gitattributes|gitmodules|editorconfig))')
# In a repository of texts, settings may only be where no program takes them for its own and starts something
HARMLESS = re.compile(r'(\.github/(?!(workflows|actions|hooks)/)|docs/)(?!(.*/)?(\.|action\.ya?ml$|package\.json$))')
WORKFLOW = re.compile(r'\.github/workflows/[^/]+\.ya?ml|(.*/)?action\.ya?ml')
TEST = re.compile(r'(^|/)(tests/|test_[^/]*\.pyi?$|[^/]*_test\.py$|conftest\.py$)')
WAIVER = re.compile(r'#\s*(type:\s*ignore|mypy:)|\bno_type_check')
NAMES_TYPES = (ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign, ast.ClassDef, ast.FunctionDef, ast.Pass)
PASSWORDS = ('B105', 'B106', 'B107')
BANDIT_SAYS = "Possible hardcoded password: '%s'"               # it holds the password, so these words are never passed on
# Under six characters; SOME_TOKEN, the name of a variable; or an address that holds no name, password or question
NO_PASSWORD = re.compile(BANDIT_SAYS % r'(.{0,5}|[A-Z]+(_[A-Z]+)+|https?://[^\s@?#]*)', re.S)
# A variable of the environment that may hold a secret, but not GIT_CONFIG_KEY_0, GIT_ASKPASS, PWD or SSH_AUTH_SOCK
SECRET = re.compile(r'(?!GIT_CONFIG_|\w*ASKPASS$|(OLD)?PWD$)(GITLEAKS.*|.*(TOKEN|SECRET|PASS(WORD|WD|PHRASE|$)|CRED(S|ENTIAL)|WEBHOOK'
                    r'|KEYS?(_|\d|$))|(.*_)?(PASS|PAT|PWD|AUTH)(_?\d+)?$)', re.I)
said: list[str] = []


class Failed(Exception):
    """Why a check did not pass."""


class Unusable(Failed):
    """Why the settings cannot be used."""


def say(text):
    said.append(text)
    print(text, flush=True)


def run(cmd, cwd=None, good=(0,), env=None):
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, errors='replace', env=env)
    if done.returncode not in good:
        told = (done.stdout + done.stderr).strip().splitlines()[-40:]
        raise Failed('%s ended with %d:\n%s' % (shlex.join(cmd[:6]), done.returncode, '\n'.join(told)))
    return done.stdout


def git(*args, cwd=None):
    return run(['git', *args], cwd)


def listed(command, *args, cwd=None):
    return [one for one in git(command, '-z', *args, cwd=cwd).split('\0') if one]


def bare(folder):
    """The environment without its secrets, for programs that run or read the change, with the programs of this folder first."""
    kept = {name: value for name, value in os.environ.items() if not SECRET.match(name)}
    return dict(kept, PATH=folder + os.pathsep + kept.get('PATH', os.defpath), VIRTUAL_ENV=os.path.dirname(folder))


def tool(name, *args, cwd=None, good=(0,)):
    return run([os.path.join(TOOLS_BIN, name), *args], cwd, good, bare(TOOLS_BIN))


def text_of(folder, name):
    with open(os.path.join(folder, name), encoding='utf-8', errors='replace') as f:
        return f.read().splitlines()


def matches(name, patterns):
    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


# ---- settings ------------------------------------------------------------------------------------------------------------
def filled(defaults, given, where):
    """The settings with their defaults.  Refuse what is unknown or of another kind."""
    for key, value in given.items():
        if key not in defaults:
            raise Unusable('%s: there is no setting `%s`.' % (where, key))
        inner = dict if key in ('python', 'beside') else str
        if type(value) is not type(defaults[key]) or isinstance(value, list) and not all(isinstance(one, inner) for one in value):
            raise Unusable('%s: `%s` is of the wrong type.' % (where, key))
    return defaults | given


def settings_from(text, where):
    try:
        found = filled(DEFAULTS, tomllib.loads(text), where)
    except tomllib.TOMLDecodeError as e:
        raise Unusable('%s: %s' % (where, e)) from e
    found['python'] = [filled(PYTHON, one, where) for one in found['python']]
    found['beside'] = [filled(BESIDE, one, where) for one in found['beside']]
    for one in found['beside']:
        if not (re.fullmatch(r'[\w.-]+/[\w.-]+', one['repository']) and re.fullmatch(r'(\.\./)?[\w][\w.-]*(/[\w][\w.-]*)*', one['at'])
                and re.fullmatch(r'\w[\w./-]*', one['ref'])):
            raise Unusable('%s: a [[beside]] needs `repository` as owner/name, and `at` as ../name or a folder in here.' % where)
    if found['skips'] < 0:
        raise Unusable('%s: `skips` is below 0.' % where)
    if found['text'] and any(found[key] for key in ('build', 'tests', 'lint', 'types', 'security', 'python')):
        raise Unusable('%s: `text` has checks of its own, and others are named too. It is one or the other.' % where)
    return found


def settings_for(ref):
    """Those of the base, so that a change cannot loosen its own checks."""
    own = None
    if os.path.isfile(SETTINGS):
        own = settings_from('\n'.join(text_of('.', SETTINGS)), SETTINGS)        # also where the base's count: it is the next one's
    if git('ls-tree', ref, '--', SETTINGS):
        if own is None:
            raise Unusable('The change takes %s away, and missing checks do not pass.' % SETTINGS)
        say('Settings: %s of the base' % SETTINGS)
        return settings_from(git('show', '%s:%s' % (ref, SETTINGS)), SETTINGS + ' of the base')
    if own is None:
        raise Unusable('There is no %s, and missing checks do not pass.' % SETTINGS)
    say('Settings: %s of the change itself, because the base has none. Somebody else should read them.' % SETTINGS)
    return own


# ---- commands ------------------------------------------------------------------------------------------------------------
def commands(settings, kind, change=lambda words: words):
    for command in settings[kind]:
        say('$ ' + command)
        out = run(change(shlex.split(command)), env=bare(PROJECT_BIN)).strip().splitlines()
        if out:
            say(out[-1])


def needed(settings, kind):
    if not settings[kind]:
        raise Failed('%s names no `%s`, and a missing check does not pass.' % (SETTINGS, kind))


def tests(settings):
    """A test that is skipped, or expected to fail, shows nothing: more of them than were agreed do not pass.  They are counted in
    a report that pytest writes, because what it prints may be coloured, cut short or followed by other words."""
    needed(settings, 'tests')
    reports: list[str] = []
    with tempfile.TemporaryDirectory() as t:
        def counted(words):
            if ('-m', 'pytest') in zip(words, words[1:]):
                reports.append(os.path.join(t, '%d.xml' % len(reports)))
                return [*words, '--junitxml=' + reports[-1]]                     # the last one counts
            if any(re.search(r'py\.?test', word) for word in words):
                raise Failed('Write it as `python3 -m pytest`, so that the tests that it skips are counted: %s' % shlex.join(words))
            return words
        commands(settings, 'tests', counted)
        told = ['\n'.join(text_of(t, report)) if os.path.isfile(report) else '' for report in reports]
    left_out, whole = 0, set()
    for one in told:
        counts = re.findall(r'<testsuite [^>]*\bskipped="(\d+)"', one)
        if not counts:
            raise Failed('pytest did not report how many tests it skipped.')
        left_out += sum(map(int, counts))
        whole |= set(re.findall(r'<testcase [^>]*\bname="([^"]*)"[^>]*>\s*<skipped [^>]*message="collection skipped"', one))
    unnamed = sorted(whole - {f.removesuffix('.py').replace('/', '.') for f in settings['skipped_files']})
    if unnamed:                                                                  # each of them counts as one, however many it holds
        raise Failed('pytest skipped every test of %s, and `skipped_files` does not name it.' % ', '.join(unnamed))
    if reports:
        say('%d tests were skipped or expected to fail, and `skips` allows %d.' % (left_out, settings['skips']))
    if left_out > settings['skips']:
        raise Failed('More tests were skipped or expected to fail than agreed.')


# ---- findings in Python, each as (file, rule, message, first line, last line) ---------------------------------------------
def ruff(folder, files, rules):
    out = tool('ruff', 'check', '--no-cache', '--exit-zero', '--ignore-noqa', '--no-force-exclude', '--output-format', 'json',
               *(['--select', ','.join(rules)] if rules else []), '--', *files, cwd=folder)
    return [(os.path.relpath(f['filename'], os.path.realpath(folder)), f['code'] or 'syntax', f['message'], f['location']['row'],
             f['end_location']['row']) for f in json.loads(out)]


def unannotated(read):
    """The lines in functions without annotations.  One in such a function that has some is not one of them."""
    free: set[int] = set()
    for f in ast.walk(read):                                                     # the outer one before those in it
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
            lines = range(f.lineno, (f.end_lineno or f.lineno) + 1)
            typed = f.returns or any(a.annotation for a in ast.walk(f.args) if isinstance(a, ast.arg))
            (free.difference_update if typed else free.update)(lines)
    return free


def unseen(read):
    """The lines where code begins that mypy passes over, because it runs only when nobody checks types: under any condition with
    typing's constant for that, except a plain one that only names types.  The names for Python 2 and 3 do the same."""
    def constant(one, names=('TYPE_CHECKING', 'MYPY')):
        return getattr(one, 'id', getattr(one, 'attr', '')) in names

    def decides(one):
        return (constant(one) or constant(one, ('PY2', 'PY3')) or isinstance(one, ast.UnaryOp) and decides(one.operand)
                or isinstance(one, ast.BoolOp) and any(map(decides, one.values)))

    def hides(one):
        if isinstance(one, ast.BoolOp):
            return decides(one)
        if not isinstance(one, (ast.If, ast.IfExp, ast.While, ast.Assert)) or not decides(one.test):
            return False
        if isinstance(one, ast.If) and constant(one.test):
            return bool(one.orelse) or not all(isinstance(step, NAMES_TYPES) for step in one.body)
        return not (isinstance(one, ast.Assert) and constant(one.test))
    return {one.lineno for one in ast.walk(read) if isinstance(one, (ast.expr, ast.stmt)) and hides(one)}


def mypy(folder, files, _rules=()):
    # 1: it found something.  2: it could not read the files, and has looked at nothing
    out = tool('mypy', '--output', 'json', '--check-untyped-defs', '--ignore-missing-imports', '--explicit-package-bases', '--no-incremental',
               '--cache-dir', os.devnull, '--python-executable', os.path.join(PROJECT_BIN, 'python3'), '--', *files, cwd=folder, good=(0, 1))
    found, trees = [], {}
    for name in files:
        with open(os.path.join(folder, name), 'rb') as source:
            trees[name] = ast.parse(source.read())
    # a test shows such a fault when it runs, and mypy mostly objects to its stand-ins
    spared = {name: unannotated(read) for name, read in trees.items() if TEST.search(name)}
    for f in (json.loads(line) for line in out.splitlines() if line.startswith('{')):
        if f['severity'] == 'error' and f['line'] not in spared.get(f['file'], ()):
            found.append((f['file'], f['code'] or 'error', f['message'], f['line'], f['line']))
    for name, read in trees.items():                                             # mypy cannot read past a waiver, so each one is a finding
        waived = {n for n, line in enumerate(text_of(folder, name), 1) if WAIVER.search(line)} | unseen(read)
        found += [(name, 'waiver', 'it tells mypy to look away', n, n) for n in sorted(waived)]
    return found


def bandit(folder, files, _rules=()):
    # a test makes its passwords up, and runs what it wrote itself: only what is severe counts there
    # -x: without it bandit passes over `.git*` and some more, here also `.github`
    test = [f for f in files if TEST.search(f)]
    code, found = [f for f in files if f not in test], []
    for which, some in (['-ll', '-ii'], code), (['-t', ','.join(PASSWORDS)], code), (['-lll', '-ii'], test):
        if some:
            out = tool('bandit', '-q', *which, '--ignore-nosec', '-x', ':none:', '-f', 'json', *('./' + f for f in some), cwd=folder, good=(0, 1))
            got = json.loads(out[out.index('{'):])
            if got['errors']:
                raise Failed('bandit could not read %s' % got['errors'][0])
            passed_over = {os.path.normpath(f) for f in some} - {os.path.normpath(f) for f in got['metrics']}
            if passed_over:
                raise Failed('bandit did not look at %s' % ', '.join(sorted(passed_over)[:3]))
            found += [f for f in got['results'] if f['test_id'] not in PASSWORDS or not NO_PASSWORD.fullmatch(f['issue_text'])]
    return [(os.path.normpath(f['filename']), f['test_id'], f['issue_text'], min(f['line_range']), max(f['line_range'])) for f in found]


# ---- old and new ---------------------------------------------------------------------------------------------------------
def files_of(tree, part):
    """The Python files of a [[python]], from its folder.  Named one by one, so that no tool leaves one out by itself."""
    folder = os.path.join(tree, part['folder'])
    if not os.path.isdir(folder):
        return []
    names = listed('ls-files', '-c', '-o', '--exclude-standard', '--', *part['paths'], cwd=folder)
    return sorted({f for f in names if f.endswith(('.py', '.pyi')) and os.path.isfile(os.path.join(folder, f))})


def findings(settings, tree, look, only, names):
    """What `look` finds in a tree, as ((file, rule, message, text), line).  `only`: the files to read of a part that stands
    `apart`.  `names`: {a file's name in this tree: its name now}."""
    out = []
    for part in settings['python']:
        files, folder = files_of(tree, part), os.path.join(tree, part['folder'])
        groups = [files] if files else []
        if part['apart']:
            groups = [[f] for f in files if os.path.normpath(os.path.join(part['folder'], f)) in only]
        for group in groups:
            for name, rule, message, first, last in look(folder, group, part['rules']):
                path = os.path.normpath(os.path.join(part['folder'], name))
                lines = tuple(line.strip() for line in text_of(folder, name)[max(first, 1) - 1:last])
                # a message may name another line, which moves too
                out.append(((names.get(path, path), rule, re.sub(r'\b(lines?) \d+', r'\1', message), lines), first))
    return out


def fail_for_new(before, now):
    """`before` gives the findings in the base.  Counted: a second one like an old one is new."""
    try:
        old = before()
    except Failed as e:                                                          # or nobody could ever repair it
        say('The base cannot be read, so everything counts as new: %s' % str(e).splitlines()[0])
        old = []
    left, new = collections.Counter(what for what, _ in old), []
    for what, line in now:
        if left[what]:
            left[what] -= 1
        else:
            new.append((what, line))
    say('%d findings before, %d new' % (len(old), len(new)))
    if new:
        raise Failed('\n'.join('%s:%d: %s %s' % (what[0], line, what[1], 'a password in the code' if what[1] in PASSWORDS else what[2])
                               for what, line in new[:40]))


def no_worse(settings, kind, look, base, touched, renamed):
    """Commands of the repository's own, and no finding in its Python that the base lacks."""
    if not settings['python']:
        needed(settings, kind)
    elif all(f.endswith(TEXT) for f in touched) and not any(
            os.path.islink(os.path.join(part['folder'], f)) for part in settings['python'] for f in files_of('.', part)):
        say('Only text and data changed, so the Python is as it was.')
    else:
        then = {new: old for old, new in renamed.items()}
        words = {BANDIT_SAYS % word for word in settings['not_passwords']}
        now = findings(settings, '.', look, set(touched), {})
        fail_for_new(lambda: findings(settings, base, look, {then.get(f, f) for f in touched}, renamed), [f for f in now if f[0][2] not in words])
    commands(settings, kind)


def zizmor(tree, files, own):
    """What zizmor finds in these workflows and actions, as `findings` gives it.  Neither comments nor settings of the change count."""
    if not files:
        return []
    with tempfile.TemporaryDirectory() as t:
        path = os.path.join(t, 'zizmor.yml')
        with open(path, 'w', encoding='utf-8') as f:
            policies = {**{owner + '/*': 'ref-pin' for owner in own}, '*': 'hash-pin'}
            json.dump({'rules': {'unpinned-uses': {'config': {'policies': policies}}}}, f)
        out = tool('zizmor', '--offline', '--no-ignores', '--config', path, '--strict-collection', '--no-exit-codes', '--format', 'json',
                   *('./' + f for f in files), cwd=tree)
    found = []
    for f in json.loads(out):
        where = next((one for one in f['locations'] if one['symbolic'].get('kind') == 'Primary'), f['locations'][0])
        name = os.path.normpath(where['symbolic']['key']['Local']['verbatim_path'])
        lines = tuple(line.strip() for line in where['concrete']['feature'].splitlines())
        found.append(((name, f['ident'], f['desc'], lines), where['concrete']['location']['start_point']['row'] + 1))
    return found


def workflows(settings, base, touched, renamed):
    now = [f for f in touched if WORKFLOW.fullmatch(f) and os.path.isfile(f)]
    if now:
        then = {new: old for old, new in renamed.items()}
        old = [f for f in (then.get(f, f) for f in now) if os.path.isfile(os.path.join(base, f))]
        say('Workflows and actions:')
        fail_for_new(lambda: [((renamed.get(what[0], what[0]), *what[1:]), line) for what, line in zizmor(base, old, settings['own'])],
                     zizmor('.', now, settings['own']))


def first_line(path):
    with open(path, 'rb') as f:
        return f.readline(200).decode('utf-8', 'replace')


def every_file_is_read(settings, touched):
    """No changed file that may be code goes by without a check that reads it."""
    known = {os.path.normpath(os.path.join(part['folder'], f)) for part in settings['python'] for f in files_of('.', part)}
    unread = []
    for f in touched:
        if not os.path.isfile(f) or f in known or matches(f, settings['vouched']):
            continue
        start = first_line(f)
        if f.endswith(('.sh', '.bash')) or re.match(r'#!.*\b(ba|da)?sh\b', start):
            run(['bash', '-n', f])
        elif start.startswith('#!') or not f.endswith(TEXT + SETS_TOOLS) and not PLAIN.fullmatch(f):
            unread.append(f)
    if unread:
        raise Failed('No check reads these files, and neither [[python]] nor `vouched` names them: %s' % ', '.join(unread[:20]))


# ---- a repository of texts -----------------------------------------------------------------------------------------------
def tracked():
    """(mode, path) of every file."""
    return [(one.split()[0], one.split('\t', 1)[1]) for one in listed('ls-files', '-s')]


def nothing_runs(settings):
    found = [f for mode, f in tracked() if not matches(f, settings['vouched']) and (
        mode != '100644' or first_line(f).startswith('#!') or f.endswith(('.json', '.yml', '.yaml', *SETS_TOOLS)) and not HARMLESS.match(f)
        or not f.endswith(TEXT + SETS_TOOLS) and not PLAIN.fullmatch(f))]
    if found:
        raise Failed('The settings say `text`, but these may run or start something: %s' % ', '.join(found[:20]))


def files_are_read():
    """Every JSON, TOML and YAML file can be read, as the action of this repository has it."""
    run([os.path.join(TOOLS_BIN, 'python3'), os.path.join(ACTION, 'check.py'), 'build'],
        env={name: value for name, value in bare(TOOLS_BIN).items() if not name.startswith('CHECK_')})


NOT_TEXT = (r'(?ms)^[ >]*(?:(?:[-*+]|\d+[.)]) +)*(```+|~~~+)[^`\n]*\n.*?(?:^[ >]*\1|\Z)',               # a block of code
            r'(?s)(?<!`)(`+)(?!`)(?:(?!\n[ >]*(?:\n|(?:[-*+]|\d+[.)]) )).)*?(?<!`)\1(?!`)',             # code in a line, up to the end of its
            r'(?s)<!--.*?-->')                                                                          # paragraph or item
LINKS = re.compile(r'(?<!\\)(?:\\\\)*\]\(\s*(?:<([^>\n]*)>|((?:[^()\s]|\([^()\s]*\))+))'                # [a](b)
                   r'|^ {0,3}\[(?!\^)[^\]\n]+\]:\s*(?:<([^>\n]*)>|(\S+))[ \t]*(?:"[^"\n]*"|\'[^\'\n]*\'|\([^)\n]*\))?[ \t]*$'       # [a]: b
                   r'|(?i:<(?:a|img)\s[^>]*?(?:href|src)=["\']([^"\']*)["\'])', re.M)


def links_lead_somewhere():
    """A link of a Markdown file to a file of this repository.  One that leaves the repository is the code host's."""
    bad = []
    for _, f in tracked():
        if f.endswith('.md'):
            text = '\n'.join(text_of('.', f))
            for code in NOT_TEXT:
                text = re.sub(code, '', text)
            for to in dict.fromkeys(''.join(groups) for groups in LINKS.findall(text)):
                path = urllib.parse.unquote(re.split('[#?]', to)[0])
                where = os.path.normpath(path[1:] if path.startswith('/') else os.path.join(os.path.dirname(f), path))
                if path and not re.match(r'[a-z][a-z0-9+.-]*:|//', to, re.I) and not where.startswith('..') and not os.path.exists(where):
                    bad.append('%s: %s' % (f, to))
    if bad:
        raise Failed('These links lead to no file:\n' + '\n'.join(bad))


# ---- secrets -------------------------------------------------------------------------------------------------------------
def leaks(found):
    """What gitleaks finds in these (path, blob), as (file, rule, a hash of the secret, line).  Without a blob it is the file as it
    is now.  The secret itself is never kept."""
    with tempfile.TemporaryDirectory() as t:
        copy, report = os.path.join(t, 'files'), os.path.join(t, 'report.json')
        os.mkdir(copy)
        for n, (path, blob) in enumerate(sorted(found)):
            to = os.path.join(copy, str(n), path)                                # with its path, which some rules read
            os.makedirs(os.path.dirname(to))
            if blob:
                with open(to, 'wb') as out:
                    subprocess.run(['git', 'cat-file', 'blob', blob], stdout=out, check=True)
            else:
                shutil.copyfile(path, to)
        # a change cannot wave its own secret through: neither its settings nor its comments are read
        tool('gitleaks', 'dir', copy, '--no-banner', '-l', 'error', '--exit-code', '0', '--ignore-gitleaks-allow',
             '--gitleaks-ignore-path', t, '--report-format', 'json', '--report-path', report, cwd=t)
        with open(report, encoding='utf-8') as f:
            got = json.load(f) or []
    return sorted((os.path.relpath(f['File'], copy).partition(os.sep)[2], f['RuleID'], hashlib.sha256(f['Secret'].encode()).hexdigest(),
                   f['StartLine']) for f in got)


def secrets(settings, ref, renamed):
    """In the files as any commit since the base leaves them: one that a later commit undoes is out all the same."""
    commits = git('rev-list', ref + '..HEAD').split()
    after = {(f, '') for f in listed('diff', '--name-only', '--no-renames', '--diff-filter=d', 'HEAD') + untracked()
             if os.path.isfile(f) and not os.path.islink(f)}
    for one in commits:
        parts = listed('diff-tree', '-r', '-m', '--root', '--no-renames', '--no-commit-id', '--diff-filter=d', one)
        after |= {(path, meta.split()[3]) for meta, path in zip(parts[::2], parts[1::2]) if meta.split()[1] != '160000'}
    paths = {path for path, _ in after} | set(renamed)
    before = {(line.split('\t', 1)[1], line.split()[2]) for line in listed('ls-tree', '-r', ref) if line.split()[1] == 'blob'}
    old = leaks({one for one in before if one[0] in paths})
    known = {f[:3] for f in old} | {(renamed.get(f[0], f[0]), *f[1:3]) for f in old}
    new = [f for f in leaks(after) if f[:3] not in known and not matches('%s:%s' % f[:2], settings['not_secrets'])]
    say('%d files in %d commits, %d new secrets' % (len(after), len(commits), len(new)))
    if new:
        raise Failed('\n'.join('%s:%d: %s' % (f[0], f[3], f[1]) for f in new))


# ---- the folders and the tools -------------------------------------------------------------------------------------------
def untracked():
    return [f for f in listed('ls-files', '--others', '--exclude-standard') if not f.endswith('/')]


def worktree(path, commit):
    """That commit in a folder of its own, without the files that LFS keeps elsewhere and without running a hook."""
    off = [word for one in ('core.hooksPath=' + os.devnull, 'filter.lfs.smudge=', 'filter.lfs.process=', 'filter.lfs.required=false')
           for word in ('-c', one)]
    git(*off, 'worktree', 'add', '-q', '--detach', path, commit)


def environment(folder):
    run([sys.executable, '-m', 'venv', folder])
    return os.path.join(folder, 'bin')


def pip(folder, *wanted):
    run([os.path.join(folder, 'python3'), '-m', 'pip', 'install', '-q', '--disable-pip-version-check', *wanted], env=bare(folder))


def tools():
    """A folder with the tools, kept for the next time and never touched by the code of a change."""
    pins = [PINS[name] for name in ('ruff', 'mypy', 'bandit', 'zizmor', 'PyYAML')]
    folder = os.path.join(HOME, hashlib.sha256(json.dumps([sys.version, sys.executable, pins, action.GITLEAKS]).encode()).hexdigest()[:16])
    os.makedirs(HOME, exist_ok=True)
    with open(folder + '.lock', 'w', encoding='utf-8') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)                                         # another run may be making it now
        if not os.path.exists(os.path.join(folder, 'ready')):
            shutil.rmtree(folder, ignore_errors=True)                            # one that was left half made
            pip(environment(folder), *pins)
            with tempfile.TemporaryDirectory() as t:
                action.gitleaks(t)
                shutil.move(os.path.join(t, 'gitleaks'), os.path.join(folder, 'bin', 'gitleaks'))
            with open(os.path.join(folder, 'ready'), 'w', encoding='utf-8'):
                pass
    return os.path.join(folder, 'bin')


def project(folder, settings):
    """A new folder with pytest and what the settings install, for the commands of this run alone."""
    made = environment(folder)
    pip(made, PINS['pytest'])
    if settings['install']:                                                      # by itself, so that it may bring another pytest
        pip(made, *(word for one in settings['install'] for word in shlex.split(one)))
    return made


def fetch_beside(settings):
    """A submodule at the commit that it is pinned to, any other at its `ref`, from where this repository's own origin is."""
    for one in settings['beside']:
        name, at = one['repository'], one['at']
        pinned = [] if at.startswith('..') else git('ls-files', '-s', '--', at).split()
        ref = pinned[1] if pinned[:1] == ['160000'] else one['ref']
        address = re.sub(r'[^/:]+/[^/:]+/?$', '', git('remote', 'get-url', 'origin').strip()) + name + '.git'
        if os.path.isdir(at) and os.listdir(at):
            raise Failed('%s is there already, and what it holds is its owner\'s to change.' % at)
        git('init', '-q', at)
        env = dict(os.environ, GIT_LFS_SKIP_SMUDGE='1', GIT_TERMINAL_PROMPT='0')
        try:
            run(['git', 'fetch', '-q', '--depth', '1', address, ref], at, env=env)
        except Failed as e:                                                      # the address may hold a token
            raise Failed('%s could not be read at %s. May this session read it?\n%s' % (name, ref, str(e).replace(address, name))) from None
        run(['git', 'checkout', '-q', '--detach', 'FETCH_HEAD'], at, env=env)
        say('%s at %s: %s' % (name, at, git('rev-parse', 'HEAD', cwd=at).strip()))


def show_beside(settings, base):
    """Let the base see the repositories beside this one too, or mypy would know more on one side."""
    for one in settings['beside']:
        if not os.path.isdir(one['at']) or not set(os.listdir(one['at'])) - {'.git'}:
            raise Failed('%s is not at %s: fetch it with --beside.' % (one['repository'], one['at']))
        there = os.path.normpath(os.path.join(base, one['at']))
        try:
            os.makedirs(there, exist_ok=True)
        except (FileExistsError, NotADirectoryError):                            # the base holds a file there
            continue
        if not os.listdir(there):                                                # else it holds files of its own there
            os.rmdir(there)
            os.symlink(os.path.abspath(one['at']), there)


# ---- all of them ---------------------------------------------------------------------------------------------------------
def all_here(ref):
    """Raise Failed unless HEAD holds all of the base, and every commit between them is in this clone."""
    if subprocess.run(['git', 'merge-base', '--is-ancestor', ref, 'HEAD'], capture_output=True).returncode:
        raise Failed('The commit does not hold all of the base, or this clone lacks commits between them. Bring the branch up to date, '
                     'or fetch them (git fetch --unshallow).')
    cut = git('rev-parse', '--git-path', 'shallow').strip()
    if os.path.isfile(cut) and set(text_of('.', cut)) & set(git('rev-list', ref + '..HEAD').split()):
        raise Failed('This clone lacks commits since the base: git fetch --unshallow.')


def six(settings, ref, base):
    """Run every kind, also after one has failed, and return those that did.  Those that only read the files come first."""
    touched = sorted({*listed('diff', '--name-only', '--no-renames', ref), *untracked()})
    moved = listed('diff', '--name-status', '-M', '--diff-filter=R', ref)
    renamed = dict(zip(moved[1::3], moved[2::3]))
    setting = [f for f in touched if f.endswith(SETS_TOOLS)]
    if setting:
        say('Somebody should read these, because they may hold settings of the checks: %s' % ', '.join(setting))

    def reads(kind, look):
        return lambda: no_worse(settings, kind, look, base, touched, renamed)
    kinds = {'secrets': [lambda: secrets(settings, ref, renamed)],
             'lint': [lambda: every_file_is_read(settings, touched), reads('lint', ruff)],
             'types': [reads('types', mypy)],
             'security': [lambda: workflows(settings, base, touched, renamed), reads('security', bandit)],
             'build': [lambda: needed(settings, 'build'), lambda: commands(settings, 'build')],
             'tests': [lambda: tests(settings)]}
    if settings['text']:
        runs = [lambda: nothing_runs(settings)]
        kinds.update(lint=runs, types=runs, security=[*runs, kinds['security'][0]], build=[files_are_read], tests=[links_lead_somewhere])
    failed = []
    for kind, steps in kinds.items():
        say('--- ' + kind)
        why = []
        for step in steps:
            try:
                step()
            except (Failed, OSError, ValueError, LookupError, TypeError, SyntaxError, subprocess.CalledProcessError) as e:
                # what was not understood does not pass either
                why.append(str(e) if isinstance(e, Failed) else '%s: %s' % (type(e).__name__, e))
        for one in why:
            say(one)
        say('%s: %s' % (kind, 'FAILED' if why else 'passed'))
        failed += [kind] * bool(why)
    return failed


def check(ref, settings):
    """Check what is in this folder against the base."""
    global TOOLS_BIN, PROJECT_BIN
    all_here(ref)
    top = git('rev-parse', '--show-toplevel').strip()
    with tempfile.TemporaryDirectory() as t:
        base = os.path.join(t, 'base', os.path.basename(top))                    # so that `../name` of it is in there too
        worktree(base, ref)
        try:
            show_beside(settings, base)
            TOOLS_BIN = tools()
            if not settings['text']:
                PROJECT_BIN = project(os.path.join(t, 'project'), settings)
            failed = six(settings, ref, base)
        finally:
            subprocess.run(['git', 'worktree', 'remove', '--force', base], capture_output=True)
    say('--- ' + ('did not pass: ' + ', '.join(failed) if failed else 'all six passed'))
    return failed


def check_commit(commit, ref):
    """The same for one commit, away from the files of this clone."""
    home = os.getcwd()
    address = run(['git', 'remote', 'get-url', 'origin'], good=(0, 2)).strip() or home
    name = os.path.basename(address.rstrip('/')).removesuffix('.git')            # a clone may have another name
    with tempfile.TemporaryDirectory() as t:
        there = os.path.join(t, name)
        worktree(there, commit)
        try:
            os.chdir(there)
            settings = settings_for(ref)
            fetch_beside(settings)
            return check(ref, settings)
        finally:
            os.chdir(home)
            subprocess.run(['git', 'worktree', 'remove', '--force', there], capture_output=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    parser.add_argument('--commit')
    parser.add_argument('--base', default='origin/main')
    parser.add_argument('--report')
    parser.add_argument('--beside', action='store_true')
    given = parser.parse_args(argv)
    if given.beside and (given.commit or given.report):
        parser.error('--beside goes with --base alone')
    report = given.report and os.path.abspath(given.report)
    del said[:]
    status, head, base = 1, 'unknown', 'unknown'
    try:
        os.chdir(git('rev-parse', '--show-toplevel').strip())
        head, base = (git('rev-parse', '--verify', '-q', '--end-of-options', one + '^{commit}').strip()
                      for one in (given.commit or 'HEAD', given.base))
        if given.beside:
            fetch_beside(settings_for(base))
            return 0
        status = int(bool(check_commit(head, base) if given.commit else check(base, settings_for(base))))
    except (Failed, OSError, ValueError, subprocess.CalledProcessError, SystemExit) as e:  # the action's own functions end with the last one
        say(str(e))
        status = 2 if isinstance(e, Unusable) else 1
        if given.beside:
            return status
    say('session-checks: %s head=%s%s base=%s' % ('fail' if status else 'pass', head, '' if given.commit else '+files', base))
    if report:
        with open(report, 'w', encoding='utf-8') as out:
            out.write('\n'.join(said) + '\n')
    return status


if __name__ == '__main__':
    sys.exit(main())
