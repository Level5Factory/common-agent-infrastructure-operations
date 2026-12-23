#!/usr/bin/env python3
"""Run one kind of check, or all of them, on the files that git tracks: build, types, tests, lint, secrets, security, docs
or copies.

    check.py KIND          or `all`, for every kind one after the other

    CHECK_SKIP       patterns of files to leave out, one on each line
    CHECK_INSTALL    what types and tests need besides their own tool, as pip takes it, one on each line

A kind that finds none of its files passes and says so, with one exception: code without a test fails `tests`.  The exit
status is 1 if a check failed.  The tools are installed at the versions below.
"""
import fnmatch
import hashlib
import json
import os
import platform
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
import tomllib

TOOLS = {'build': ['PyYAML==6.0.3'], 'types': ['mypy==2.5.0'], 'tests': ['pytest==9.1.1'],
         'lint': ['ruff==0.17.8', 'actionlint-py==1.7.12.25'], 'secrets': [], 'security': ['bandit==1.9.4', 'zizmor==1.33.1'],
         'docs': ['PyYAML==6.0.3'], 'copies': []}
GITLEAKS = '8.30.1'
GITLEAKS_FILES = {  # of that release, by machine, each with its SHA-256
    ('Linux', 'x86_64'): ('linux_x64', '551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb'),
    ('Linux', 'aarch64'): ('linux_arm64', 'e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080')}
SHARED = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../tools/')
# The validators that the makers of the two formats publish, at a commit, with the SHA-256 of each
FORMATS = SHARED + 'formats.toml'
MANIFEST = 'manifest.ai-xf.yaml'
CODE = ('.py', '.sh', '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx', '.go', '.rs', '.java', '.kt', '.rb', '.c', '.cc', '.cpp', '.cs', '.swift')
PYTHON = [sys.executable, '-m']


def lines(name):
    return [line.strip() for line in os.environ.get(name, '').splitlines() if line.strip()]


def tracked(skip):
    names = subprocess.run(['git', 'ls-files', '-z'], check=True, capture_output=True, text=True).stdout.split('\0')
    return [n for n in names if os.path.isfile(n) and not os.path.islink(n) and not any(fnmatch.fnmatchcase(n, p) for p in skip)]


def ending(files, *ends):
    return [f for f in files if f.endswith(ends)]


def workflows(files):
    return [f for f in files if re.fullmatch(r'\.github/workflows/[^/]+\.ya?ml', f)]


def parse(path):
    """Raise ValueError or SyntaxError if the file cannot be read as what its name says."""
    with open(path, 'rb') as f:
        data = f.read()
    if path.endswith('.py'):
        compile(data, path, 'exec', dont_inherit=True)
    elif path.endswith('.json'):
        json.loads(data)
    elif path.endswith('.toml'):
        tomllib.loads(data.decode())
    else:
        import yaml
        try:
            list(yaml.compose_all(data))
        except yaml.YAMLError as e:
            raise ValueError(e) from e


def build(files):
    """Every file can be read as what it is, and a Python project becomes a package."""
    broken = 0
    for path in ending(files, '.py', '.json', '.toml', '.yml', '.yaml'):
        try:
            parse(path)
        except (ValueError, SyntaxError) as e:
            broken += 1
            print('%s: %s' % (path, e))
    if broken:
        sys.exit('%d files are broken.' % broken)
    if 'pyproject.toml' in files:
        with open('pyproject.toml', 'rb') as f:
            if 'build-system' in tomllib.load(f):
                return [[*PYTHON, 'pip', 'wheel', '-q', '--no-deps', '-w', tempfile.mkdtemp(), '.']]
    return []


def types(files):
    python = ending(files, '.py')
    return [[*PYTHON, 'mypy', '--ignore-missing-imports', '--explicit-package-bases', *python]] if python else []


def tests(files):
    if [f for f in files if re.fullmatch(r'(test_.*|.*_test)\.py', os.path.basename(f))]:
        return [[*PYTHON, 'pytest', '-q']]
    code = ending(files, *CODE)
    if code:
        sys.exit('There is code but no test, for example for %s.' % code[0])
    return []


def lint(files):
    python, flows, own = ending(files, '.py'), workflows(files), ''
    for name in ('ruff.toml', '.ruff.toml', 'pyproject.toml'):
        if name in files:
            with open(name, encoding='utf-8') as f:
                own += f.read()
    rules = [] if re.search(r'(?m)^\s*(extend-)?select\s*=', own) else ['--select', 'E4,E7,E9,F']  # its own rules come first
    return ([[*PYTHON, 'ruff', 'check', *rules, *python]] if python else []) + (
        [['actionlint', '-shellcheck=', '-pyflakes=', *flows]] if flows else [])


def gitleaks(folder):
    """Put gitleaks into the folder: from its release, or built from its source where there is no file for this machine.
    Building it takes most of a minute."""
    name, digest = GITLEAKS_FILES.get((platform.system(), platform.machine()), ('', ''))
    if not name:
        subprocess.run(['env', 'GOBIN=' + folder, 'go', 'install', 'github.com/zricethezav/gitleaks/v8@v' + GITLEAKS], check=True)
        return
    path = os.path.join(folder, 'gitleaks.tar.gz')
    subprocess.run(['curl', '-sSfL', '--retry', '3', '-o', path, 'https://github.com/gitleaks/gitleaks/releases/download/v%s/gitleaks_%s_%s.tar.gz'
                    % (GITLEAKS, GITLEAKS, name)], check=True)
    with open(path, 'rb') as f:
        if hashlib.sha256(f.read()).hexdigest() != digest:
            sys.exit('The downloaded gitleaks is not the file that is expected, so it does not run.')
    with tarfile.open(path) as t:
        t.extract('gitleaks', folder, filter='data')


def secrets(files):
    """In every commit that led here, and in the files as they are.  Not in other branches, or one of them holds up all the others."""
    if subprocess.run(['git', 'rev-parse', '--is-shallow-repository'], capture_output=True, text=True).stdout.strip() != 'false':
        sys.exit('Older commits are missing here, and they may hold secrets. Give actions/checkout `fetch-depth: 0`.')
    folder = tempfile.mkdtemp()
    gitleaks(folder)
    tool = os.path.join(folder, 'gitleaks')
    return [[tool, 'git', '--log-opts=HEAD', '--no-banner', '--redact', '.'], [tool, 'dir', '--no-banner', '--redact', '.']]


def own_branches():
    """Settings for zizmor under which a workflow may call another repository of the same owner by branch or tag, and must name
    everybody else's by commit.  Nothing where the repository has settings of its own."""
    owner = os.environ.get('GITHUB_REPOSITORY_OWNER')
    if not owner or any(os.path.isfile(folder + name) for folder in ('', '.github/') for name in ('zizmor.yml', 'zizmor.yaml')):
        return []
    path = os.path.join(tempfile.mkdtemp(), 'zizmor.yml')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'rules': {'unpinned-uses': {'config': {'policies': {owner + '/*': 'ref-pin', '*': 'hash-pin'}}}}}, f)
    return ['--config', path]


def security(files):
    python = ending(files, '.py')
    flows = workflows(files) + [f for f in files if os.path.basename(f) in ('action.yml', 'action.yaml')]
    return ([[*PYTHON, 'bandit', '-q', '-ll', *python]] if python else []) + (
        [['zizmor', '--offline', '--min-severity', 'medium', *own_branches(), *flows]] if flows else [])


def fetch(name):
    """Download the validator of a format, and refuse one that is not the file whose SHA-256 was written down."""
    with open(FORMATS, 'rb') as f:
        entry = tomllib.load(f)[name]
    path = entry['validator']
    target = os.path.join(tempfile.mkdtemp(), os.path.basename(path))
    subprocess.run(['curl', '-fsSL', '--retry', '3', '-o', target, 'https://raw.githubusercontent.com/' + path], check=True)
    with open(target, 'rb') as f:
        if hashlib.sha256(f.read()).hexdigest() != entry['sha256']:
            sys.exit('%s is not the file that was expected.' % path)
    return target


def is_okf(path):
    """Whether an index.md says that its folder is a bundle in the Open Knowledge Format."""
    with open(path, encoding='utf-8', errors='replace') as f:
        block = re.match(r'---\n(.*?)^---$', f.read(), re.S | re.M)
    return bool(block and re.search(r'(?m)^okf_version\s*:', block.group(1)))


def level(manifest):
    """The level of AI-XF that a bundle claims for itself."""
    import yaml
    with open(manifest, encoding='utf-8') as f:
        try:
            claims = yaml.safe_load(f)
        except yaml.YAMLError as e:
            sys.exit('%s: %s' % (manifest, e))
    claimed = claims.get('conformance', 2) if isinstance(claims, dict) else None
    if claimed not in (0, 1, 2, 3):
        sys.exit('%s: conformance is 0, 1, 2 or 3.' % manifest)
    return str(claimed)


def docs(files):
    """Each folder of documentation keeps to the format that it says it has."""
    okf = [os.path.dirname(f) or '.' for f in files if os.path.basename(f) == 'index.md' and is_okf(f)]
    ai_xf = [f for f in files if os.path.basename(f) == MANIFEST]
    okf += [folder for folder in (os.path.dirname(f) or '.' for f in ai_xf) if folder not in okf]
    commands = []
    if okf:
        tool = fetch('okf')
        commands += [[sys.executable, tool, folder] for folder in okf]
    if ai_xf:
        tool = fetch('ai-xf')
        commands += [[sys.executable, tool, os.path.dirname(f) or '.', '--level', level(f)] for f in ai_xf]
    return commands


def copies(files):
    """Files shared with other repositories are as in their source."""
    return [[sys.executable, SHARED + 'copies.py', 'check']] if 'copies.toml' in files else []


# Those that only read the files come first.  The others can run code from the repository, which could change what comes after.
KINDS = {f.__name__: f for f in (secrets, security, lint, docs, copies, build, types, tests)}


def every_kind():
    """Run each kind as a process of its own, also after one has failed, and say which did."""
    failed = []
    for kind in KINDS:
        print('::group::' + kind, flush=True)
        if subprocess.run([sys.executable, os.path.abspath(__file__), kind]).returncode:
            failed.append(kind)
        print('::endgroup::', flush=True)
    if failed:
        sys.exit('::error title=Checks::These kinds failed: %s.' % ', '.join(failed))
    print('All kinds passed: %s.' % ', '.join(KINDS))
    sys.exit(0)


def main():
    kind = sys.argv[1]
    if kind == 'all':
        every_kind()
    if kind not in KINDS:
        sys.exit('The kind is `all` or one of %s.' % ', '.join(KINDS))
    wanted = TOOLS[kind] + ([part for line in lines('CHECK_INSTALL') for part in shlex.split(line)] if kind in ('types', 'tests') else [])
    if wanted:
        subprocess.run([*PYTHON, 'pip', 'install', '-q', '--disable-pip-version-check', *wanted], check=True)
    files = tracked(lines('CHECK_SKIP'))
    commands = KINDS[kind](files)
    if not commands and kind != 'build':
        print('There is nothing here for this check.')
    failed = [c for c in commands if subprocess.run(c).returncode]
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
