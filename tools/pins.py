#!/usr/bin/env python3
"""Keep every workflow that names a repository at the same commit as the submodule that holds it.

GitHub Actions downloads an action without its submodules, so a workflow must name the repository and a commit itself.
A repository that also mounts it as a submodule then has the commit in several places.  This tool keeps them the same.

    pins.py check <submodule>            is every mention at the submodule's commit, and is what it names there?
    pins.py set <submodule> <commit>     move the submodule to a commit or branch, and every mention with it
    pins.py behind <submodule> [branch]  how many commits of the branch does the submodule lack?

A mention is `<owner>/<repository>/<path>@<commit>` in a YAML file that git does not ignore.  `set` commits nothing.
`behind` only downloads commits, and moves nothing.  Without a branch it takes the default one of the submodule's
repository.  It exits with 0 whenever it could count, also if the submodule is behind.
Python 3.11 or later and git.
"""
import os
import re
import subprocess
import sys


class Failed(Exception):
    pass


def git(*args):
    done = subprocess.run(['git', *args], capture_output=True, text=True)
    if done.returncode:
        raise Failed('git %s: %s' % (args[0], done.stderr.strip()))
    return done.stdout.strip()


def commit_of(sub):
    """The commit that the index records for the submodule."""
    kind, commit = (git('ls-files', '-s', '--', sub).split() + ['', ''])[:2]
    if kind != '160000':
        raise Failed('%s is not a submodule here' % sub)
    return commit


def fetch(sub, target, *options):
    """Download a commit or branch of the submodule's repository, and return its commit."""
    if git('-C', sub, 'rev-parse', '--show-prefix'):  # the folder is empty, and git would take the repository around it
        raise Failed('%s is empty. Run git submodule update --init' % sub)
    git('-C', sub, 'fetch', '-q', *options, 'origin', target)
    return git('-C', sub, 'rev-parse', 'FETCH_HEAD^{commit}')


def mentions(sub):
    """The pattern of a mention, and the text of each YAML file that has one."""
    for line in git('config', '-f', '.gitmodules', '--get-regexp', r'^submodule\..*\.path$').splitlines():
        key, path = line.split(' ', 1)
        if path == sub:
            url = git('config', '-f', '.gitmodules', key[:-len('path')] + 'url')
            break
    else:
        raise Failed('.gitmodules has no submodule at %s' % sub)
    repo = '/'.join(re.split('[/:]', re.sub(r'(\.git)?/*$', '', url))[-2:])
    pattern = re.compile(r'(?<![\w./-])(%s)((?:/[\w./-]+)?)@([^\s"\'#]+)' % re.escape(repo), re.I)
    files = {}
    for path in filter(None, git('ls-files', '-z', '--cached', '--others', '--exclude-standard', '--', '*.yml', '*.yaml').split('\0')):
        if not os.path.isfile(path):
            continue
        with open(path, encoding='utf-8') as f:
            text = f.read()
        if pattern.search(text):
            files[path] = text
    return pattern, files


def check(sub):
    commit, (pattern, files), wrong = commit_of(sub), mentions(sub), []
    for path, text in files.items():
        for number, line in enumerate(text.splitlines(), 1):
            for repo, inside, ref in pattern.findall(line):
                where = '%s:%d: %s%s' % (path, number, repo, inside)
                if ref != commit:
                    wrong.append('%s is at %s, and %s is at %s' % (where, ref, sub, commit))
                elif subprocess.run(['git', '-C', sub, 'cat-file', '-e', '%s:%s' % (commit, inside.strip('/'))],
                                    capture_output=True).returncode:
                    wrong.append('%s is not in %s. If that folder is empty, run git submodule update --init' % (where, sub))
    if wrong:
        raise Failed('\n'.join(wrong))
    print('%s is at %s, and so is every mention in %d file(s).' % (sub, commit, len(files)))


def move(sub, target):
    commit_of(sub)
    commit = fetch(sub, target)
    git('-C', sub, 'checkout', '-q', '--detach', commit)
    git('add', '--', sub)
    pattern, files = mentions(sub)
    for path, text in files.items():
        with open(path, 'w', encoding='utf-8') as f:
            f.write(pattern.sub(lambda m: '%s%s@%s' % (m[1], m[2], commit), text))
    check(sub)


def behind(sub, branch='HEAD'):
    commit = commit_of(sub)
    # where older commits were left out, git counts some that the submodule has
    short = git('-C', sub, 'rev-parse', '--is-shallow-repository') == 'true'
    newest = fetch(sub, branch, *(['--unshallow'] if short else []))
    if subprocess.run(['git', '-C', sub, 'cat-file', '-e', commit], capture_output=True).returncode:
        raise Failed('%s is recorded at %s, which is not in its folder. Run git submodule update' % (sub, commit))
    extra, missing = map(int, git('-C', sub, 'rev-list', '--left-right', '--count', commit + '...' + newest).split())
    print('%s is at %s, %s %s.%s' % (
        sub, commit, '%d commit%s behind' % (missing, 's' * (missing > 1)) if missing else 'level with',
        'the default branch' if branch == 'HEAD' else branch,
        ' That branch lacks %d commit%s of it.' % (extra, 's' * (extra > 1)) if extra else ''))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if len(argv) == 2 and argv[0] == 'check':
            check(argv[1].rstrip('/'))
        elif len(argv) == 3 and argv[0] == 'set':
            move(argv[1].rstrip('/'), argv[2])
        elif len(argv) in (2, 3) and argv[0] == 'behind':
            behind(argv[1].rstrip('/'), *argv[2:])
        else:
            print(__doc__)
            return 2
    except Failed as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
