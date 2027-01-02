"""Reach the code host, in the same way for all of them.  What only one of them needs to know is in a file of its own here.

The tools speak one small language to every host: the calls of GitHub's REST API that are in CALLS below, with the fields that stand
there.  The file of another host answers these from its own API, so no tool has to change for it.  It is called as the host is in
CODE_HOST, and has

    NAME                                           what people call the host
    here(address)                                  whether this runs on that host, or the address of the clone's remote is there
    ask(path, method, fields)                      the answer, as JSON would give it.  `method` is None where a call only reads, or only makes
                                                   something new from `fields`.  In a path, `{owner}/{repo}` is the repository of the clone
    release(tag, commit, title, notes, files, draft, early)
                                                   make a release with the text in the file `notes`, and return its address.  With `draft` it
                                                   waits there until a person publishes it.  A host without drafts raises Nothing and makes
                                                   none.  `early` marks a pre-release.  Only the release action needs it

    LINK                                           a pattern for the address of an issue or a pull request there: its `owner/name`, and its number
    LONGEST, APART                                 how many signs the title of an issue and its text may have, and how many bytes the text, and how
                                                   many seconds to wait between two changes.  Only tools that write issues need them

and raises Failed if there is no answer, Missing if there is nothing at this path, and Nothing if the host has no such thing at all, as one
without workflows.  Then the tool goes on with what CALLS has for that, and says so, or stops if it cannot do without.

What merges depends on two of the answers, so they never say more than the host knows: `/merge` refuses if the pull request is not at the
commit `sha` any more, and a check or a status is only a `success` if it has passed.
"""
import functools
import importlib.util
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
R = 'repos/OWNER/NAME'
CALLS: dict[str, tuple[str, object]] = {  # the call: the fields that the tools read, and after a `:` those that they write, and the answer where a host has no such thing, or None if no tool can do without
    R: ('full_name private default_branch allow_squash_merge allow_merge_commit allow_rebase_merge', None),
    R + '/pulls/N': ('number title body state draft merged_at head.ref head.sha head.repo.full_name base.ref labels.name mergeable additions deletions', None),
    R + '/pulls/N/files': ('filename previous_filename', None),
    R + '/pulls/N/reviews': ('user.login state body commit_id submitted_at html_url : event commit_id body', None),
    R + '/pulls/N/merge': ('sha : sha merge_method commit_title commit_message', None),
    R + '/pulls?state=all': ('number state title body merged_at merge_commit_sha closed_at user.login head.ref head.sha head.repo.full_name base.ref', None),
    R + '/pulls?state=all&sort=updated&direction=desc': ('number updated_at', None),
    R + '/issues/N': ('number title body state html_url pull_request labels.name : title body state', None),
    R + '/issues/N/labels': ('name : labels', None),
    R + '/issues/N/comments': ('author_association body', []),
    R + '/issues': ('number html_url labels.name : title body labels', None),
    R + '/issues?state=all&labels=LABEL': ('number title state body html_url pull_request labels.name', None),
    R + '/commits?sha=BRANCH&since=TIME': ('commit.message', None),
    R + '/commits/SHA/pulls': ('number title body merged_at base.ref', None),
    R + '/commits/SHA/status': ('statuses.context statuses.state', None),
    R + '/commits/SHA/check-runs': ('check_runs.id check_runs.name check_runs.conclusion check_runs.details_url check_runs.app.slug check_runs.check_suite.id',
                                    {'check_runs': []}),
    R + '/check-runs/N/annotations': ('title message', []),
    R + '/actions/runs?head_sha=SHA': ('workflow_runs.id workflow_runs.workflow_id workflow_runs.name workflow_runs.path workflow_runs.conclusion '
                                       'workflow_runs.head_repository.full_name workflow_runs.run_started_at workflow_runs.html_url', {'workflow_runs': []}),
    R + '/actions/runs?branch=BRANCH': ('workflow_runs.id workflow_runs.status workflow_runs.html_url', {'workflow_runs': []}),
    R + '/actions/runs/N': ('workflow_id', {'workflow_id': None}),
    R + '/compare/BRANCH...SHA': ('status total_commits commits.commit.message base_commit.sha merge_base_commit.sha', None),
    R + '/collaborators/LOGIN/permission': ('permission', None),
    R + '/branches?protected=true': ('name', []),
    R + '/releases/tags/TAG': ('tag_name', None),
    R + '/releases': ('tag_name draft html_url', None),
}  # the audit, the budget and the search of what is published ask GitHub for more, because that is what they are about: what it protects, bills and keeps


class Failed(Exception):
    """Why the host gave no answer."""


class Missing(Failed):
    """The host says that there is nothing at this path."""


class Nothing(Failed):
    """The host has no such thing at all."""


@functools.lru_cache(None)
def load(path):
    spec = importlib.util.spec_from_file_location('host_' + os.path.basename(path)[:-3], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@functools.lru_cache(None)
def found(name, folder):
    """The file of the host with this name.  Without a name, the one that knows the place where this runs, in this folder."""
    known = {file[:-3]: os.path.join(HERE, file) for file in sorted(os.listdir(HERE)) if file.endswith('.py') and file != 'hosting.py'}
    if name:
        if name not in known:
            raise Failed('CODE_HOST names `%s`. There is a part for: %s.' % (name, ', '.join(known)))
        return load(known[name])
    done = subprocess.run(['git', 'config', '--get', 'remote.origin.url'], capture_output=True, text=True, cwd=folder)
    for path in known.values():
        if load(path).here(done.stdout.strip()):
            return load(path)
    raise Failed('Name your code host in the environment variable CODE_HOST, because nothing here tells which it is. There is a part for: %s.' % ', '.join(known))


def host():
    return found(os.environ.get('CODE_HOST', ''), os.getcwd())


def call(path):
    """What CALLS says about a path."""
    path = re.sub(r'[?&]per_page=100&page=\d+$', '', path)
    for shape, about in CALLS.items():
        if re.fullmatch(re.sub(r'\b[A-Z]+\b', '[^/&?]+', re.escape(shape)), path):
            return about
    raise KeyError('CALLS does not have %s' % path)


@functools.lru_cache(None)
def say(text):
    print(text, file=sys.stderr)


def ask(path, method=None, **fields):
    """What the host answers to one of CALLS."""
    try:
        return host().ask(path, method, fields)
    except Nothing:
        without = call(path)[1]
        if without is None:
            raise Failed('%s has nothing for %s, and this cannot do without it.' % (host().NAME, path))
        say('%s has nothing for %s, so this goes on without it.' % (host().NAME, path.partition('?')[0]))
        return without


def every(path, key=None):
    """All items of a list, which comes in pages of 100."""
    found, page = [], 1
    while True:
        got = ask('%s%sper_page=100&page=%d' % (path, '&' if '?' in path else '?', page))
        found += got[key] if key else got
        if len(found) < 100 * page:
            return found
        page += 1
