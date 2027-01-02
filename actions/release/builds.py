#!/usr/bin/env python3
"""Numbered builds and verification builds for the lines of the release action (see docs/numbered-builds.md).

A line can have builds beside its versions, written `1.4.0+0123`.  The record of a build can also prove that a full build, which
takes too long for each pull request, ran on exactly this code: a verification build.  A line with builds has a table
`[line.extra.builds]` in `.github/release-lines.toml`.

By hand, or by the agent that builds:
    builds.py take LINE             take the next number: push a branch that holds it, so that no two builds share one
    builds.py end LINE NUMBER       say that a build was stopped or set aside, so that nothing waits for it any more
    builds.py open [--but BRANCH]   the verification builds that have not ended, and exit 1 if there are any.  Merge nothing until
                                    they end, because a merge can void what they verify.  BRANCH: the build that you want to merge

As commands in the settings of the release action:
    builds.py check                 the hook `check`: no build goes down, the number of a new one was taken and is the highest, its
                                    record changes only with a new build, and the build verified this very code
    builds.py publish               the hook `publish`: tag each new build, and delete the branches of builds that are over, unless
                                    they hold work that this branch lacks
    builds.py line LINE             for a line's `check`: a version that is not released yet must have its verification build
    builds.py pack LINE FILE        for a line's `prepare`: pack the record of the build as FILE, a .tar.gz

Exit code: 0 if all is well, 1 if not or if nobody can tell, 2 if the settings are wrong.  Python 3.11 or later and git.
"""
import argparse
import os
import re
import subprocess
import sys
import tarfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import release as rel  # noqa: E402
from release import Failed, git, say  # noqa: E402

KEYS = {'file': str, 'folder': str, 'record': str, 'archive': str, 'requires_file': str, 'digits': int, 'branch': str, 'tag': str}
DEFAULTS = {'record': 'README.md', 'digits': 4, 'branch': 'build/{line}/{number}', 'tag': '{line}/build-{number}'}
ENDED = 'release build %s/%s'           # how the last commit on the branch of an ended build begins
NAMED_RE = re.compile(r'commit `?([0-9a-f]{7,64})`? \(tree `?([0-9a-f]{7,64})`?(?: of `([^`\s]+)`)?\)')


class Wrong(Failed):
    """The settings cannot be used."""


# ---- settings ---------------------------------------------------------------------------------------------------------
def settings(path):
    """All lines, those with builds with their settings under `builds`."""
    try:
        lines = rel.settings(path)['line']
    except Failed as e:
        raise Wrong(str(e))
    names = []
    for ln in lines:
        given, where = ln.get('extra', {}).get('builds'), '%s, line %r, extra.builds' % (path, ln['tag'])
        if given is None:
            continue
        if not isinstance(given, dict):
            raise Wrong('%s: write it as a table' % where)
        for k, v in given.items():
            if k not in KEYS:
                raise Wrong('%s: unknown key %r' % (where, k))
            if type(v) is not KEYS[k]:
                raise Wrong('%s: %s has a value of the wrong kind' % (where, k))
        b = ln['builds'] = {**DEFAULTS, **given}
        if 'file' not in b:
            raise Wrong('%s: file is missing' % where)
        if not 1 <= b['digits'] <= 12:
            raise Wrong('%s: digits is a number from 1 to 12' % where)
        try:
            b.update({k: rel.from_root([b[k]], where)[0] for k in ('file', 'folder', 'requires_file') if k in b})
        except Failed as e:
            raise Wrong(str(e))
        if 'folder' in b:
            b['folder'] = b['folder'].rstrip('/') + '/'
            if not b['file'].startswith(b['folder']):
                raise Wrong('%s: put file into the folder, so that a new build changes nothing else' % where)
            if any(p.startswith(b['folder']) for p in ln['paths']):
                raise Wrong('%s: the folder holds files of the line that the build would have to verify: give it one of its own' % where)
            for k in ('record', 'archive'):
                if b.get(k, '').startswith(('/', '.')) or '..' in b.get(k, '').split('/'):
                    raise Wrong('%s: write %s from the folder of the build' % (where, k))
        elif 'record' in given or 'archive' in given:
            raise Wrong('%s: record and archive need a folder' % where)
        for k, space in (('branch', 'refs/heads/'), ('tag', 'refs/tags/')):
            name = space + called(ln, k, '0' * b['digits'])
            if b[k].count('{number}') != 1 or git('check-ref-format', name, check=False).returncode != 0:
                raise Wrong('%s: %s must hold {number} once, and {line} for the name of the line, and be a name that git takes' % (where, k))
            if name in names:
                raise Wrong('%s: another line has the same %s: put {line} into it' % (where, k))
            names.append(name)
    return lines


def with_builds(lines):
    return [ln for ln in lines if 'builds' in ln]


def one(lines, tag):
    for ln in with_builds(lines):
        if ln['tag'] == tag:
            return ln
    raise Failed('%s is not a line with builds in the settings' % tag)


# ---- numbers, branches and tags ---------------------------------------------------------------------------------------
def called(ln, kind, number):
    """The branch or the tag of a build."""
    return ln['builds'][kind].replace('{line}', ln['tag']).replace('{number}', number)


def number_in(ln, kind, name):
    """The number in the name of a branch or a tag of this line's builds; None for any other name."""
    before, after = ln['builds'][kind].replace('{line}', ln['tag']).split('{number}')
    m = re.fullmatch(re.escape(before) + '([0-9]+)' + re.escape(after), name)
    return m[1] if m else None


def build(ln, rev=None):
    """(version, number) of the line's current build, here or at a commit; None if it has none."""
    path = ln['builds']['file']
    text = rel.version_text(path, ln.get('version_pattern') if path == ln['version'] else None, rev)
    if text is None:
        return None
    m = re.fullmatch(r'([^+]+)\+([0-9]+)', text.strip())
    if m:
        return rel.parse(m[1], path), m[2]
    if rev is not None or path == ln['version']:        # before the line had builds
        rel.parse(text, path)
        return None
    raise Failed('%s: %r is not a build, such as 1.4.0+%s' % (path, text.strip(), '1'.zfill(ln['builds']['digits'])))


def has(ref):
    return git('rev-parse', '-q', '--verify', ref, check=False).returncode == 0


def remote(*patterns):
    """{name: commit} of the branches or tags that the shared repository has now."""
    pairs = [s.split('\t') for s in git('ls-remote', 'origin', *patterns).stdout.splitlines()]
    return {ref: sha for sha, ref in pairs}


def says_ended(ln, number, commit):
    """Whether this last commit on the branch of a build says that it has ended."""
    text, sign = git('log', '-1', '--format=%s', commit).stdout.strip(), ENDED % (ln['tag'], number)
    return text == sign or text.startswith(sign + ':')


def note(parent, text):
    """A commit that changes no file.  The second line makes it the only one of its kind: git takes a second push of the same commit for a success."""
    return git('commit-tree', parent + '^{tree}', '-p', parent, '-m', text, '-m', 'Id: %s' % uuid.uuid4().hex).stdout.strip()


def push_if(branch, before, after):
    """Move a branch of the shared repository, if it still is at `before` (empty: not there).  An empty `after` deletes it."""
    return git('push', '-q', '--force-with-lease=refs/heads/%s:%s' % (branch, before), 'origin', '%s:refs/heads/%s' % (after, branch), check=False)


# ---- does a build stand for this code ---------------------------------------------------------------------------------
def holding(tree, folder):
    """The newest commit of this history with that tree, as a whole or in a folder; None if there is none."""
    commits = git('log', '--format=%H').stdout.split()
    r = subprocess.run(['git', 'cat-file', '--batch-check=%(objecttype) %(objectname)'], capture_output=True, text=True,
                       input=''.join('%s%s\n' % (c, ':' + folder if folder else '^{tree}') for c in commits))
    found = r.stdout.splitlines()
    if r.returncode != 0 or len(found) != len(commits):
        raise Failed('the trees of this history could not be read: %s' % r.stderr.strip())
    fits = [(c, f.split()[1]) for c, f in zip(commits, found) if f.startswith('tree ' + tree)]
    if len({t for _, t in fits}) > 1:
        raise Failed('the record names the tree %s, which fits several trees of this history: write more of it' % tree)
    return fits[0][0] if fits else None


def same_code(ln, lines, new, base):
    """Hold the record of a verification build against this commit; what to say about it, or Failed."""
    b = ln['builds']
    if not b['record']:
        return 'Nothing says which code the build verified: `record` is empty.'
    if git('rev-parse', '--is-shallow-repository').stdout.strip() == 'true':
        raise Failed('this clone holds a shallow history: check out with fetch-depth: 0')
    path = b['folder'] + b['record']
    m = NAMED_RE.search(rel.read(path) or '')
    if not m:
        raise Failed('%s does not say which code the build verified: write "commit `<name>` (tree `<tree>`)" there' % path)
    tree, folder = m[2], (m[3] or '').rstrip('/')
    if folder and not all(p.startswith(folder + '/') for p in ln['paths']):
        raise Failed('%s names the tree of %s, which does not hold all paths of the line: name one that does, or the tree of the commit'
                     % (path, folder))
    at, how = holding(tree, folder), 'The build verified the code of %s'
    if at is None:
        if new:
            raise Failed('%s names the tree %s%s, which no commit of this history has' % (path, tree, ' of ' + folder if folder else ''))
        # merged as one commit: the check of that pull request saw the tree, and the record has not changed since
        at, how = last_change(b['file'], base), 'The tree in the record is not in this history; the build came with %s'
    changed = [f for f in git('diff', '--name-only', '--no-renames', '--ignore-submodules=none', '-z', at, 'HEAD').stdout.split('\0')
               if f and rel.owner(f, lines) is ln and not f.startswith(b['folder'])]
    if changed:
        raise Failed('the build verified other code: %s changed since %s.  Build again' % (', '.join(changed[:3]), at[:12]))
    return (how + ', and nothing in the line has changed since.') % at[:12]


def last_change(path, rev='HEAD'):
    return git('log', '-1', '--format=%H', rev, '--', path).stdout.strip()


def check_line(ln, lines, base, changed):
    """The rules for one line in a pull request into `base`; what to say about it, or Failed."""
    b, out = ln['builds'], []
    if 'requires_file' in b:
        text = rel.read(b['requires_file'])
        if text is None:
            raise Failed('%s is missing' % b['requires_file'])
        named = [s.split('#')[0].strip() for s in text.splitlines()]
        if sorted(rel.requires({'tag': ln['tag'], 'requires': [s for s in named if s]})) != sorted(rel.requires(ln)):
            raise Failed('%s does not name the same versions as `requires` in the settings' % b['requires_file'])
    now, old = build(ln), build(ln, base)
    new = now is not None and now != old
    inside = [f for f in changed if f.startswith(b.get('folder', '\0'))]
    if inside and not new:
        raise Failed('the record of the build changed without a new build: %s' % ', '.join(inside[:3]))
    if now is None:
        if old:
            raise Failed('%s is gone, and with it the number of the last build' % b['file'])
        return ['no build yet']
    written = '%s+%s' % (rel.written(now[0]), now[1])
    if new:
        if len(now[1]) != b['digits']:
            raise Failed('%s: write the number with %d digits' % (written, b['digits']))
        if old and now[0] < old[0]:
            raise Failed('the build goes down, from %s+%s to %s' % (rel.written(old[0]), old[1], written))
        if old and int(now[1]) <= int(old[1]):      # a lower one may have been given out before, and its branch deleted since
            raise Failed('build %s comes after build %s, so its number must be higher: take the next one, and build again' % (now[1], old[1]))
        if not has('refs/remotes/origin/' + called(ln, 'branch', now[1])) and not has('refs/tags/' + called(ln, 'tag', now[1])):
            raise Failed('nobody took the number of build %s: there is no branch %s' % (now[1], called(ln, 'branch', now[1])))
    out.append('%s: %s' % (written, 'a new build' if new else 'as before'))
    if 'folder' in b:
        out.append('  ' + same_code(ln, lines, new, base))
    return out


# ---- the commands -----------------------------------------------------------------------------------------------------
def check(lines):
    base = os.environ.get('RELEASE_BASE')
    if not base:
        raise Failed('RELEASE_BASE is not set: the release action sets it for its hook `check`')
    fork = git('merge-base', base, 'HEAD').stdout.strip()
    changed = git('diff', '--name-only', '--no-renames', '--ignore-submodules=none', '-z', fork, 'HEAD').stdout.split('\0')

    def one_line(ln):
        for i, s in enumerate(['not started'] if rel.version(ln) is None else check_line(ln, lines, base, changed)):
            say('' if i else ln['tag'], s)
    return each(lines, one_line)


def each(lines, do):
    """Do it for every line with builds, also after one has failed."""
    bad = 0
    for ln in with_builds(lines):
        try:
            do(ln)
        except Failed as e:
            bad = 1
            say(ln['tag'], 'FAILED: %s' % e)
    return bad


def exact(own, revisions):
    """{commit: a name for its change, in which spaces count too}."""
    changes = subprocess.run(['git', *own, 'log', '-p', '--no-merges', '--no-ext-diff', '--no-textconv', '--no-color', '--full-index', '--format=commit %H', revisions],
                             capture_output=True, check=True).stdout
    names = subprocess.run(['git', 'patch-id', '--verbatim'], input=changes, capture_output=True, check=True).stdout
    return {c: name for name, c in (s.split() for s in names.decode().splitlines())}


def lacking(tip):
    """The commits up to `tip` with work that this branch lacks: it has no commit with the same change, nor one with the same files.  A commit
    that changes nothing is no work, and a merge always counts, because its change cannot be compared."""
    known = set(git('log', '--format=%T').stdout.split())
    if git('rev-parse', tip + '^{tree}').stdout.strip() in known:       # all of it, also after a merge as one commit
        return []
    out = git('rev-list', '--min-parents=2', 'HEAD..' + tip).stdout.split()
    # as if there were no work tree: its .gitmodules may let git leave out a submodule that moved, and `cherry` has no option about that
    own = ('--git-dir=' + git('rev-parse', '--absolute-git-dir').stdout.strip(), '--bare')
    here = set(exact(own, tip + '..HEAD').values())
    there = exact(own, 'HEAD..' + tip)
    for s in git(*own, 'cherry', 'HEAD', tip).stdout.splitlines():
        sign, c = s.split()
        if sign == '-' and there.get(c) not in here:                    # only the spaces differ, which can be the work
            sign = '+'
        tree, before = (git('rev-parse', '-q', '--verify', c + end, check=False).stdout.strip() for end in ('^{tree}', '^^{tree}'))
        if sign == '+' and tree != before and tree not in known:
            out.append(c)
    return out


def publish(lines):
    def one_line(ln):
        now = build(ln)
        if now is None:
            return say(ln['tag'], 'no build yet')
        tag = called(ln, 'tag', now[1])
        if not has('refs/tags/' + tag):
            at = last_change(ln['builds']['file'])
            git('push', '-q', 'origin', '%s:refs/tags/%s' % (at, tag))
            git('tag', tag, at)
            say(ln['tag'], 'tagged %s on %s' % (tag, at[:12]))
        for s in git('for-each-ref', '--format=%(refname:strip=3) %(objectname)', 'refs/remotes/origin').stdout.splitlines():
            branch, tip = s.rsplit(' ', 1)
            number = number_in(ln, 'branch', branch)
            # no build can take a number again that has a tag, or is lower than the current one
            if number is None or not (has('refs/tags/' + called(ln, 'tag', number)) or int(number) < int(now[1]) and says_ended(ln, number, tip)):
                continue
            left = lacking(tip)
            if left:
                say('', '  %s stays, though its build is over: %d of its commits are not here (%s)' % (branch, len(left), ', '.join(c[:12] for c in left[:5])))
                continue
            r = push_if(branch, tip, '')
            say('', '  %s' % ('%s is deleted: its build is over.  It was at %s' % (branch, tip) if r.returncode == 0
                              else '%s could not be deleted: %s' % (branch, r.stderr.strip())))
    return each(lines, one_line)


def line(ln):
    """The last line that this prints goes into the text of the release."""
    now, v, b = build(ln), rel.version(ln), ln['builds']
    if v is None:
        raise Failed('%s is missing' % ln['version'])
    if now and now[0] == v:
        print('%s %s%s.' % ('Verified by build' if 'folder' in b else 'Build', now[1], ' (`%s`)' % b['folder'] if 'folder' in b else ''))
        return 0
    what = 'The last build is of %s, not of %s.' % (rel.written(now[0]), rel.written(v)) if now else 'There is no build yet.'
    if 'folder' in b and not rel.tag_commit(rel.release_tag(ln, v)):
        raise Failed('%s  %s needs a verification build before its release' % (what, rel.written(v)))
    print(what)
    return 0


def pack(ln, to):
    folder, now = ln['builds'].get('folder'), build(ln)
    if not folder or now is None:
        raise Failed('%s has no record of a build' % ln['tag'])
    left_out = folder + ln['builds']['archive'].rstrip('/') + '/' if ln['builds'].get('archive') else '\0'
    files = [f for f in git('ls-files', '-z', '--', folder).stdout.split('\0') if f and not f.startswith(left_out)]     # only what is in git
    if not files:
        raise Failed('%s holds no file in git' % folder)
    os.makedirs(os.path.dirname(os.path.abspath(to)), exist_ok=True)
    with tarfile.open(to, 'w:gz') as t:
        for f in files:
            t.add(f, arcname='build-%s/%s' % (now[1], f.removeprefix(folder)), recursive=False)
    print(to)
    return 0


def take(ln):
    digits = ln['builds']['digits']
    for _ in range(5):                  # somebody may take the same number at the same moment
        used = [number_in(ln, kind, ref.removeprefix(space)) for ref in remote() for kind, space in (('branch', 'refs/heads/'), ('tag', 'refs/tags/'))
                if ref.startswith(space)]
        now = build(ln)
        number = str(max([0, *(int(n) for n in used if n), *([int(now[1])] if now else [])]) + 1).zfill(digits)
        if len(number) > digits:
            raise Failed('all numbers with %d digits are taken: raise `digits`' % digits)
        branch = called(ln, 'branch', number)
        r = push_if(branch, '', note('HEAD', 'Take build %s/%s' % (ln['tag'], number)))
        if r.returncode == 0:
            print('took build %s of %s: work on the branch %s' % (number, ln['tag'], branch))
            return 0
        if not remote('refs/heads/' + branch):
            break
    raise Failed('no number could be taken: %s' % r.stderr.strip())


def fetch(branches):
    """So that their last commits can be read here."""
    if branches:
        git('fetch', '-q', '--no-tags', 'origin', *('refs/heads/' + b for b in branches))


def end(ln, number):
    number = number.zfill(ln['builds']['digits'])
    branch = called(ln, 'branch', number)
    at = remote('refs/heads/' + branch).get('refs/heads/' + branch)
    if not at:
        raise Failed('there is no branch %s' % branch)
    fetch([branch])
    if says_ended(ln, number, at):
        print('%s says already that its build has ended' % branch)
        return 0
    r = push_if(branch, at, note(at, ENDED % (ln['tag'], number)))
    if r.returncode != 0:
        raise Failed('%s did not change, perhaps because it moved just now: %s' % (branch, r.stderr.strip()))
    print('%s now says that its build has ended' % branch)
    return 0


def still_open(lines, but):
    refs, found = remote(), {}
    for ln in with_builds(lines):
        for ref, sha in refs.items():
            branch = ref.removeprefix('refs/heads/')
            number = number_in(ln, 'branch', branch) if 'folder' in ln['builds'] and branch != ref and branch != but else None
            if number and 'refs/tags/' + called(ln, 'tag', number) not in refs:
                found[branch] = (ln, number, sha)
    fetch(found)
    names = [branch for branch, (ln, number, sha) in sorted(found.items()) if not says_ended(ln, number, sha)]
    for branch in names:
        print('%s has not ended' % branch)
    if not names:
        print('no verification build is open')
    return 1 if names else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--config', default=os.environ.get('RELEASE_CONFIG', '.github/release-lines.toml'))
    sub = ap.add_subparsers(dest='what', required=True)
    for name in ('check', 'publish'):
        sub.add_parser(name)
    for name in ('take', 'line', 'pack', 'end'):
        sub.add_parser(name).add_argument('line')
    sub.choices['pack'].add_argument('file')
    sub.choices['end'].add_argument('number')
    sub.add_parser('open').add_argument('--but', metavar='BRANCH')
    a = ap.parse_args(argv)
    try:
        os.chdir(git('rev-parse', '--show-toplevel').stdout.strip())
        lines = settings(a.config)
        if a.what in ('check', 'publish'):
            return {'check': check, 'publish': publish}[a.what](lines)
        if a.what == 'open':
            return still_open(lines, a.but)
        ln = one(lines, a.line)
        return {'take': take, 'line': line, 'pack': pack, 'end': end}[a.what](ln, *([a.file] if a.what == 'pack' else [a.number] if a.what == 'end' else []))
    except Failed as e:
        print('builds: %s' % e, file=sys.stderr)
        return 2 if isinstance(e, Wrong) else 1


if __name__ == '__main__':
    sys.exit(main())
