#!/usr/bin/env python3
"""Look for private terms in what already stands in a repository on GitHub, beside its files.  It never prints the term itself.

    published.py OWNER/REPO           what people see there now: issues, pull requests, reviews, comments, releases, labels, the wiki and
                                      what the repository says about itself
    published.py OWNER/REPO --past    what was replaced or deleted and can still be read: commits that no branch holds any more, names of
                                      deleted branches, and the runs of workflows with their logs

The private lists are those of leaks.py: --list FILE, which may be given several times, LEAKS_LISTS, or `git config leaks.list`.
Ends with 0 when nothing was found, with 1 when something was, and with 2 when nothing was found but not everything could be read.
Reads only.  Python 3.11 or later, git and gh.  See docs/published.md.
"""
import argparse
import concurrent.futures
import contextlib
import json
import os
import re
import sys
import tempfile
import unicodedata

for near in ((), ('hosts',)):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), *(('..', *near) if near else ())))
import hosting  # noqa: E402
import leaks  # noqa: E402

github = hosting.found('github', '')
FULL = 100  # as many items as a page can have: after a shorter one there is none
# a colour, or the address of a link, as programs write them for a terminal
TERMINAL = re.compile(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b\n]*(?:\x07|\x1b\\)|[ -/]+[0-~]|(?![\[\]])[0-~])')
# gh's own password, and no other helper beside it that would store it
SIGNED_IN = ('-c', 'credential.helper=', '-c', 'credential.helper=!gh auth git-credential')
AT_ONCE = 6  # runs whose logs are asked for at the same time; GitHub refuses whoever asks too fast
NEXT = re.compile(r'(?im)^link:.*[?&](after=[^&>]+)[^>]*>; rel="next"')


class Published:
    def __init__(self, known, name):
        self.known, self.name = known, name
        self.url = 'https://%s/%s' % (os.environ.get('GH_HOST', 'github.com'), name)
        self.search = leaks.Search(known, self.url)
        self.unread = {}  # as with what is found, a dict keeps the order, and each place once

    # ---- asking and noting -------------------------------------------------------------------------------------------
    def read(self, path, *options):
        return github.read(*options, 'repos/%s%s' % (self.name, path))

    def each(self, path, what, key=None):
        """All items of a list.  Where GitHub has nothing at the path, the list counts as not read, and the rest goes on."""
        page = 1
        while page:
            try:
                got = json.loads(self.read('%s%sper_page=%d&page=%d' % (path, '&' if '?' in path else '?', FULL, page)))
            except hosting.Missing as e:
                self.skip(what, e)
                return
            got = got[key] if key else got
            yield from got
            page = page + 1 if len(got) == FULL else 0

    def skip(self, what, why):
        self.unread[self.search.shown('%s: %s' % (what, ' '.join(str(why).split())), self.search.shown(what, 'a place whose name holds a private term'))] = True

    def place(self, kind, item):
        """Where something stands, as an address to open.  That of a release holds its tag, so the number stands in for one with a term."""
        return self.search.shown('%s %s' % (kind, item.get('html_url') or item['id']), '%s %s' % (kind, item['id']))

    def text(self, where, *texts):
        self.look('\n'.join(t or '' for t in texts).encode('utf-8', 'surrogatepass'), where)

    def look(self, data, where):
        """Search a text as it stands, and once more as people see it: a colour or a sign without width can hide where a word begins."""
        text = leaks.text_of(data)
        seen = TERMINAL.sub('', text)
        if not seen.isascii():
            seen = ''.join(c for c in seen if unicodedata.category(c) != 'Cf')
        for one in dict.fromkeys((text, seen)):
            self.search.text(one, where)

    # ---- commits -----------------------------------------------------------------------------------------------------
    @contextlib.contextmanager
    def bare(self):
        """An empty repository of its own, which all calls of git in here use, those of the leak guard too."""
        before = dict(os.environ)
        with tempfile.TemporaryDirectory() as folder:
            os.environ.update(GIT_DIR=folder, GIT_TERMINAL_PROMPT='0')
            os.environ.pop('GIT_WORK_TREE', None)
            try:
                leaks.git('init', '-q', '--bare')
                yield
            finally:
                os.environ.clear()
                os.environ.update(before)

    def fetch(self, address, *wanted):
        """Why git did not bring these, or nothing if it did.  Where git knows no password for GitHub, gh gives it its own."""
        r = leaks.run(*SIGNED_IN, 'fetch', '-q', '--no-tags', '--no-auto-gc', address, *wanted)
        return leaks.text_of(r.stderr).strip() or 'git gave no reason' if r.returncode else ''

    def commits(self, before=''):
        """Search every commit that was fetched."""
        search = leaks.Search(self.known, self.url)
        try:
            search.commits(sorted(set(leaks.git('for-each-ref', '--format=%(objectname)').decode().split())))
        finally:
            search.close()
        self.search.found.update(dict.fromkeys(before + what for what in search.found))

    # ---- what stands there now -----------------------------------------------------------------------------------------
    def now(self):
        about = json.loads(self.read(''))
        self.text('the description of the repository', about.get('description'))
        self.text('the homepage of the repository', about.get('homepage'))
        self.text('the topics of the repository', *about.get('topics') or [])
        for label in self.each('/labels', 'the labels'):
            self.text('a label of the repository', label['name'], label.get('description'))
        for stone in self.each('/milestones?state=all', 'the milestones'):
            self.text(self.place('milestone', stone), stone.get('title'), stone.get('description'))
        for issue in self.each('/issues?state=all', 'the issues and pull requests'):
            where = '%s #%d' % ('pull request' if issue.get('pull_request') else 'issue', issue['number'])
            self.text(where + ', title', issue.get('title'))
            self.text(where + ', description', issue.get('body'))
            self.text(where + ', labels', *(label.get('name') for label in issue.get('labels') or []))
        for pull in self.each('/pulls?state=all', 'the branches and reviews of pull requests'):
            self.text('pull request #%d, name of its branch' % pull['number'], (pull.get('head') or {}).get('ref'))
            for review in self.each('/pulls/%d/reviews' % pull['number'], 'the reviews of pull request #%d' % pull['number']):
                self.text(self.place('review', review), review.get('body'))
        for path, on in (('/issues/comments', 'an issue or pull request'), ('/pulls/comments', 'a line'), ('/comments', 'a commit')):
            for comment in self.each(path, 'each comment on %s' % on):
                self.text(self.place('comment on %s' % on, comment), comment.get('body'))
        for release in self.each('/releases', 'the releases'):
            where = self.place('release', release)
            self.text(where + ', tag and title', release.get('tag_name'), release.get('name'))
            self.text(where + ', text', release.get('body'))
            for asset in release.get('assets') or []:
                self.text(where + ', name of a file', asset.get('name'), asset.get('label'))
        if about.get('has_wiki', True):
            self.wiki()

    def wiki(self):
        with self.bare():
            why = self.fetch(self.url + '.wiki.git', '+refs/heads/*:refs/past/heads/*')
            # a wiki without a page is not there for git, just as one that it may not read; where it may read the code, it is the first
            if 'not found' in why and not leaks.run(*SIGNED_IN, 'ls-remote', '-q', self.url + '.git').returncode:
                return
            if why:
                self.skip('the wiki', why)
            self.commits('the wiki, ')

    # ---- what stood there once -----------------------------------------------------------------------------------------
    def activity(self):
        """What GitHub remembers of each push and deleted branch.  This list says itself where its next page starts."""
        after = ''
        while after is not None:
            head, _, body = self.read('/activity?per_page=%d%s' % (FULL, after), '-i').partition('\n\n')
            yield from json.loads(body)
            more = NEXT.search(head)
            after = '&' + more[1] if more else None

    def past(self):
        names, stood = {}, set()
        try:
            for push in self.activity():
                ends = [sha for sha in (push['after'], push['before']) if sha.strip('0')]  # all zeros: the branch was made or deleted
                stood.update(ends)
                names.setdefault(push['ref'], ends[0][:12] if ends else 'no commit')
        except hosting.Missing as e:
            self.skip('the list of pushes', e)
        for name, sha in names.items():
            for _, term, _ in self.search.hits(name):
                self.search.note('the name of a branch that stands or stood at %s: %s' % (sha, term))
        self.replaced(stood)
        runs = list(self.each('/actions/runs', 'the runs of workflows', 'workflow_runs'))
        with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
            for start in range(0, len(runs), FULL):  # so that no more logs than those of these runs are held at a time
                some = runs[start:start + FULL]
                if len(runs) > FULL:
                    print('published: %d of %d runs are read' % (start, len(runs)), file=sys.stderr, flush=True)
                for run, jobs in zip(some, pool.map(self.jobs, some)):
                    self.text(self.place('run', run), run.get('name'), run.get('display_title'), run.get('head_branch'))
                    for job, log in jobs:
                        self.text(self.place('job', job), job.get('name'), *(step.get('name') for step in job.get('steps') or []))
                        self.log(self.place('the log of job', job), job, log)
        for artifact in self.each('/actions/artifacts', 'the artifacts', 'artifacts'):
            if not artifact.get('expired'):
                run = (artifact.get('workflow_run') or {}).get('id')
                self.text('the name of an artifact of run %s' % run, artifact.get('name'))
                self.skip('artifact %d of run %s' % (artifact['id'], run), 'this does not look into archives, so open it yourself')

    def jobs(self, run):
        """The jobs of a run, each with its log, or with why there is none."""
        got = []
        for job in self.each('/actions/runs/%d/jobs?filter=all' % run['id'], self.place('the jobs of run', run), 'jobs'):
            try:
                got.append((job, self.read('/actions/jobs/%d/logs' % job['id'])))
            except hosting.Missing as e:
                got.append((job, e))
        return got

    def log(self, where, job, log):
        if isinstance(log, str):
            self.look(log.encode('utf-8', 'surrogateescape'), where)
            return
        idle = job.get('conclusion') == 'skipped' or job.get('conclusion') == 'cancelled' and job.get('steps') == []  # it never began
        if 'HTTP 410' not in str(log) and not idle:  # 410: GitHub deleted it, as it does after some time
            self.skip(where, log)

    def replaced(self, stood):
        """The commits of all branches and pull requests, and those where a branch stood before."""
        with self.bare():
            # a pull request from a fork has its commits on no branch here
            why = self.fetch(self.url + '.git', '+refs/heads/*:refs/past/heads/*', '+refs/pull/*/head:refs/past/pull/*')
            if why:
                self.skip('the commits of branches and pull requests', why)
            missing = sorted(stood - set(leaks.git('rev-list', '--all').decode().split()))
            for start in range(0, len(missing), FULL):
                some = ['%s:refs/past/commits/%s' % (sha, sha) for sha in missing[start:start + FULL]]
                for one in some if self.fetch(self.url + '.git', *some) else ():  # one that is gone stops the others too
                    why = self.fetch(self.url + '.git', one)
                    if why:
                        self.skip('commit ' + one[:12], 'GitHub names it and does not hand it out: %s' % why)
            self.commits()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('repository', metavar='OWNER/REPO')
    ap.add_argument('--past', action='store_true', help='what was replaced or deleted, in place of what stands there now')
    ap.add_argument('--list', action='append', metavar='FILE', help='a list of private terms; may be given several times')
    a = ap.parse_args(argv)
    if not re.fullmatch(r'[\w-]+/(?!\.\.?$)[\w.-]+', a.repository, re.A):
        ap.error('name the repository as OWNER/REPO')
    there = None
    try:
        there = Published(leaks.lists(a.list), a.repository)
        if not there.search.rules:
            print('published: each list names this repository as one where its terms may stand, so there is nothing to look for.', file=sys.stderr)
        elif a.past:
            there.past()
        else:
            there.now()
    except (leaks.Unchecked, hosting.Failed, OSError, ValueError, LookupError, TypeError, AttributeError) as e:
        why = str(e) if isinstance(e, (leaks.Unchecked, hosting.Failed, OSError)) else 'GitHub answered in a form that this does not know (%s)' % type(e).__name__
        if there is None:
            print('published: not checked: %s' % why, file=sys.stderr)
            return 2
        there.skip('the rest, because it stopped here', why)
    for what in there.search.found:
        print(what)
    for what in there.unread:
        print('published: not checked: %s' % what, file=sys.stderr)
    if there.search.found:
        print('published: %d found.  The number is the line in the private list.' % len(there.search.found), file=sys.stderr)
    return 1 if there.search.found else 2 if there.unread else 0


if __name__ == '__main__':
    sys.exit(main())
