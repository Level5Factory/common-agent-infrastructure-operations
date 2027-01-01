#!/usr/bin/env python3
"""Check that a repository borrows no code under a licence that is not permissive.

    python3 tools/licences.py [ROOT] [--table FILE]    says what breaks the rule, and exits 1 if anything does

ROOT is the repository's top folder (the current folder when left out); FILE is the table of licences, from ROOT
(`.github/licences.toml` when left out: see examples/licences.toml).  Only the files Git tracks are read, and the
repository's submodules are left out: each is checked in its own repository.  There are three checks.

  1. Dependencies.  Every package that a `pyproject.toml` (its dependencies, its optional dependencies and its build
     requirements) or a `requirements*.txt` names has a line in the table, and its licence is one of the permissive
     licences the table lists.  A package of the repository itself is left out.  Where the line has a `versions` key
     (a version specifier, such as `==2.4.0`: the versions the licence was read for), the requirement must allow no
     version outside it, and neither may the version that is installed where the check runs, of a package the
     repository declares or imports.  So an upgrade starts as a change of that line, made with the new version's
     licence read at its source.
  2. Imports.  Every module that a Python file imports is the standard library's, the repository's own (a file or a
     folder of that name in the repository), one the table names as the owner's own, or a module of a package with a
     permissive line in the table.
  3. Notices.  No code file carries the notice of a licence that is not permissive: the GNU licences (GPL, AGPL,
     LGPL), the Mozilla, Eclipse and Common Development and Distribution licences, the Server Side Public License,
     the Business Source License, the Commons Clause, the Elastic License, or a non-commercial Creative Commons
     licence.

A new dependency gets its line in the table first, with the licence its own source states.  The standard library
only; Python 3.11 or later (tomllib)."""
import ast
import importlib.metadata
import os
import re
import subprocess
import sys
import tomllib

TABLE = os.path.join('.github', 'licences.toml')
CODE = ('.py', '.pyi', '.pyx', '.js', '.mjs', '.ts', '.c', '.h', '.cc', '.cpp', '.hpp', '.rs', '.go', '.java', '.sh',
        '.r', '.jl')
# Notices of licences that are not permissive.  Each pattern is split so that this file does not carry the notice.
NOTICES = [re.compile(p, re.I) for p in (
    r'GNU\s+(Affero\s+|Lesser\s+|Library\s+)?General\s+' + r'Public\s+License',
    r'SPDX-License-Identifier:\s*\(?\s*(A|L)?' + r'GPL',
    r'Mozilla\s+Public\s+' + r'License',
    r'Eclipse\s+Public\s+' + r'License',
    r'Common\s+Development\s+and\s+Distribution\s+' + r'License',
    r'Server\s+Side\s+Public\s+' + r'License',
    r'Business\s+Source\s+' + r'License',
    r'Commons\s+' + r'Clause',
    r'Elastic\s+' + r'License',
    r'Creative\s+Commons\s+Attribution[-\s]+(\w+[-\s]+)*Non' + r'Commercial',
)]
ME = {'licences.py', 'test_licences.py'}          # this check and its tests name the notices on purpose


def norm(name):
    """A package's name as PyPI compares it (PEP 503)."""
    return re.sub(r'[-_.]+', '-', name).lower()


def load_table(path):
    with open(path, 'rb') as f:
        t = tomllib.load(f)
    allowed = set(t['permissive'])
    packages = {norm(k): v for k, v in t.get('package', {}).items()}
    own = {norm(x) for x in t.get('own', {}).get('packages', [])}
    own_modules = set(t.get('own', {}).get('modules', []))
    return allowed, packages, own, own_modules


def git_files(root):
    r = subprocess.run(['git', '-C', root, 'ls-files', '-z'], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit('git ls-files failed in %s: %s' % (root, r.stderr.strip()))
    files = [f for f in r.stdout.split('\0') if f]
    subs = []
    gm = os.path.join(root, '.gitmodules')
    if os.path.exists(gm):
        with open(gm, encoding='utf-8') as f:
            subs = re.findall(r'^\s*path\s*=\s*(\S+)', f.read(), re.M)
    return [f for f in files if not any(f == s or f.startswith(s.rstrip('/') + '/') for s in subs)
            and os.path.isfile(os.path.join(root, f))]


def requirement(spec):
    """(package, version specifier) of a requirement, such as ('numpy', '>=2.4,<3') for `numpy[extra]>=2.4,<3;
    python_version>="3.11"`; (None, '') for a line that names no package."""
    spec = spec.strip().rstrip('\\').strip()
    if not spec or spec.startswith(('-', '#')):
        return None, ''
    if '://' in spec:                   # `name @ url`: the package is named, its version is whatever the url holds
        m = re.match(r'([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*@', spec)
        return (norm(m.group(1)), '') if m else (None, '')
    m = re.match(r'[A-Za-z0-9][A-Za-z0-9._-]*', spec)
    if not m:
        return None, ''
    rest = re.split(r'\s--', spec[m.end():].split(';')[0])[0]
    rest = re.sub(r'^\s*\[[^\]]*\]', '', rest).strip()
    if rest.startswith('(') and rest.endswith(')'):
        rest = rest[1:-1].strip()
    return norm(m.group(0)), rest


def requirement_name(spec):
    return requirement(spec)[0]


# Versions, as PEP 440 writes and orders them.  Enough of it for a licence line: no dependency is taken for it.
VERSION_RE = re.compile(
    r'v?(?:(\d+)!)?(\d+(?:\.\d+)*)'
    r'(?:[-_.]?(alpha|beta|preview|pre|rc|a|b|c)[-_.]?(\d*))?'
    r'(?:-(\d+)|[-_.]?(?:post|rev|r)[-_.]?(\d*))?'
    r'(?:[-_.]?dev[-_.]?(\d*))?'
    r'(?:\+[a-z0-9]+(?:[-_.][a-z0-9]+)*)?')
SPEC_RE = re.compile(r'(===|==|~=|!=|<=|>=|<|>)\s*(\S+)')
PRE = {'alpha': 'a', 'beta': 'b', 'c': 'rc', 'pre': 'rc', 'preview': 'rc'}
LOW, HIGH = (0,), (2,)                  # below and above every value of a part of the key


def version_key(text, with_release=False):
    """A version as a key that sorts as PEP 440 orders versions: 2.4.dev1 < 2.4rc1 < 2.4 = 2.4.0 < 2.4.post1. A
    local label (`+cpu`) is left out, as `==` leaves it out. None when the text is not a version."""
    m = VERSION_RE.fullmatch(text.strip().lower())
    if not m:
        return None
    epoch, rel, pre, pre_n, post_a, post_b, dev = m.groups()
    numbers = tuple(int(x) for x in rel.split('.'))
    release = numbers
    while len(release) > 1 and release[-1] == 0:
        release = release[:-1]
    post = post_a if post_a is not None else post_b
    if pre is not None:
        pre_key = (1, PRE.get(pre, pre), int(pre_n or 0))
    else:
        pre_key = LOW if (post is None and dev is not None) else HIGH
    key = (int(epoch or 0), release, pre_key, LOW if post is None else (1, int(post or 0)),
           HIGH if dev is None else (1, int(dev or 0)))
    return (key, numbers) if with_release else key


def first_of(epoch, numbers):
    """The key below every version whose release starts with these numbers: that of its `.dev0`."""
    return version_key('%d!%s.dev0' % (epoch, '.'.join(str(n) for n in numbers)))


def version_range(spec):
    """What a specifier allows (`==2.4.0`, `>=2.4,<3`, `~=2.4.1`, `==2.4.*`, `!=2.4.3`, joined by commas), as
    (low, low included, high, high included, the versions left out); None for a bound that is not set, and an empty
    specifier allows every version. ValueError for a specifier that cannot be read. A pre-release is ordered as PEP
    440 orders it; that `<3` also leaves out the pre-releases of 3 is not modelled."""
    lo = hi = None
    lo_in = hi_in = True
    left_out = set()
    for part in (x.strip() for x in spec.split(',')):
        if not part:
            continue
        m = SPEC_RE.fullmatch(part)
        if not m:
            raise ValueError('"%s" is not a version specifier' % part)
        op, text = m.groups()
        star = text.endswith('.*')
        parsed = version_key(text[:-2] if star else text, with_release=True)
        if parsed is None or (star and (op != '==' or parsed[0][2:] != (HIGH, LOW, HIGH))):
            raise ValueError('"%s" is not a version specifier this check reads' % part)
        key, numbers = parsed
        low = high = None
        if star or op == '~=':
            prefix = numbers if star else numbers[:-1]
            if not prefix:
                raise ValueError('"%s" needs two numbers at least' % part)
            low = (first_of(key[0], prefix), True) if star else (key, True)
            high = (first_of(key[0], prefix[:-1] + (prefix[-1] + 1,)), False)
        elif op in ('==', '==='):
            low = high = (key, True)
        elif op == '!=':
            left_out.add(key)
        elif op in ('>=', '>'):
            low = (key, op == '>=')
        else:
            high = (key, op == '<=')
        if low and (lo is None or low[0] > lo or (low[0] == lo and not low[1])):
            lo, lo_in = low
        if high and (hi is None or high[0] < hi or (high[0] == hi and not high[1])):
            hi, hi_in = high
    return lo, lo_in, hi, hi_in, frozenset(left_out)


def in_range(key, rng):
    lo, lo_in, hi, hi_in, left_out = rng
    if lo is not None and (key < lo or (key == lo and not lo_in)):
        return False
    if hi is not None and (key > hi or (key == hi and not hi_in)):
        return False
    return key not in left_out


def within(inner, outer):
    """Whether every version that the first range allows is one that the second allows."""
    lo, lo_in, hi, hi_in, left_out = inner
    if lo is not None and hi is not None and (lo > hi or (lo == hi and not (lo_in and hi_in))):
        return True                     # the first allows nothing
    olo, olo_in, ohi, ohi_in, oleft = outer
    if olo is not None and (lo is None or lo < olo or (lo == olo and lo_in and not olo_in)):
        return False
    if ohi is not None and (hi is None or hi > ohi or (hi == ohi and hi_in and not ohi_in)):
        return False
    return all(x in left_out or not in_range(x, (lo, lo_in, hi, hi_in, ())) for x in oleft)


def installed_version(name):
    """The version of the package that is installed where the check runs; None when it is not installed."""
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def declared(root, files):
    """(package, file, version specifier) for every dependency a pyproject.toml or requirements*.txt names, and the
    names of the repository's own packages."""
    out, own = [], set()
    for f in files:
        base = os.path.basename(f)
        p = os.path.join(root, f)
        if base == 'pyproject.toml':
            with open(p, 'rb') as fh:
                d = tomllib.load(fh)
            proj = d.get('project', {})
            if proj.get('name'):
                own.add(norm(proj['name']))
            specs = list(proj.get('dependencies', []))
            for v in proj.get('optional-dependencies', {}).values():
                specs += v
            specs += d.get('build-system', {}).get('requires', [])
            for s in specs:
                n, spec = requirement(s)
                if n:
                    out.append((n, f, spec))
        elif re.fullmatch(r'requirements[^/]*\.txt', base):
            with open(p, encoding='utf-8') as fh:
                for line in fh:
                    n, spec = requirement(line.split('#')[0])
                    if n:
                        out.append((n, f, spec))
    return out, own


def imported(root, files):
    """(module, file) for every top-level module a Python file imports, other than relative imports. The file is
    parsed; one that does not parse is read line by line."""
    out = []
    pat = re.compile(r'^[ \t]*(?:from[ \t]+([A-Za-z_]\w*)[\w.]*[ \t]+import\b|import[ \t]+([^\n#;]+))', re.M)
    for f in files:
        if not f.endswith(('.py', '.pyi')):
            continue
        with open(os.path.join(root, f), encoding='utf-8', errors='replace') as fh:
            src = fh.read()
        try:
            tree = ast.parse(src)
        except (SyntaxError, ValueError):
            tree = None
        if tree is not None:
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    out += [(a.name.split('.')[0], f) for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    out.append((node.module.split('.')[0], f))
            continue
        for m in pat.finditer(src):
            if m.group(1):
                out.append((m.group(1), f))
            else:
                for part in m.group(2).split(','):
                    name = part.strip().split(' as ')[0].strip().split('.')[0]
                    if re.fullmatch(r'[A-Za-z_]\w*', name or ''):
                        out.append((name, f))
    return out


def findings(root='.', table=None, installed=installed_version):
    """What breaks the rule in the repository at root, as sentences; empty when nothing does. `installed` gives the
    installed version of a package, or None."""
    name = table or TABLE
    path = name if os.path.isabs(name) else os.path.join(root, name)
    if not os.path.isfile(path):
        return ['%s: no table of licences (copy examples/licences.toml there, or give --table)' % name]
    allowed, packages, own_pk, own_mod = load_table(path)
    files = git_files(root)
    out = []
    ranges = {}                         # the versions each line was read for, where it says
    for name, line in sorted(packages.items()):
        if 'versions' in line:
            try:
                ranges[name] = version_range(str(line['versions']))
            except ValueError as e:
                out.append('the table: the versions of %s cannot be read: %s' % (name, e))
    used = set()                        # the packages with a line that the repository declares or imports
    deps, own = declared(root, files)
    own |= own_pk
    for name, f, spec in sorted(set(deps)):
        if name in own:
            continue
        line = packages.get(name)
        if line is None:
            out.append('%s: the dependency %s has no line in the table (add it with the licence its source states)'
                       % (f, name))
            continue
        used.add(name)
        if line['licence'] not in allowed:
            out.append('%s: the dependency %s is under %s, which is not permissive' % (f, name, line['licence']))
        elif name in ranges:
            try:
                asked = version_range(spec)
            except ValueError as e:
                out.append('%s: the requirement %s%s cannot be held against the versions of its line in the table: '
                           '%s' % (f, name, spec, e))
                continue
            if not within(asked, ranges[name]):
                out.append('%s: the requirement %s allows a version outside %s, the versions that the table read '
                           'the licence of %s for (narrow the requirement, or read the other version\'s licence at its '
                           'source and widen the line)' % (f, (name + spec) if spec else name + ' (any version)',
                                                           line['versions'], name))
    local = set()
    for f in files:
        parts = f.split('/')
        for i, part in enumerate(parts):
            local.add(part[:-3] if (i == len(parts) - 1 and part.endswith('.py')) else part)
    by_module = {}
    for name, line in packages.items():
        for mod in line.get('modules', [name.replace('-', '_')]):
            by_module[mod] = (name, line)
    std = set(sys.stdlib_module_names) | {'__future__', '__main__'}
    for mod, f in sorted(set(imported(root, files))):
        if mod in std or mod in local or mod in own_mod:
            continue
        hit = by_module.get(mod)
        if hit is None:
            out.append('%s: imports %s, which is neither the standard library\'s, nor in the repository, nor a module '
                       'of a package in the table' % (f, mod))
            continue
        used.add(hit[0])
        if hit[1]['licence'] not in allowed:
            out.append('%s: imports %s, of %s, which is under %s and not permissive' % (f, mod, hit[0], hit[1]['licence']))
    for name in sorted(used & set(ranges)):
        have = installed(name)
        key = version_key(have) if have is not None else None
        if have is not None and (key is None or not in_range(key, ranges[name])):
            out.append('installed: %s %s is outside %s, the versions that the table read the licence of %s for '
                       '(install a version the line names, or read this version\'s licence at its source and widen '
                       'the line)' % (name, have, packages[name]['versions'], name))
    for f in files:
        if not f.lower().endswith(CODE) or os.path.basename(f) in ME:
            continue
        with open(os.path.join(root, f), encoding='utf-8', errors='replace') as fh:
            src = fh.read()
        for p in NOTICES:
            m = p.search(src)
            if m:
                out.append('%s: carries the notice "%s" of a licence that is not permissive' % (f, ' '.join(m.group(0).split())))
                break
    return out


def main(argv):
    args = list(argv)
    if '-h' in args or '--help' in args:
        print(__doc__)
        return 0
    args = [x for a in args for x in (a.split('=', 1) if a.startswith('--table=') else [a])]
    table = None
    if '--table' in args:
        i = args.index('--table')
        if i + 1 >= len(args):
            print('--table needs a file', file=sys.stderr)
            return 2
        table = args[i + 1]
        del args[i:i + 2]
    root = args[0] if args else '.'
    found = findings(root, table)
    for line in found:
        print(line)
    print('licences: %s' % ('%d finding(s)' % len(found) if found else 'every dependency, import and code file keeps the rule'))
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
