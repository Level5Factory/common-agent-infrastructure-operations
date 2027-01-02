#!/usr/bin/env python3
"""Versions and releases for a repository that holds one or more parts, each versioned on its own.

Each part is a release line, listed in `.github/release-lines.toml` with the files it owns, its version and its changelog
(see docs/release.md).  The rule behind it: the default branch holds only finished work, so a pull request that changes a
line also raises that line's version, and the release is prepared when it merges.  A person publishes it, unless
`publish_at_once` in the settings names who started the run.  Nobody pushes a tag by hand.

    release.py check <base>          on a pull request: does it leave every line ready to release?  Changes nothing.
    release.py publish [--dry-run]   on the default branch: prepare every release that is due, tagged <line>/v<x.y.z> unless
                                     the settings say otherwise

Python 3.11 or later and git; gh to publish.
"""
import argparse
import dataclasses
import functools
import glob
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', '..', 'hosts'))
import hosting  # noqa: E402

VERSION_RE = re.compile(r'([0-9]+)\.([0-9]+)\.([0-9]+)'
                        r'(-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*|(?:(?:a|b|rc)[0-9]+)?(?:\.dev[0-9]+)?)'    # a pre-release, as SemVer or as Python writes it
                        r'(?:\+[0-9A-Za-z.-]+)?')                                 # build metadata: ignored
TAG_RE = re.compile(r'[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)*')
PYTHON = r'^__version__\s*=\s*[\'"]([^\'"]+)[\'"]'
REQUIRED = {'tag': str, 'title': str, 'paths': list, 'version': str, 'changelog': str}
OPTIONAL = {'version_pattern': str, 'same_version': list, 'package_version': str, 'requires': list, 'unversioned': list,
            'setup': str, 'check': str, 'prepare': str, 'assets': list, 'archive': str, 'package': str, 'extra': dict}
TOP = {'line': list, 'guarded': list, 'allowed': list, 'hooks': dict, 'tag_format': str, 'changelog_heading': str,
       'publish_at_once': list}
HOOKS = ('check', 'publish')
TOLD = {'RELEASE_ACTION': os.path.dirname(os.path.realpath(__file__))}     # what every command from the settings finds in its environment


class Failed(Exception):
    pass


def git(*args, check=True):
    r = subprocess.run(['git', *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise Failed('git %s: %s' % (args[0], r.stderr.strip()))
    return r


def shell(cmd, what, env=None):
    """Run a command from the settings; its output, or Failed with the end of it."""
    r = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                       env={**os.environ, **TOLD, **(env or {})})  # nosec B602: to run the command that a settings file gives is the point
    if r.returncode != 0:
        raise Failed('%s failed (%s):\n%s' % (what, cmd, r.stdout.strip()[-3000:]))
    return r.stdout.strip()


# ---- settings ---------------------------------------------------------------------------------------------------------
def typed(table, kinds, where):
    for k, v in table.items():
        if k not in kinds:
            raise Failed('%s: unknown key %r' % (where, k))
        if not isinstance(v, kinds[k]) or (k in ('paths', 'requires', 'unversioned', 'assets', 'guarded', 'allowed', 'publish_at_once')
                                           and not all(isinstance(s, str) for s in v)):
            raise Failed('%s: %s has a value of the wrong kind' % (where, k))
        if k == 'same_version':
            for place in v:
                if not isinstance(place, dict) or set(place) != {'file', 'pattern'} or not isinstance(place['file'], str):
                    raise Failed('%s: write each place in same_version as { file = "...", pattern = "..." }' % where)
                compiled(place['pattern'], where)
        if k == 'version_pattern':
            compiled(v, where)


def from_root(places, where):
    """Paths from the settings, as git writes them.  `./` becomes the empty path, which holds everything."""
    for p in places:
        if p in ('', '.', '..') or p.startswith(('/', '../')):
            raise Failed('%s: write %r from the root of the repository, such as "src/", and the root itself as "./"' % (where, p))
    return [p.removeprefix('./') for p in places]


def compiled(pattern, where):
    """A pattern from the settings, which finds a version as its one group."""
    try:
        found = re.compile(pattern, re.M)
    except (re.error, TypeError) as e:
        raise Failed('%s: %r is not a pattern: %s' % (where, pattern, e))
    if found.groups != 1:
        raise Failed('%s: %r must have one group, around the version' % (where, pattern))
    return found


def settings(path):
    """The settings, checked, with the lines in an order that releases what a line requires before the line."""
    try:
        with open(path, 'rb') as f:
            conf = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise Failed('%s: %s' % (path, e))
    typed(conf, TOP, path)
    conf['guarded'] = from_root(conf.get('guarded', []), path)
    for h in conf.get('hooks', {}):
        if h not in HOOKS:
            raise Failed('%s: unknown hook %r' % (path, h))
    lines = {}
    for ln in conf.get('line', []):
        where = '%s, line %r' % (path, ln.get('tag', '?'))
        for k in REQUIRED:
            if k not in ln:
                raise Failed('%s: %s is missing' % (where, k))
        typed(ln, {**REQUIRED, **OPTIONAL}, where)
        ln.update({k: from_root(ln[k], where) for k in ('paths', 'unversioned') if k in ln})
        if not TAG_RE.fullmatch(ln['tag']) or any(re.match(r'v\d', part) for part in ln['tag'].split('/')):
            raise Failed('%s: write the tag in small letters without spaces, such as "library" or "tools/cli", and keep versions out of it' % where)
        if ln['tag'] in lines:
            raise Failed('%s: listed twice' % where)
        lines[ln['tag']] = ln
    if not lines:
        raise Failed('%s: no [[line]]' % path)
    form, heading = conf.get('tag_format', '{line}/v{version}'), conf.get('changelog_heading', '## {version}')
    if form.count('{version}') != 1 or (len(lines) > 1 and '{line}' not in form):
        raise Failed('%s: tag_format must hold {version} once, and {line} when there are several lines' % path)
    if heading.count('{version}') != 1 or not heading.split('{version}')[0].strip():
        raise Failed('%s: changelog_heading must hold {version} once, after a mark such as ##' % path)
    for ln in lines.values():
        ln['form'], ln['heading'] = form, heading
        example = release_tag(ln, parse('0.0.0', path))
        if git('check-ref-format', 'refs/tags/' + example, check=False).returncode != 0:
            raise Failed('%s: tag_format makes %r, which cannot be a tag' % (path, example))
    conf['line'] = in_order(lines)
    return conf


def requires(ln):
    """[(line, version)] from `requires`, each written "<line> <x.y.z>"."""
    out = []
    for s in ln.get('requires', []):
        parts = s.split()
        if len(parts) != 2:
            raise Failed('line %r: write requires as "<line> <x.y.z>", not %r' % (ln['tag'], s))
        out.append((parts[0], parse(parts[1], 'line %r, requires' % ln['tag'])))
    return out


def in_order(lines):
    out, state = [], {}

    def visit(tag, path):
        if state.get(tag) == 'done':
            return
        if state.get(tag) == 'open':
            raise Failed('these lines require each other: %s' % ', '.join(path))
        state[tag] = 'open'
        for need, _ in requires(lines[tag]):
            if need not in lines:
                raise Failed('line %r requires %r, which is not a line here' % (tag, need))
            visit(need, path + [need])
        state[tag] = 'done'
        out.append(lines[tag])

    for tag in lines:
        visit(tag, [tag])
    return out


# ---- versions, tags and changelogs ------------------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True, order=True)
class Version:
    numbers: tuple[int, ...]
    stage: tuple[tuple[int, int, str], ...]         # sorts a pre-release before its version, and the pre-releases among themselves
    text: str = dataclasses.field(compare=False)    # without build metadata

    @property
    def early(self):
        return self.stage[0][0] != FINISHED


DEV, END, NUMBER, WORD, FINISHED = range(5)         # how the parts of a pre-release sort: 1.0.0.dev1, 1.0.0-rc, 1.0.0-rc.1, 1.0.0-rc.x, 1.0.0
SPELLED = {'a': 'alpha', 'b': 'beta'}               # so that 1.0.0a1, as Python writes it, is the same as 1.0.0-alpha.1


def parse(text, where):
    m = VERSION_RE.fullmatch(text.strip())
    if not m:
        raise Failed('%s: %r is not a version x.y.z, nor a pre-release such as 1.2.0-rc.1 or 1.2.0rc1' % (where, text.strip()))
    numbers, early = tuple(int(x) for x in m.groups()[:3]), m[4]
    if early.startswith('-'):
        parts = early[1:].split('.')
        stage = [(NUMBER, int(p), '') if p.isdigit() else (WORD, 0, p) for p in parts]
    else:
        letter, number, dev = re.fullmatch(r'(?:([a-z]+)([0-9]+))?(?:\.dev([0-9]+))?', early).groups()
        stage = [(WORD, 0, SPELLED.get(letter, letter)), (NUMBER, int(number), '')] if letter else []
        stage += [(DEV, int(dev), '')] if dev else []
    if not stage or stage[-1][0] != DEV:
        stage.append((END if stage else FINISHED, 0, ''))
    return Version(numbers, tuple(stage), '%d.%d.%d%s' % (*numbers, early))


def written(v):
    return v.text


def release_tag(ln, v):
    return ln['form'].replace('{line}', ln['tag']).replace('{version}', written(v))


def read(path, rev=None):
    """A file's text, from the working tree or at a commit; None if it is not there."""
    if rev is None:
        if not os.path.isfile(path):
            return None
        with open(path, encoding='utf-8') as f:
            return f.read()
    r = git('show', '%s:%s' % (rev, path), check=False)
    return r.stdout if r.returncode == 0 else None


def version_text(path, pattern=None, rev=None):
    """What a file says its version is, not yet understood; None if the file is not there."""
    text = read(path, rev)
    if text is None:
        return None
    if pattern:
        m = re.search(pattern, text, re.M)
        if not m:
            raise Failed('%s: nothing fits version_pattern' % path)
        text = m.group(1) or ''
    elif os.path.basename(path) == 'pyproject.toml':
        try:
            text = tomllib.loads(text).get('project', {}).get('version')
        except tomllib.TOMLDecodeError as e:
            raise Failed('%s: %s' % (path, e))
        if text is None:
            raise Failed('%s: no version under [project]' % path)
    return text


def version(ln, rev=None):
    """The line's version, from its file; None before the line has started."""
    text = version_text(ln['version'], ln.get('version_pattern'), rev)
    return None if text is None else parse(text, ln['version'])


def before(ln, rev):
    """The line's version at an earlier commit; None if it was not there, or if today's settings do not fit yesterday's file."""
    try:
        return version(ln, rev)
    except Failed:
        return None


def tag_commit(tag):
    r = git('rev-parse', '-q', '--verify', 'refs/tags/%s^{commit}' % tag, check=False)
    return r.stdout.strip() if r.returncode == 0 else None


def changes(ln, v):
    """The changelog's section for a version: what follows its heading, up to the next heading of that kind."""
    text = read(ln['changelog'])
    if text is None:
        raise Failed('%s is missing' % ln['changelog'])
    before, after = map(re.escape, ln['heading'].split('{version}'))
    m = re.search(r'^%s\[?%s\]?%s(?:[ \t][^\n]*)?$\n?(.*?)(?=^%s|\Z)' % (before, re.escape(written(v)), after, before), text, re.M | re.S)
    if not m:
        raise Failed('%s has no section "%s"' % (ln['changelog'], ln['heading'].replace('{version}', written(v))))
    if not m.group(1).strip():
        raise Failed('%s: the section for %s is empty' % (ln['changelog'], written(v)))
    return m.group(1).strip()


def under(path, places):
    """How closely a file fits a list of files and folders (a folder ends in /, and an empty path is the root): the longest match, or -1."""
    return max((len(p) for p in places if p in (path, '') or (p.endswith('/') and path.startswith(p))), default=-1)


def owner(path, lines):
    best = max(lines, key=lambda ln: under(path, ln['paths']))
    return best if under(path, best['paths']) >= 0 else None


# ---- one line ---------------------------------------------------------------------------------------------------------
def examine(ln, lines, made, done, releasing):
    """Check a line as it is checked out; the notes that its release carries.

    made: tags that are there, or come first in this run.  done: set-up commands already run.  releasing: what it requires must be released too."""
    v = version(ln)
    changes(ln, v)
    places = [(p['file'], p['pattern']) for p in ln.get('same_version', [])]
    for path, pattern in places + ([(ln['package_version'], PYTHON)] if ln.get('package_version') else []):
        m = re.search(pattern, read(path) or '', re.M)
        if not m or parse(m.group(1) or '', path) != v:           # 1.2.0rc1 in one file is the same as 1.2.0-rc.1 in another
            raise Failed('%s says %s and %s says %s' % (path, m.group(1) if m else 'nothing', ln['version'], written(v)))
    notes = []
    by_tag = {x['tag']: x for x in lines}
    for need, nv in requires(ln):
        have, tag = version(by_tag[need]), release_tag(by_tag[need], nv)
        if have is None or have < nv:
            raise Failed('it requires %s %s, which %s does not reach' % (need, written(nv), by_tag[need]['version']))
        if have == nv and written(have) != written(nv):
            raise Failed('it requires %s %s: write %s, as %s and the tag do' % (need, written(nv), written(have), by_tag[need]['version']))
        # a version raised in the same pull request is released first, by the same run
        if releasing and tag not in made and tag_commit(tag) is None and have != nv:
            raise Failed('it requires %s %s, which was never released: there is no tag %s' % (need, written(nv), tag))
        notes.append('Requires %s %s.' % (need, written(nv)))
    if ln.get('setup') and ln['setup'] not in done and os.environ.get('CI'):    # never into a person's own Python
        shell(ln['setup'], 'the set-up')
        done.add(ln['setup'])
    if ln.get('check'):
        out = shell(ln['check'], 'the check')
        if out:
            notes.append(out.splitlines()[-1].strip())
    return notes


def assets(ln, v, stage):
    """The files that a release carries, copied to `stage` under names that hold the line and the version."""
    name = '%s-%s' % (ln['tag'].replace('/', '-'), written(v))
    out = []
    if ln.get('prepare'):
        shell(ln['prepare'], 'the preparation of the assets')
    for pattern in ln.get('assets', []):
        found = sorted(p for p in glob.glob(pattern, recursive=True) if os.path.isfile(p))
        if not found:
            raise Failed('no file matches the asset %r' % pattern)
        for f in found:
            to = os.path.join(stage, '%s-%s' % (name, os.path.basename(f)))
            if to in out:
                raise Failed('two assets would both be called %s' % os.path.basename(to))
            shutil.copyfile(f, to)
            out.append(to)
    if ln.get('archive'):
        folder = os.path.normpath(ln['archive'])
        files = [f for f in git('ls-files', '-z', '--', folder + '/').stdout.split('\0') if f]    # only what is in git
        if not files:
            raise Failed('the archive folder %s holds no file in git' % folder)
        to = os.path.join(stage, name + '.tar.gz')
        with tarfile.open(to, 'w:gz') as t:
            for f in files:
                t.add(f, arcname=os.path.join(name, os.path.relpath(f, folder)), recursive=False)
        out.append(to)
    if ln.get('package'):
        dist = os.path.join(stage, 'dist')
        r = subprocess.run([sys.executable, '-m', 'build', '--outdir', dist, ln['package']], capture_output=True, text=True)
        if r.returncode != 0:
            raise Failed('the package could not be built:\n%s' % (r.stdout + r.stderr).strip()[-3000:])
        out += sorted(glob.glob(os.path.join(dist, '*')))
    return out


# ---- on a pull request ------------------------------------------------------------------------------------------------
def check(conf, base):
    if git('rev-parse', '--is-shallow-repository').stdout.strip() == 'true':
        raise Failed('this clone holds a shallow history: check out with fetch-depth: 0')
    lines, fork = conf['line'], git('merge-base', base, 'HEAD').stdout.strip()
    touched, stray = {}, []
    for f in git('diff', '--name-only', '--no-renames', '--ignore-submodules=none', '-z', fork, 'HEAD').stdout.split('\0'):
        ln = owner(f, lines) if f else None
        if ln:
            touched.setdefault(ln['tag'], []).append(f)
        elif f and under(f, conf['guarded']) >= 0 and os.path.exists(f) \
                and os.path.basename(f) not in conf.get('allowed', ['README.md']):
            stray.append(f)
    bad = 0
    if stray:
        bad = 1
        say('(no line)', 'FAILED: %s: a guarded folder holds only files that a line owns' % ', '.join(stray[:5]))
    done = set()
    for ln in lines:
        try:
            v, old, files = version(ln), before(ln, base), touched.get(ln['tag'], [])
            if v is None:
                if old is not None or files:
                    raise Failed('%s is missing' % ln['version'])
                say(ln['tag'], 'not started')
                continue
            if old is not None and v < old:
                raise Failed('the version goes down, from %s to %s' % (written(old), written(v)))
            if v == old and written(v) != written(old):
                raise Failed('%s is the same version as %s: write it as before, or raise it' % (written(v), written(old)))
            raised = old is None or v > old
            if raised and tag_commit(release_tag(ln, v)):
                raise Failed('%s is released already: raise the version again' % written(v))
            unreleased = [f for f in files if under(f, ln.get('unversioned', [])) < 0]
            if unreleased and not raised:
                raise Failed('%s changed and the version is still %s: raise it' % (', '.join(unreleased[:3]), written(v)))
            notes = examine(ln, lines, set(), done, raised)
            tag = release_tag(ln, v)
            say(ln['tag'], '%s: %s' % (written(v), 'due when this merges' if raised else 'nothing to release' if tag_commit(tag) else 'there is no tag %s yet' % tag))
            for n in notes:
                say('', '  ' + n)
        except Failed as e:
            bad = 1
            say(ln['tag'], 'FAILED: %s' % e)
    return hook(conf, 'check', {'RELEASE_BASE': base}) or bad


# ---- on the default branch --------------------------------------------------------------------------------------------
def release_exists(tag):
    """The host's answer; Failed when it gives none, so that a network fault is not read as "not released"."""
    try:
        return hosting.ask('repos/{owner}/{repo}/releases/tags/' + urllib.parse.quote(tag, safe=''))['tag_name'] == tag
    except hosting.Missing:
        return False
    except hosting.Failed as e:
        raise Failed('Nothing says whether %s is released: %s' % (tag, e))


def drafts():
    """The addresses of the releases that wait for a person, by their tags.  The host shows them only to a token that may write."""
    try:
        return {r['tag_name']: r['html_url'] for r in hosting.every('repos/{owner}/{repo}/releases') if r['draft']}
    except hosting.Failed as e:
        raise Failed('Nothing says which releases wait as drafts: %s' % e)


def tell(released, waiting):
    """For the next steps of a workflow, and for the person who has to know that a draft waits."""
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as f:
            f.write('released=%s\nwaiting=%s\n' % (' '.join(released), ' '.join(waiting)))
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f:
            f.write(''.join('- %s waits for a person to publish it: %s\n' % one for one in waiting.items()))


def trusts(conf, by, since):
    """Whether the settings let a line's version be published at once.  `by` started this run, with the commits after `since` if it was a push."""
    names, by = {name.lower() for name in conf.get('publish_at_once', [])}, {name.lower() for name in by}
    if '*' in names or not by or not by <= names:
        return lambda ln, v: '*' in names
    if since is None:
        return lambda ln, v: True
    return lambda ln, v: (before(ln, since) or v) < v           # what somebody else raised is not theirs


def publish(conf, dry_run, by=(), since=None):
    """Release what is due, or leave it as a draft for a person where the settings do not trust this run."""
    lines, head = conf['line'], git('rev-parse', 'HEAD').stdout.strip()
    bad = 0 if dry_run else hook(conf, 'publish', {})
    released, waiting, done = [], {}, set()
    trusted, drafted = trusts(conf, by, since), functools.lru_cache(None)(drafts)
    for ln in lines:
        try:
            v = version(ln)
            if v is None:
                say(ln['tag'], 'not started')
                continue
            tag = release_tag(ln, v)
            at = tag_commit(tag)
            if at and git('merge-base', '--is-ancestor', at, 'HEAD', check=False).returncode != 0:
                raise Failed('the tag %s is on commit %s, which is not on this branch' % (tag, at[:12]))
            if release_exists(tag):
                say(ln['tag'], '%s is released' % written(v))
                continue
            needed = {release_tag(next(x for x in lines if x['tag'] == need), nv): (need, written(nv)) for need, nv in requires(ln)}
            held = {**drafted(), **waiting}             # what waits for a person, from earlier runs and from this one
            first = ', '.join(want for want in needed if want in held and not release_exists(want))   # somebody may have published it by now
            after = first and ' (publish %s first)' % first
            if tag in held:
                waiting[tag] = held[tag] + after
                say(ln['tag'], '%s waits for a person: %s' % (written(v), waiting[tag]))
                continue
            if at and at != head:
                raise Failed('the tag %s stands on an earlier commit and has no release: remove it, or raise the version'
                             % tag)
            for want, what in needed.items():           # one that failed in this run is not there either
                if want not in released and want not in held and not tag_commit(want) and not release_exists(want):
                    raise Failed('it requires %s %s, which is not released' % what)
            notes = examine(ln, lines, needed, done, True)
            at_once = not first and trusted(ln, v)
            with tempfile.TemporaryDirectory(prefix='release-') as stage:
                files = assets(ln, v, stage)
                text = '\n\n'.join([changes(ln, v), '---', *notes, 'Commit %s.' % head[:12]]) + '\n'
                title = '%s %s' % (ln['title'], written(v))
                doing = (('drafting', 'would draft'), ('releasing', 'would release'))[at_once][dry_run]
                say(ln['tag'], '%s %s%s' % (doing, tag, ''.join(
                    '\n%-28s   %s' % ('', os.path.basename(f)) for f in files)))
                where = ''
                if not dry_run:
                    notes_file = os.path.join(stage, 'NOTES.md')
                    with open(notes_file, 'w', encoding='utf-8') as f:
                        f.write(text)
                    try:
                        where = hosting.host().release(tag, head, title, notes_file, files, draft=not at_once, early=v.early)
                    except hosting.Failed as e:                 # perhaps it was made all the same, and only the answer got lost
                        where = '' if at_once else drafts().get(tag, '')
                        if not where and not (at_once and release_exists(tag)):
                            raise Failed('the release was not made: %s' % e)
            if at_once:
                released.append(tag)
            else:
                waiting[tag] = where + after
            if where:
                say('', '  %s: %s' % ('released' if at_once else 'waits for a person', where + after))
        except Failed as e:
            bad = 1
            say(ln['tag'], 'FAILED: %s' % e)
    if not dry_run:
        tell(released, waiting)
    return bad


def hook(conf, name, env):
    """The repository's own command for this step, if it has one."""
    cmd = conf.get('hooks', {}).get(name)
    if not cmd:
        return 0
    try:
        say('(hook)', shell(cmd, 'the %s hook' % name, env) or 'done')
        return 0
    except Failed as e:
        say('(hook)', 'FAILED: %s' % e)
        return 1


def say(who, what):
    print('%-28s %s' % (who, what), flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--config', default='.github/release-lines.toml')
    sub = ap.add_subparsers(dest='what', required=True)
    sub.add_parser('check').add_argument('base', help='the commit that the pull request merges into')
    pub = sub.add_parser('publish')
    pub.add_argument('--dry-run', action='store_true')
    pub.add_argument('--by', action='append', default=[], metavar='NAME', help='who started this run, as `publish_at_once` names them')
    pub.add_argument('--since', metavar='COMMIT', help='a push started this run, with the commits after this one')
    a = ap.parse_args(argv)
    try:
        os.chdir(git('rev-parse', '--show-toplevel').stdout.strip())
        conf, TOLD['RELEASE_CONFIG'] = settings(a.config), a.config
        return check(conf, a.base) if a.what == 'check' else publish(conf, a.dry_run, a.by, a.since)
    except Failed as e:
        print('release: %s' % e, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
