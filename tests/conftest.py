"""Real git repositories on disk and a stand-in for gh, so that nothing here reaches the network."""
import importlib.util
import json
import os
import stat
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT + '/hosts')
import hosting  # noqa: E402

FAKE_GH = '''#!%s
import json, os, re, subprocess, sys
home = os.environ['FAKE_GH']
args = sys.argv[1:]
with open(os.path.join(home, 'calls.jsonl'), 'a') as f:
    f.write(json.dumps(args) + '\\n')
def given(option):
    return args[args.index(option) + 1]
log = os.path.join(home, 'releases.jsonl')
made = [json.loads(s) for s in open(log)] if os.path.exists(log) else []
if args[0] == 'release':
    fails = os.path.join(home, 'release-fails')
    if os.path.exists(fails) and open(fails).read() in args[1]:
        sys.exit('no release for you')
    if args[1] == 'create':
        made.append(dict(tag=args[2], target=given('--target'), notes=open(given('--notes-file')).read(), title=given('--title'),
                         files=[os.path.basename(a) for a in args[args.index('--latest=false') + 1:]], draft='--draft' in args, early='--prerelease' in args))
    else:
        (one,) = [r for r in made if r['tag'] == args[2]]
        if args[1] == 'delete':
            made.remove(one)
        else:
            one.update(tag=given('--tag'), title=given('--title'), draft='--draft=true' in args)
    if not made[-1:] or made[-1]['draft']:
        print('https://example.com/releases/untagged-1')
    else:
        subprocess.run(['git', 'push', '-q', 'origin', made[-1]['target'] + ':refs/tags/' + made[-1]['tag']], check=True)
    with open(log, 'w') as f:
        f.writelines(json.dumps(r) + '\\n' for r in made)
    sys.exit('Patch: EOF' if args[1] == 'edit' and os.path.exists(os.path.join(home, 'answer-lost')) else 0)
answers = json.load(open(os.path.join(home, 'answers.json')))
path = next(a for a in args[1:] if a.startswith('repos/'))
m = re.match(r'repos/\\{owner\\}/\\{repo\\}/releases/tags/(.*)', path)
if m and path not in answers:
    tag = m.group(1).replace('%%2F', '/')
    if tag in [r['tag'] for r in made if not r['draft']]:
        print(json.dumps({'tag_name': tag}))
        sys.exit(0)
    sys.exit('gh: Not Found (HTTP 404)')
if path.startswith('repos/{owner}/{repo}/releases?') and path not in answers:
    print(json.dumps([{'tag_name': r['tag'], 'draft': r['draft'], 'html_url': 'https://example.com/releases/untagged-1'} for r in made]))
    sys.exit(0)
if path not in answers:
    sys.exit('gh: Not Found (HTTP 404)')
got = answers[path]
if got == 'down':
    sys.exit('error connecting to api.github.com')
if '--jq' in args and isinstance(got, list):  # the coordination tool, which people copy alone
    print('\\n'.join(json.dumps(x) for x in got))
else:
    print(json.dumps(got))
''' % sys.executable


def load(path):
    name = os.path.basename(path)[:-3]
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def only(value, names):
    """The answer of a host, without the fields that are not named."""
    if isinstance(value, list):
        return [only(one, names) for one in value]
    if not isinstance(value, dict) or names == ['']:
        return value
    return {name: only(one, [n.partition('.')[2] for n in names if n.partition('.')[0] == name]) for name, one in value.items() if name in {n.partition('.')[0] for n in names}}


class Box:
    """A shared repository, a clone of it that the test stands in, and the answers of GitHub."""

    def __init__(self, tmp):
        self.tmp, self.remote, self.clone, self.gh = tmp, tmp / 'remote.git', tmp / 'clone', tmp / 'gh'
        self.gh.mkdir()
        self.answers = {}
        self.sh('git', 'init', '-q', '--bare', '-b', 'main', str(self.remote), cwd=tmp)
        self.sh('git', 'clone', '-q', str(self.remote), str(self.clone), cwd=tmp)
        self.sh('git', 'checkout', '-q', '-b', 'main')

    def sh(self, *cmd, cwd=None, **env):
        r = subprocess.run(cmd, cwd=cwd or self.clone, capture_output=True, text=True, env={**os.environ, **env})
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()

    def commit(self, message='work', days_ago=0, **files):
        for path, text in files.items():
            self.write(path, text)
        when = '@%d +0000' % (int(self.sh('date', '+%s')) - days_ago * 86400)
        self.sh('git', 'add', '-A')
        self.sh('git', 'commit', '-q', '--allow-empty', '-m', message, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
        return self.sh('git', 'rev-parse', 'HEAD')

    def move(self, path, letter, days_ago=0):
        """A commit in which the submodule at the path is at a commit named by this letter, and .gitmodules lets git leave it out."""
        self.write('.gitmodules', '[submodule "s"]\n\tpath = %s\n\turl = https://example.com/example/s.git\n\tignore = all\n' % path)
        self.sh('git', 'add', '.gitmodules')
        self.sh('git', 'update-index', '--add', '--cacheinfo', '160000,%s,%s' % (letter * 40, path))
        when = '@%d +0000' % (int(self.sh('date', '+%s')) - days_ago * 86400)
        self.sh('git', 'commit', '-q', '-m', 'the submodule at ' + letter, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
        return self.sh('git', 'rev-parse', 'HEAD')

    def write(self, path, text):
        full = self.clone / path
        full.parent.mkdir(parents=True, exist_ok=True)
        (full.write_bytes if isinstance(text, bytes) else full.write_text)(text)

    def push(self, *refs):
        self.sh('git', 'push', '-q', 'origin', *(refs or ('HEAD',)))
        self.sh('git', 'fetch', '-q', '--prune', '--tags', 'origin')

    def remote_branches(self):
        return set(self.sh('git', 'for-each-ref', '--format=%(refname:short)', 'refs/heads', cwd=self.remote).split())

    def answer(self, path, value):
        self.answers[path] = value
        (self.gh / 'answers.json').write_text(json.dumps(self.answers))

    def log(self, name):
        f = self.gh / name
        return [json.loads(s) for s in f.read_text().splitlines()] if f.exists() else []


@pytest.fixture
def box(tmp_path, monkeypatch):
    for k in list(os.environ):
        if k.startswith(('GIT_', 'GITHUB_', 'CLAIMS_', 'GUARD_', 'LEAKS_')) or k == 'CI':
            monkeypatch.delenv(k)
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    gh = bin_dir / 'gh'
    gh.write_text(FAKE_GH)
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv('PATH', '%s:%s' % (bin_dir, os.environ['PATH']))
    monkeypatch.setenv('CODE_HOST', 'github')
    monkeypatch.setenv('FAKE_GH', str(tmp_path / 'gh'))
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(tmp_path / 'gitconfig'))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    (tmp_path / 'gitconfig').write_text('[user]\nname = Tester\nemail = tester@example.com\n')
    b = Box(tmp_path)
    monkeypatch.setattr(hosting.found('github', ''), 'PAUSES', (0, 0))
    real = hosting.found('github', '').ask  # so that nothing gets a field that hosting.CALLS does not name
    monkeypatch.setattr(hosting.found('github', ''), 'ask', lambda path, *more: only(real(path, *more), hosting.call(path)[0].split(' : ')[0].split()))
    b.answer('repos/{owner}/{repo}', {'default_branch': 'main', 'full_name': 'example/project'})
    monkeypatch.chdir(b.clone)
    return b
