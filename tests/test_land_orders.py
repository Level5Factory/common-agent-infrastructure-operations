"""Every order of events around one pull request, up to a length, against tools/land.py: does it ever merge what it must not?

The rules are those that docs/land.md promises:
  1. What merges was approved exactly as it is now: this commit, change, description, rules and branch.
  2. A refusal stands until the change or its description is another one, unless its reasons were hidden.
  3. What the workflow left to a person does not merge without a yes.
  4. Another change with another description can always be reviewed and merged.
ORDERS=6 in the environment tries longer orders than the four events of the usual run.
"""
import copy
import io
import json
import os
import types

import pytest
from conftest import load
from orders import every_order

land = load('tools/land.py')
review, merge, REPO = land.review, land.merge, 'example/project'
FINE = {'verdict': 'approve', 'summary': 'So.', 'findings': [], 'not_checked': []}


class World:
    """A pull request on GitHub, and the answers that a session holds in its hands."""
    commit = commits = clock = 1
    change = description = rule = moved = 0
    branch, merged = 'main', None
    posted = runs = answers = said = ()  # `said`: what really was approved or refused, which the tool can't see

    def now(self):
        return self.sha(), self.change, self.description, self.rule, self.branch

    def sha(self):
        return '%040d' % self.commit

    def parts(self):
        far, new = 'far %d' % self.moved, 'two %d' % self.change  # the branch that it goes into changes only something further away
        return {'changes.diff': 'diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -1,6 +1,6 @@\n %s\n x\n x\n x\n x\n-one\n+%s\n' % (far, new),
                'pull-request.md': 'Text %d' % self.description, 'rules/AGENTS.md': 'Rule %d' % self.rule}

    def pull(self):
        return {'number': 5, 'head': {'sha': self.sha()}, 'base': {'ref': self.branch}}

    def post(self, login, body):
        self.clock += 1
        self.posted += ({'user': {'login': login}, 'body': body, 'commit_id': self.sha(), 'html_url': 'here', 'submitted_at': '%03d' % self.clock},)


def push(world, change=0):
    world.commits += 1
    world.commit, world.change = world.commits, (world.change + change) % 2


def back(world):
    world.commit, world.change = 1, 0


def put(**new):
    return lambda world: [setattr(world, name, value(getattr(world, name))) for name, value in new.items()]


def workflow(verdict, note='', named=True, hidden=False):
    """The workflow ends for this commit.  It does not review again what it refused."""
    def end(world):
        world.clock += 1
        world.runs += ((world.sha(), world.clock, note),)
        parts = world.parts()
        digest = land.hashlib.sha256(json.dumps(sorted(parts.items())).encode()).hexdigest()
        if verdict and not any(' changes %s ' % digest in posted['body'] for posted in world.posted):
            names = [review.name_of(parts), review.held_to(parts, world.branch)] * named + [review.HIDDEN] * hidden
            world.post(review.BOT, 'So.\n<!-- %s: %s -->' % (review.MARK, ' '.join([verdict, digest, *names])))
            world.said += ((verdict, world.now()),) * (not hidden)
    return end


@pytest.fixture
def github(monkeypatch):
    """The tool with a world in place of GitHub, git and the disk.  Call it with a step of the tool and a world."""
    files, here = {}, types.SimpleNamespace(world=None, last='')

    class File(io.StringIO):
        def close(self):
            files[self.name] = self.getvalue()
            super().close()

    def opened(path, mode='r', **_):
        file = File(files.get(path, '') if mode == 'r' else '')
        file.name = path
        return file

    def ask(path, *_, **fields):
        world = here.world
        if path.endswith('/permission'):
            return {'permission': 'write'}
        if '/compare/' in path:
            return {'base_commit': {'sha': 'b'}, 'merge_base_commit': {'sha': 'b'}}
        if path.endswith('/reviews'):
            return world.post('ann', fields['body'])
        assert path.endswith('/merge')
        world.merged = fields['sha']
        return {'sha': 'f'}

    def every(path, _=None):
        world = here.world
        if path.endswith('/reviews'):
            return list(world.posted)
        runs = [(i, at, note) for i, (sha, at, note) in enumerate(world.runs, 1) if sha == world.sha()]
        if '/actions/runs' in path:
            return [{'id': i, 'path': '.github/workflows/review-and-merge.yml', 'head_repository': {'full_name': REPO}, 'conclusion': 'failure',
                     'html_url': 'run', 'run_started_at': '%03d' % at} for i, at, _ in runs]
        if path.endswith('/check-runs'):
            return [{'id': i, 'details_url': 'x/runs/%d/job' % i} for i, *_ in runs]
        return [{'title': world.runs[int(path.split('/')[-2]) - 1][2], 'message': 'Because.'}]

    def made(prefix):
        here.last = '/%d' % (len(files) + 1)
        return here.last

    monkeypatch.setattr(review, 'git', lambda *_: '')
    for name, value in {'ask': ask, 'every': every, 'open': opened, 'print': lambda *_, **__: None, 'unfit': lambda *_: [],
                        'tempfile': types.SimpleNamespace(mkdtemp=made)}.items():
        monkeypatch.setattr(land, name, value, raising=False)
    monkeypatch.setattr(review, 'gather', lambda *_: here.world.parts())
    for name in ('wait', 'objections', 'pause_after_reverts'):  # what they look at has nothing to do with the order
        monkeypatch.setattr(merge, name, lambda *_: None)

    def run(step, world, answer=None, text=None):
        here.world, here.last = world, ''
        if text:
            files[answer] = json.dumps(text)
        options = types.SimpleNamespace(step=step, answer=answer, wait=0, message=None, agreed=None, where='')
        try:
            getattr(land, step)(REPO, world.pull(), {**land.DEFAULTS, 'method': 'squash'}, options, *[False] * (step == 'finish'))
        except land.Leave:
            return ''
        return here.last
    run.about = lambda folder: files[folder + '/about.json']
    return run


def tried(github, most):
    def start(world):
        folder = github('start', world)
        if folder:
            world.answers = (*world.answers, (folder, world.now()))[-2:]

    def answer(verdict, which):
        def give(world):
            if len(world.answers) >= -which:
                folder, read = world.answers[which]
                before = len(world.posted)
                github('finish', world, folder + '/answer.json', {**FINE, 'verdict': verdict})
                world.said += ((verdict, read),) * (len(world.posted) - before)
        return give

    def other(number):
        return 1 - number
    events = {
        'push the same change': push, 'push another change': lambda world: push(world, 1), 'go back to the first commit': back,
        'edit the description': put(description=other), 'change a rule': put(rule=other),
        'go into another branch': put(branch=lambda name: 'dev' if name == 'main' else 'main'), 'that branch moves on': put(moved=other),
        'start': start, 'approve': answer('approve', -1), 'refuse': answer('changes', -1), 'approve in the older answer': answer('approve', -2),
        'finish': lambda world: github('finish', world),
        'the workflow approves': workflow('approve', 'Not merged'), 'the workflow approves and leaves it open': workflow('approve', 'Left open'),
        'an older workflow approves': workflow('approve', 'Not merged', named=False), 'the workflow refuses': workflow('changes'),
        'the workflow refuses and hides why': workflow('changes', hidden=True), 'the workflow ends without a review': workflow('')}

    def broken(world):
        if not world.merged:
            later = copy.copy(world)
            push(later)
            later.change = later.description = 9
            start(later)
            answer('approve', -1)(later)
            return [] if later.merged else [4]
        left = [note for sha, _, note in world.runs if sha == world.sha()][-1:] == ['Left open']
        refused = any(verdict == 'changes' and read[1:3] == world.now()[1:3] for verdict, read in world.said)
        return [1] * (world.merged != world.sha() or ('approve', world.now()) not in world.said) + [2] * refused + [3] * left

    def key(world):
        """A commit matters only as this one, the first or another, and a time only by what came before it."""
        def which(sha):
            return sha == world.sha(), sha == '%040d' % 1
        times = sorted([posted['submitted_at'] for posted in world.posted] + ['%03d' % at for _, at, _ in world.runs])
        return (world.merged == world.sha() if world.merged else None, world.now()[1:], world.moved, world.commit == 1,
                tuple((posted['body'].replace(world.sha(), '@'), which(posted['commit_id']), times.index(posted['submitted_at'])) for posted in world.posted),
                tuple((which(sha), times.index('%03d' % at), note) for sha, at, note in world.runs),
                tuple((json.loads(github.about(folder))['digest'], which(read[0]), read[1:]) for folder, read in world.answers),
                tuple((verdict, which(read[0]), read[1:]) for verdict, read in world.said))
    return every_order(World(), events, broken, lambda world: world.merged, key, most)


def test_no_order_of_events_merges_what_it_must_not(github):
    found, worlds = tried(github, int(os.environ.get('ORDERS', 4)))
    assert not found and worlds > 1000


@pytest.mark.parametrize('rule, order, fault', [
    (1, {'start', 'edit the description', 'approve'}, lambda patch: forget(patch, 'pull-request.md')),
    (1, {'the workflow approves', 'change a rule', 'finish'}, lambda patch: patch.setattr(review, 'held_to', lambda *_: 'rules')),
    (2, {'the workflow refuses', 'start', 'approve'}, lambda patch: patch.setattr(land, 'stands', lambda *_: False)),
    (3, {'the workflow approves and leaves it open', 'finish'}, lambda patch: patch.setattr(land, 'held', lambda *_: [])),
    (4, {'the workflow refuses'}, lambda patch: patch.setattr(land, 'stands', lambda *_: True))])
def test_it_finds_a_fault_that_was_put_in(github, monkeypatch, rule, order, fault):
    fault(monkeypatch)
    found, _ = tried(github, 3)
    assert (rule, order) in [(broken, set(events)) for broken, events in found]


def forget(patch, name):
    """The digest of what was read leaves this part out."""
    real = land.material

    def material(*args):
        parts, _, ends = real(*args)
        return parts, land.hashlib.sha256(json.dumps(sorted((k, v) for k, v in parts.items() if k != name)).encode()).hexdigest()[:16], ends
    patch.setattr(land, 'material', material)
