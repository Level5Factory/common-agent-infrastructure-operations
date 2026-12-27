#!/usr/bin/env python3
"""Stop private terms before they reach a repository or a page that others can read.  It never prints the term itself.

    leaks.py PATH ...               files, or folders of a git repository (what git ignores is left out); `-` reads a text
    leaks.py --history              all branches, tags and commits here: added lines, names, messages, authors and time zones
    leaks.py --push REMOTE URL      the same for what a push would add; for git's pre-push hook
    leaks.py --mark URL OUT PATH    one text; if nothing is found, OUT gets it with `= ` before each line that stands in the
                                    default branch of that public repository already, so that a reader can pass over it;
                                    an older OUT is taken away first

The private lists come from --list FILE, from LEAKS_LISTS (a path, or several as in PATH), or from `git config leaks.list`.
Ends with 0 when nothing was found, with 1 when something was, and with 2 when it could not check.
Python 3.11 or later and git.  See docs/leaks.md.
"""
import argparse
import bisect
import contextlib
import copy
import hashlib
import itertools
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from leaks_forms import ELSEWHERE, NOISE, Part, as_text, folded, forms, in_other_letters, mixed, opened, span  # noqa: E402
from leaks_keys import keys  # noqa: E402

KEY = 'what looks like a key, '
FAULT = 'the guard itself failed on it: %s'
PROC = '/proc'  # where Linux shows the programs that run
LONGEST = 60, 100000  # seconds for a text, and one more for so many letters
WORDS = ('re', 'term', 'zone', 'author', 'private', 'owner', 'public')  # a line that starts with one of these and a colon is not a plain term
GIT = ['git', '--no-replace-objects']
SOLID = ('[\u0e00-\u0eff\u1000-\u109f\u1100-\u11ff\u1780-\u17ff\u3005\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\U00020000-\U0003ffff]')
EDGE = re.compile(r'(?<![^\W_])|(?![^\W_])|(?<=%s)|(?=%s)' % (SOLID, SOLID))  # of a word; the letters above stand without spaces around a name
HUMP = re.compile(EDGE.pattern + r'|(?<=[a-z\d])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z]|v\d)|(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])')  # as in myToolRuns and tool2
BREAK = re.compile(r'(?<=[^\W_])([\W_]+)(?=[^\W_])|(?<=[a-z])(?=[A-Z])|(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])')  # between the words of a term
ALSO = {'\xe4': 'ae', '\xf6': 'oe', '\xfc': 'ue', '\xf8': 'oe', '\xe5': 'aa', '\xe6': 'ae', '\u0153': 'oe', '\xdf': 'ss', '\u03c3': '\u03c2', '\u03c2': '\u03c3'}  # as in addresses
ODD = re.compile(  # what hardly belongs to a term: quotes, brackets, signs of a pattern, a comma at an end, the start of an entry, a remark behind a dash or a colon
    r'["\u201c\u201d\u201e\xab\xbb`<>\[\]{}()|*?\\^$=;\t\uff0c\u3001]|\.\+|,(?!\d)|^(?:[-+\u2022]|\d+[.)])\s|^\'|\'$|\s(?://|--|[-\u2013\u2014])\s|[:\uff1a](?:\s|$)|^\w+\s*[:\uff1a](?!//)')
GAP = r'(?:[^\w\n]|_|\n(?![^\S\n]*\n))*+(?:[ts]m(?![^\W_])(?:[^\w\n]|_)*+)?'  # what may stand between two words of a term: no letters but the sign of a trade mark, and no empty line
PAGES = (  # what a code host shows behind orgs/acme/ and users/acme/, where no repository stands
    'actions|agents|announcement|attestations|audit-log|billing|blocks|campaigns|code-scanning|code-security|codespaces|copilot|dashboard|dependabot|discussions|domains?|events|'
    'external-groups?|failed_invitations|followers|following|gists|gpg_keys|hooks|hovercard|insights|installations?|interaction-limits|invitations|issue-types|issues|keys|members|'
    'memberships|migrations|orgs|outside_collaborators|packages|people|personal-access-tokens?|personal-access-token-requests|private-registries|projects|projectsV2|properties|'
    'public_members|pulls|received_events|repos|repositories|rulesets|secret-scanning|security|security-advisories|security-managers|settings|social_accounts|sponsoring|sponsors|'
    'sponsorships|ssh_signing_keys|starred|subscriptions|team-sync|teams')
# "owner": "acme", "repo": "tools", in any settings or code, and also GITHUB_OWNER=acme with GITHUB_REPO=tools on the next line
APART = r'["\'\s,;&}]+'
SETTING = r'(?:(?:export|const|let|var|val|env|set|final)\s+|\$env:)?(?:[a-z\d]{1,20}[_.-]){0,3}'
REPO, OWNER = r'(?:repo(?:sitor(?:y|ies))?s?(?:[_-]?name)?)', r'(?:(?:repo)?owner|org(?:ani[sz]ation)?|namespace|group)(?:[_-]?name)?'
IS = r'["\']?\s*[:=][^\S\n]*(?:\n[^\S\n]*(?=["\'[-]))?(?:[|>]-?\s+|-\s+|\[\s*)?'  # on the next line only a list or a string, because words there are a text
FIELD = r'%s(?:--repo(?:sitory)?[\s=]+|%s(?:%s|name|project)%s)["\']?' % (APART, SETTING, REPO, IS)
FIELD_BACK = r'%s(?:--(?:owner|org)[\s=]+|%s(?:%s|user)%s(?:\{[^{}]{0,200}["\']?login["\']?\s*:\s*)?)["\']?' % (APART, SETTING, OWNER, IS)


MERGED = re.compile(  # what stands before the name of a branch in the message that git or its host writes for a merge
    r'(?:^|\W)Merged? (?:pull request #\d+ from |in |(?:remote-tracking )?branch(?:es)? (?:(?:\'[^\'\n]*\')?(?:, | and ))*\'(?:[\w.-]+/)?'
    r'|(?:pull request|(?:remote-tracking )?(?:branch(?:es)?|commits?|tags?) \').* into \'?)$')


class Unchecked(Exception):
    """Something could not be checked, so nothing may pass."""


class TooLong(Unchecked):
    pass


@contextlib.contextmanager
def no_longer(seconds):
    """Stop what takes longer, also in the middle of a search, so that no text keeps a push waiting.  Windows has no such clock."""
    def stop(*_):
        raise TooLong('it takes too long')

    if not hasattr(signal, 'setitimer') or threading.current_thread() is not threading.main_thread():
        yield
        return
    before = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def fault(e):
    place = traceback.extract_tb(e.__traceback__)[-1]
    return '%s in %s, line %s' % (type(e).__name__, os.path.basename(place.filename), place.lineno)


def run(*args, given=None, **more):
    """Git with these arguments.  Where it is sent to another folder (-C), the repository there counts, and not the one that git
    names in the environment of a hook."""
    env = {k: v for k, v in os.environ.items() if args[0] != '-C' or k not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_PREFIX')}
    return subprocess.run([*GIT, *args], capture_output=True, input=given, env={**env, 'LC_ALL': 'C', **more})


def git(*args, given=None):
    r = run(*args, given=given)
    if r.returncode:
        raise Unchecked('git %s: %s' % (args[0], text_of(r.stderr).strip()))
    return r.stdout


def branches_of(remote, name=None):
    """[object, name] for each branch and tag that is at this address, and at no other: a line `url.<other>.insteadOf` in the settings
    would send the question to a mirror, and the push not.  So it goes to an invented address, which stands for the real one here only, because
    git replaces an address once.  What the settings say about the remote of this name holds for its address too."""
    first = int(os.environ.get('GIT_CONFIG_COUNT') or 0)
    more = [('url.%s.insteadOf' % remote, 'leaks://destination')] + [('http.proxy', value) for value in settings('remote.%s.proxy' % name)[-1:] if name]
    program = ['--upload-pack=' + value for value in settings('remote.%s.uploadpack' % name)[-1:] if name]
    env = {'GIT_CONFIG_%s_%d' % (kind, n): one for n, pair in enumerate(more, first) for kind, one in zip(('KEY', 'VALUE'), pair)}
    r = run('ls-remote', *program, '--', 'leaks://destination', **env, GIT_CONFIG_COUNT=str(first + len(more)))
    if r.returncode:
        raise Unchecked('git ls-remote: %s' % text_of(r.stderr).strip())
    return [row.split(None, 1) for row in r.stdout.splitlines()]


def command_of_push():
    """(the words behind `push` of the `git push` that runs above this one, or None if there is none; whether this computer shows them
    as they were typed).  Git tells its hook nothing of `-o`, which a server may show, nor of a branch that it then refuses."""
    number, exact = os.getppid(), True
    while number:
        try:
            with open('%s/%d/cmdline' % (PROC, number), 'rb') as f:
                words = f.read().split(b'\0')[:-1]
            with open('%s/%d/stat' % (PROC, number), 'rb') as f:
                number = int(f.read().rpartition(b')')[2].split()[1])
        except OSError:
            exact = False
            try:  # no Linux; here the borders between the words are lost.  Behind a `=` all is the title of that column, so each has its own -o
                row = subprocess.run(['ps', '-ww', '-o', 'ppid=', '-o', 'args=', '-p', str(number)], capture_output=True).stdout.split(None, 1)
                number, words = int(row[0]), row[1].split()
            except (OSError, ValueError, IndexError):
                break
        if words and re.fullmatch(rb'git(?:\.exe)?', os.path.basename(words[0])) and b'push' in words:
            return [typed(word) for word in words[words.index(b'push') + 1:]], exact
    return None, exact


def settings(name):
    r = run('config', '--get-all', name)
    if r.returncode not in (0, 1):  # 1 says that nothing is set
        raise Unchecked('git config: %s' % text_of(r.stderr).strip())
    return typed(r.stdout).split('\n')[:-1]


OPTION = re.compile(r'(?s)--pu[a-z-]*(?:=(.*))?|-[a-zA-Z46]*?o(.*)')  # git knows a long one by its first letters
WHOLE = (('--all', 'refs/heads/*'), ('--branches', 'refs/heads/*'), ('--tags', 'refs/tags/*'), ('--mirror', 'refs/*'))


def wishes(words, remote):
    """(the texts behind `-o`, what is to go where, or None if it only deletes) of a `git push` with these words.  A colon alone
    stands for every name that both sides have."""
    options, places, flags, rest = [], [], [], iter(words or [])
    for word in rest:
        option = OPTION.fullmatch(word)
        if option:
            options.append(option[1] or option[2] or next(rest, ''))
        elif len(word) > 3 and any(name.startswith(word) for name in ('--repo', '--exec', '--receive-pack', '--recurse-submodules')):
            next(rest, '')
        elif word == 'tag':
            places.append('refs/tags/' + next(rest, ''))
        elif word.startswith('-'):
            flags += [word] if word.startswith('--') else ['--delete'] if 'd' in word else []
        else:
            places.append(word)
    asks = {name for name in ('--delete', *dict(WHOLE)) for flag in flags if flag[2:] and name.startswith(flag)}  # git knows them by their first letters
    if '--delete' in asks:
        return options, None
    places = places[1:] + [place for name, place in WHOLE if name in asks]
    if words is None:  # it may be anything
        places = [':']
    if not places:
        mirror = run('config', '--type=bool', '--get', 'remote.%s.mirror' % remote).stdout.strip() == b'true'
        places = ['refs/*'] if mirror else settings('remote.%s.push' % remote) or {'matching': [':'], 'nothing': []}.get(''.join(settings('push.default')[-1:]), ['HEAD'])
    return options, places


def fits(pattern, name):
    """Whether this place of a push, such as refs/heads/*, stands for the name."""
    start, star, end = pattern.partition('*')
    return name.startswith(start) and name.endswith(end) and len(name) >= len(start + end) if star else name == pattern


def text_of(data):
    return tidy(as_text(data)[0])


def typed(data):
    """As it stands there, so that git gets the same bytes again: `text_of` puts a letter and its accent together."""
    return data.decode('utf-8', 'surrogateescape')


def bytes_of(text):
    """A name that `text_of` read, in the two ways in which it may have stood there: `as_text` takes a byte that is no UTF-8 for a letter of Latin-1."""
    return {text.encode('utf-8', 'surrogateescape'), b''.join(c.encode('latin-1' if '\x7f' < c < '\u0100' else 'utf-8', 'surrogateescape') for c in text)}


def tidy(text):
    """The text in one form, whatever editor wrote it: plain line ends, and each letter as one sign."""
    return unicodedata.normalize('NFC', re.sub('\r+\n|\r', '\n', text))


def inside_of(folder):
    """The way from the root of the repository to this folder, with a `/` at its end; nothing where there is no repository."""
    r = run('-C', folder, 'rev-parse', '--show-prefix')
    if r.returncode and b'not a git repository' not in r.stderr:
        raise Unchecked('%s: %s' % (folder, text_of(r.stderr).strip()))
    return os.fsdecode(r.stdout).removesuffix('\n')


def content(path):
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError as e:
        raise Unchecked('%s: %s' % (path, e.strerror)) from e


# ---- the lists --------------------------------------------------------------------------------------------------------
class List:
    """One organization's private terms, and what else it asks of a commit."""

    def __init__(self, number, path, data=None):
        self.name, self.terms, self.zones, self.authors, self.homes, self.owners, self.public = 'list %d' % number, [], [], [], [], [], []
        self.written = {}  # each term as it stands in the list
        self.rough = {}  # for each term with other letters than plain ones: how that word looks in small letters, whatever its code
        try:
            data = content(path) if data is None else data
        except Unchecked as e:  # without its path, which may hold a term
            raise Unchecked('%s cannot be read: %s' % (self.name, e.__cause__.strerror)) from e
        if ELSEWHERE.fullmatch(data) or re.match(rb'\s*(?:<[!?a-zA-Z]|[{\[]\s*")', data) or re.fullmatch(rb'\s*[45]\d\d:? [A-Z][^\n]*\s*', data):
            raise Unchecked('%s is no list, but what a server or Git LFS gave in its place' % self.name)
        if b'\0' in data:
            raise Unchecked('%s holds zero bytes, so it is damaged, or not in UTF-8' % self.name)
        try:
            lines = re.split('\r\n|\r|\n', data.decode('utf-8-sig'))
        except ValueError as e:
            raise Unchecked('%s is not in UTF-8' % self.name) from e
        for n, line in enumerate(lines, 1):
            line = unicodedata.normalize('NFC', trimmed(line) or line.strip())
            if not line or line.startswith('#'):
                continue
            word, colon, rest = line.partition(':')
            word = word.strip().lower()
            if not colon or word not in WORDS:
                word, rest = 'term', line
                if ODD.search(line):  # it would never be found, and nobody would know
                    raise Unchecked('%s, line %d looks like more than a term: write one on each line, without quotes or a remark, `re:` before a pattern, and `term:` '
                                    'before a term that is meant as it stands' % (self.name, n))
            try:
                self.add(n, word, rest.strip())
            except re.error as e:
                raise Unchecked('%s, line %d is not a regular expression' % (self.name, n)) from e
        self.of, owners = {n for n, _ in self.owners}, {owner.lower() for _, owner in self.owners}
        for n, name in self.public:
            if name.partition('/')[0].lower() not in owners:
                raise Unchecked('%s, line %d names a public repository of an owner that has no `owner:` line' % (self.name, n))
        for n, owner in self.owners:  # each of its repositories that is not named as public, also one that is newer than the list
            public = [name.partition('/')[2] for _, name in self.public if name.partition('/')[0].lower() == owner.lower()]
            self.terms.append((n, of_owner(owner, public), max(re.findall('[a-z0-9]+', owner.lower()), key=len, default=''), None))
            if not owner.isascii():
                self.rough[n] = roughly(owner)
        if not (self.terms or self.zones or self.authors):
            raise Unchecked('%s asks for nothing' % self.name)
        found = {term for _, term, _ in Search([self]).hits('\n\n'.join(self.written.values()))}
        for n in self.written:
            if '%s, line %d' % (self.name, n) not in found:
                raise Unchecked('%s, line %d is not found where it stands as it is written here: use `re:`' % (self.name, n))

    def add(self, n, word, rest):
        if not rest:
            raise Unchecked('%s, line %d is empty after `%s:`' % (self.name, n, word))
        if re.search(r'\s#', rest):  # it would become a part of the term, which then is never found
            raise Unchecked('%s, line %d has a comment at its end: give that a line of its own, and write [#] in a pattern' % (self.name, n))
        if word in ('re', 'author') and any(unicodedata.category(c) in ('Cf', 'Zs') and c != ' ' for c in rest):
            raise Unchecked('%s, line %d has a sign in its pattern that nobody sees' % (self.name, n))
        if word == 'zone':
            if not re.fullmatch(r'[+-]\d{4}', rest):
                raise Unchecked('%s, line %d needs a time zone such as +0000' % (self.name, n))
            self.zones.append(rest)
        elif word == 'author':  # an address may have a plus in it, which is a sign of its own in a pattern
            self.authors.append(re.compile('(?:%s)|%s' % (rest, re.escape(rest)), re.I))
        elif word == 'owner':
            if not re.fullmatch(r'[\w-][\w.-]*', rest):
                raise Unchecked('%s, line %d needs only the name of an owner, such as acme' % (self.name, n))
            self.owners.append((n, rest))
        elif word == 'public':
            rest = rest.removeprefix('@').removesuffix('.git')
            if not re.fullmatch(r'[\w.-]+/[\w.-]+', rest):
                raise Unchecked('%s, line %d needs an owner and a name, such as acme/tools' % (self.name, n))
            self.public.append((n, rest))
        elif word == 'private':
            self.homes.append(address(rest))
            if len(self.homes[-1]) < 2:
                raise Unchecked('%s, line %d needs an owner and a name, such as acme/tools' % (self.name, n))
        elif word == 'term':  # not inside a longer word, and `Blue Heron` is also blue-heron and BlueHeron
            self.written[n] = rest
            signs = {c: folded(c).strip('\0') for c in rest if not c.isalnum() and len(folded(c)) > 3}  # one sign for a word, such as the one for a number
            rest = ''.join(' %s ' % signs[c] if signs.get(c, 'TM') not in ('TM', 'SM') else ' ' if c in signs else c for c in rest).strip()
            rest = ''.join(folded(c) if c.isalpha() and re.search(r'[^\w\0]', folded(c)) else c for c in rest)  # a letter that is an apostrophe, or has one in it
            plain = NOISE.sub('', ''.join(c for c in rest if folded(c) != '\0')).rstrip('.,;: \u00ae\u00a9')
            plain = plain.rstrip('/') or plain  # the end of an address
            split = BREAK.split(plain)
            words = [''.join(map(letter, word)) if place % 2 == 0 else word for place, word in enumerate(split)]
            if not ''.join(words[::2]):
                raise Unchecked('%s, line %d holds nothing that can be seen' % (self.name, n))
            for place, between in enumerate(words[1::2]):
                numbers = split[place * 2][-1:].isdigit() and split[place * 2 + 2][:1].isdigit()  # 10.0.0.7 is not 10007
                words[place * 2 + 1] = r'[\W_]' if numbers and between == '.' else r'[\W_]?' if between in (None, '.') else '(?:%s|%s)' % (FIELD, GAP) if '/' in between else GAP
            turned = '|%s,\\s*%s' % (words[2], words[0]) if len(words) == 3 and ' ' in plain else ''  # Smith, Ann
            if '/' in split[1::2]:  # the name first, and then its owner
                at = split.index('/')
                turned = '|%s%s%s' % (''.join(words[at + 1:]), FIELD_BACK, ''.join(words[:at]))
            if others := [word for word in split[::2] if not word.isascii()]:
                self.rough[n] = roughly(max(others, key=len))
            key = max(re.findall(r'[^\W_]+', re.sub(r'\(\?:.*?\)|\\.', ' ', '\n'.join(words[::2]))), key=len, default='')
            self.terms.append((n, re.compile(''.join(words) + turned), key, EDGE if len(re.findall(r'[^\W_]', plain)) < 4 else HUMP))  # a short one stands within too many names in code
        else:
            pattern = re.compile(rest, re.I | re.M)
            if pattern.search(''):
                raise Unchecked('%s, line %d fits everything' % (self.name, n))
            self.terms.append((n, pattern, '', None))
            if not rest.isascii():
                self.rough[n] = pattern

    def accented(self):
        """The same list with only those terms that hold more than plain letters.  Other signs, such as a long dash, stand for a gap in each code."""
        other = copy.copy(self)
        other.terms = [term for term in self.terms if term[0] in self.rough]
        return other

    def hides(self, url):
        """Whether this is a private repository of an owner that the list names."""
        return any(m.lastgroup != 'public' for n, term, _, _ in self.terms if n in self.of for m in term.finditer('/'.join(address(url))))

    def keeps(self, url):
        """Whether the terms may go to this repository, because it is one of the private ones that the list names: as the
        whole address, or without a host, which would have a dot."""
        parts = address(url)
        return any(home == parts or home == parts[1:] and '.' not in home[0] for home in self.homes)


def trimmed(line):
    """Without what stands at its ends and shows nothing, such as the mark that some editors put at the start of a file."""
    seen = [n for n, c in enumerate(line) if not c.isspace() and unicodedata.category(c) != 'Cf']
    return line[seen[0]:seen[-1] + 1] if seen else ''


def letter(sign):
    """A pattern for one letter of a term, as `folded` gives it from either case, and as it is written without its accent."""
    if sign.isascii():
        return re.escape(sign.lower())
    ways = {folded(way).replace('\0', '').lower() for way in (sign, sign.lower(), sign.upper())} | {ALSO.get(sign.lower(), '')}
    return '(?:%s)' % '|'.join(map(re.escape, sorted(ways - {''}, key=len, reverse=True)))


def of_owner(owner, public):
    """A pattern for the name of each repository of this owner.  Where it is a public one, the group `public` holds it and the path behind it."""
    owner = re.escape(owner)
    ends = r'(?:\.wiki)?(?:\.git|\.svg)?(?!_*[^\W_]|-+\w|\.\w)'
    known = '(?:%s)%s' % ('|'.join(map(re.escape, public)), ends) if public else r'(?!)'
    name = r'(?!%s)[\w.-]*\w' % known
    value = name + r'(?![\w.-]*[:/(])'  # an address, owner/name or a call is no name; the first two are found as what they are
    page = '|'.join(r'(?<=%s/%s/)' % (word, owner) for word in ('orgs', 'users', 'organizations', 'sponsors'))
    start = r'(?:(?<![^\W_])(?<![^\W_]-)(?<!\.)|(?<=\.\.)|(?<=\.github\.))'  # my-acme and git.acme are others, but com.github.acme is this one
    between = r'(?:/| / |(?<=\\%s)\\{1,2}(?!\.|u[\da-f]{4}|x[\da-f]{2})|(?<=\.github\.%s):|\.git(?:hub|lab)\.io/)' % (owner, owner)
    packages = r'(?:orgs|users)/%s/packages(?:/[\w-]+/(?:package/|(?!package/))|[^\s"\'<>]{0,200}[?&]repo_name=)' % owner

    def next_to(key):  # in code, a word without quotes is a variable
        return r'(?:["\'][\s;&}]*,[\s,;&}]*["\']?%s%s["\']?\s*[:=]\s*(?:\[\s*)?["\']|(?!["\'][\s;&}]*,)%s%s%s%s["\']?)' % (SETTING, key, APART, SETTING, key, IS)

    def before(key, whose, bare):  # the name first
        whose = r'%s%s%s(?:\{[^{}]{0,200}["\']?login["\']?\s*:\s*)?' % (APART, SETTING, whose + IS)
        return r'(?<![a-z])%s%s(?:["\']%s["\']%s["\']?%s)%s(?![\w.-]*\w)' % (key, IS, value, whose, '|%s%s(?!["\'])' % (value, whose) if bare else '', owner)
    return re.compile('|'.join((
        r'(?P<public>%s%s/%s(?:/(?!@|[\w-]+\.[a-z]+/)[\w.~+-]*)*)' % (start, owner, known),
        r'%s%s%s(?!(?:%s)(?:%s)(?![\w.-]))%s' % (start, owner, between, page, PAGES, name),
        packages + name,
        r'%s%s(?:%s|%s--repo(?:sitory)?[\s=]+["\']?)%s' % (start, owner, next_to(REPO), APART, value),
        r'(?<![a-z])%s%s["\']?%s%s%s' % (OWNER, IS, owner, next_to('(?:name|project)'), value),
        r'(?<![a-z])owner["\']?\s*:\s*\{[^{}]{0,200}["\']login["\']\s*:\s*["\']%s["\'][^{}]{0,200}%s(?:name|%s)%s["\']%s' % (owner, APART, REPO, IS, value),
        before(REPO, OWNER, True), before('name', 'owner', False))), re.I)


def roughly(word):
    return re.compile(''.join(re.escape(sign) if sign.isascii() else '(?:%s|%s)' % (re.escape(sign), letter(sign)) for sign in word.lower()))


def address(url):
    """The parts of a repository's address: https://me@git.example/acme/tools.git and git@git.example:acme/tools are the same."""
    url = re.sub(r'^(\w+://)([^/@]*@)?([^/:]+):\d+(?=/|$)', r'\1\3', url.strip().lower())  # the port, which is a folder where no scheme stands before
    return [p for p in re.split(r'[/:]+', re.sub(r'^(\w+://)?([^/@]*@)?|(\.wiki)?(\.git)?/*$', '', url)) if p]


def names_of(data):
    """The names that git gives to a file with this content; it may use either kind."""
    return [kind(b'blob %d\0' % len(data) + data).hexdigest() for kind in (hashlib.sha1, hashlib.sha256)]


def tells_owners(path):
    """Whether an owner may stand in this path: behind a host, as in vendor/git.example/acme/tools, or behind an `@`, as in
    node_modules/@acme/tools.  Elsewhere it is often a folder with that name."""
    return bool(re.search(r'\w\.[a-z]+/|(?:^|/)@', path))


def of_no_repository(text, place):
    """Whether the name of an owner at this place is only that of a folder in a line with which a diff names a file, or the start of a
    branch in a message that git or its host wrote."""
    first, last = max(0, place - 10000), place + 10000  # farther than two paths can reach, so that a long line costs no time
    start, end = text.rfind('\n', first, place) + 1, text.find('\n', place, last)
    row, above = text[start or first:end if end >= 0 else last].removeprefix('= '), text[first:max(start - 1, first)].rpartition('\n')[2].removeprefix('= ')
    if re.match(r'diff --(?:git|cc|combined) |--- a/|\+\+\+ b/', row) or re.match('(?:rename|copy) (?:from|to) ', row) and re.match(r'similarity index \d+%|(?:rename|copy) from ', above) \
            or re.match('Binary files .* differ$', row):
        return not tells_owners(row)
    return bool(MERGED.search(text[max(start, first, place - 1000):place]))


def only_glued(found, owned, rows):
    """Whether this is a public repository with the next word right behind it, because a form of the text leaves out what stands between them there.
    Where the text puts the two together itself, as in 'acme/tools' + '-x', it is the name that comes out of it."""
    places = [*owned.finditer(rows)]
    if any(m.lastgroup != 'public' and m[0].lower() == found for m in places):
        return False
    for m in places:
        name = '/'.join(m[0].lower().split('/')[:2])
        if m.lastgroup == 'public' and found.startswith(name) and not re.match(r'["\'`]\s*(?:\+|\|\||\.|&|<>|\\?\n?\s*["\'`][-_.])', rows[m.end():m.end() + 50]):
            words, rest = re.findall(r'[^\W_]+', folded(rows[m.end():m.end() + 1000]).lower()), re.sub(r'[\W_]+', '', found[len(name):])
            if any(''.join(words[n:n + many]) == rest for n in range(len(words)) for many in (1, 2, 3)):
                return True
    return False


def shortest(found):
    """Without a place of several lines where the same term stands in fewer of them too, because then the others add nothing to it."""
    places = {}
    for order, n, first, last, term in found:
        places.setdefault((order, n, term), []).append((first, last))
    for (order, n, term), spans in places.items():
        spans.sort()
        for first, last in spans:
            begin, end = bisect.bisect_left(spans, (first, first)), bisect.bisect_right(spans, (last, last))
            if first == last or not any(spans[at] != (first, last) and spans[at][1] <= last for at in range(begin, end)):
                yield order, n, first, last, term


def by_chance(text, start, end):
    """Whether a short term stands within a long word that looks random, as in a hash.  There each of them comes up now and then."""
    if end - start > 5:
        return False
    word = re.search(r'[A-Za-z0-9]*\Z', text[max(0, start - 60):start])[0] + text[start:end] + re.match(r'[A-Za-z0-9]*', text[end:end + 60])[0]
    return len(word) > 20 and mixed(word)


def lists(given, needed=True):
    paths = given or [p for p in os.environ.get('LEAKS_LISTS', '').split(os.pathsep) if p]
    if not paths:
        r = subprocess.run(['git', 'config', '--type=path', '--get-all', 'leaks.list'], capture_output=True, text=True)
        if r.returncode not in (0, 1):  # 1 says that nothing is set
            raise Unchecked('git config: %s' % r.stderr.strip())
        paths = r.stdout.splitlines()
    if not paths and needed:
        raise Unchecked('there is no list of private terms: give --list, LEAKS_LISTS or `git config leaks.list`')
    return [List(n, p) for n, p in enumerate(paths, 1)]


def unfit(text, known):
    """Where a text that is about to be published holds a term of these lists, what looks like a key, or what cannot be read.
    Other tools call this."""
    found, closed = [], []
    Search(known).parts(text.encode('utf-8', 'replace'), found, closed)
    return list(dict.fromkeys(['the text%s: %s' % (place, term) for place, term, _ in found] + ['the text%s: cannot be read, %s' % (place, why) for place, why, _ in closed]))


# ---- what is found ----------------------------------------------------------------------------------------------------
class Search:
    def __init__(self, known, url=None):
        self.all = known  # none of their terms is shown, also where a list does not hold
        self.rules = [ls for ls in known if not (url and ls.keeps(url))]
        self.accented, self.hidden = ([ls for ls in map(List.accented, some) if ls.terms] for some in (self.rules, self.all))
        self.found, self.closed, self.objects, self.known, self.sizes = {}, {}, None, {}, {}  # a dict keeps the order, and each finding once
        self.met, self.near = set(), {}  # the words of all texts so far, and the terms that each of a few may belong to
        self.ways, self.seen = {}, None  # where folders lie in their repository, and the files that somebody has looked at
        self.began, self.told = time.monotonic(), 0
        self.here, self.there = set(), set()  # the commits and tags of the destination that this clone has, and all that is in them
        self.moved = {}  # for a merge the files that only a parent has
        self.notes, self.gaps = [], []  # what helps to understand a finding, and what nobody looked at

    def note(self, what):
        self.found[what] = True

    def looked(self, names):
        """Whether somebody has looked at the file or commit with one of these names, and says that it holds nothing private."""
        if self.seen is None:
            self.seen = set(run('config', '--get-all', 'leaks.seen').stdout.decode().split())
        return bool(self.seen & set(names))

    def hits(self, text, rules=None, binary=False, unread=None, until=None):
        """(line, which term, the whole line or lines) for each place where a private term or a key stands; once for each line.
        In a file that is no text a code of three letters comes up by chance.  Somebody has to look at such a file anyway.
        `unread` gets what `forms` cannot read, and that the time was up.  What was found until then counts.  Several texts of one
        file share the time `until` which they may take."""
        text = unicodedata.normalize('NFC', text)
        rules, found = self.rules if rules is None else rules, set()
        try:
            with no_longer(max(until - time.monotonic(), 0.01) if until else LONGEST[0] + len(text) // LONGEST[1]):
                self.compare(text, rules, found, binary, unread)
        except TooLong as e:
            if unread is None:
                raise
            unread.append((1, str(e), None))
        rows, before = text.split('\n'), None
        for order, n, first, last, term in sorted(shortest(found)):
            if (order, n, first) != before:
                before = order, n, first
                yield first, term, '\n'.join(rows[first - 1:last])

    def compare(self, text, rules, found, binary, unread):
        rows = glued = None
        for number, (form, lines) in enumerate(itertools.chain([(text, None)], forms(text, unread))):  # the text as it is only for the regular expressions
            if number and lines is None and form == text:
                continue
            low, ends = form.replace('\u0130', 'I').lower(), None  # the only letter that becomes two
            near = self.likely(low)
            terms = ((a, n, *m.span(), '%s, line %d' % (ls.name, n), term if n in ls.of else None) for a, ls in enumerate(rules) for n, term, word, edge in ls.terms
                     if (not word or word in near) and not (binary and edge is EDGE) for m in term.finditer(low if edge else form)
                     if (edge.match(form, m.start()) and edge.match(form, m.end()) and not by_chance(form, *m.span()) if edge
                         else n not in ls.of or m.lastgroup != 'public' and not of_no_repository(form, m.start())))
            for order, n, start, end, term, owned in itertools.chain(terms, ((len(rules), 0, start, end, KEY + whose, None) for start, end, whose in keys(form))):
                ends = [m.start() for m in re.finditer('\n', form)] if ends is None else ends
                first, last = (bisect.bisect_left(ends, place) for place in (start, end))
                first, last = (span(lines[first])[0], span(lines[last])[1]) if lines else (first + 1, last + 1)
                if owned:
                    rows, glued = (text.split('\n'), {}) if rows is None else (rows, glued)
                    what = first, last, form[start:end].lower()
                    if what not in glued:
                        glued[what] = only_glued(what[2], owned, '\n'.join(rows[first - 1:last + 1]))
                    if glued[what]:
                        continue
                found.add((order, n, first, last, term))

    def likely(self, text):
        """The longest words of the terms that may stand in the text.  Most words of a text were in others before, so this is fast."""
        words = set(re.findall(r'[^\W_]+', text))
        if len(self.met) > 1 << 20:  # enough to remember
            self.met, self.near = set(), {}
        new = words - self.met
        if new:
            together = '\n'.join(new)
            for term in {word for ls in self.all for _, _, word, _ in ls.terms if word and word in together}:
                for word in new:
                    if term in word:
                        self.near.setdefault(word, set()).add(term)
            self.met |= new  # not before, because the clock may stop this in between
        return set().union(*(self.near[word] for word in words & self.near.keys()))

    def alive(self, done, of):
        """After ten seconds, and then twice as long each time, say that it still works: who sees nothing starts it again."""
        if time.monotonic() - self.began > 10 << self.told:
            self.told += 1
            print('leaks: still reading, %d of %d done' % (done, of), file=sys.stderr, flush=True)

    def look(self, data, *names):
        """What stands in a file and in all that is packed into it: (place, which term, the whole line of the file itself or None),
        and (place, why) for what cannot be read.  Neither that nor a key counts if somebody has looked at the file, which goes by
        its hash, or by these names."""
        found, closed = [], []
        try:
            self.parts(data, found, closed)
        except Unchecked:
            raise
        except Exception as e:  # nobody thought of such a file; somebody has to look at it
            closed.append(('', FAULT % fault(e), data))
        if closed or any(term.startswith(KEY) for _, term, _ in found):
            whole = [*names, *names_of(data)]
            if self.looked(whole):
                return [(place, term, line) for place, term, line in found if not term.startswith(KEY)], []
            found = [(place, '%s (%s)' % (term, whole[0]) if term.startswith(KEY) else term, line) for place, term, line in found]
            closed = [(place, '%s (%s)' % (why, names[0])) for place, why, names in ((place, why, whole if what is data else names_of(what)) for place, why, what in closed) if not self.looked(names)]
        return found, closed

    def parts(self, data, found, closed):
        try:
            with no_longer(LONGEST[0] + len(data) // LONGEST[1]):
                parts = [*opened(data)]
        except TooLong as e:
            parts = [Part('', as_text(data)[0], str(e), data, data)]
        until = time.monotonic() + LONGEST[0] + sum(len(part.text) for part in parts) // LONGEST[1]
        for number, part in enumerate(parts):
            if number and time.monotonic() > until:
                closed.append(('', 'it takes too long to look at all that is packed there', data))
                break
            try:
                self.part(number, part, until, found, closed)
            except Exception as e:  # nobody thought of such a file; somebody has to look at it, and the other parts still count
                closed.append(('', FAULT % fault(e), data))

    def part(self, number, part, until, found, closed):
        name = text_of(part.name.encode('utf-8', 'surrogateescape'))
        within = ', in %s' % (self.shown(name, 'a file with such a name') or 'what is packed there') if number else ''
        unread = []
        closed += [(within, part.why, part.data)] if part.why else []
        if name:
            found += [(within, term, None) for _, term, _ in self.hits(name, unread=unread, until=until)]
            for other, asian in in_other_letters(part.name.encode('utf-8', 'surrogateescape')):
                if rules := self.rules if asian else self.accented:
                    found += [(within, term, None) for _, term, _ in self.hits(tidy(other), rules, unread=unread, until=until)]
        there = [*self.hits(tidy(part.text), binary=bool(part.why), unread=unread, until=until)]
        if (self.accented or not part.why) and not (part.raw.isascii() and b'\x1b$' not in part.raw):
            known = {(line, term) for line, term, _ in there}
            for text, asian in in_other_letters(part.raw):
                all_of_them = asian and not part.why  # there, a plain term may stand between other letters without a space
                if time.monotonic() < until and (all_of_them or (text := self.narrowed(text, bool(part.why)))):  # if there is no time, `unread` has it already
                    more = self.hits(tidy(text), self.rules if all_of_them else self.accented, binary=bool(part.why), unread=unread, until=until)
                    there += [(line, term, whole) for line, term, whole in more if (line, term) not in known]
        found += [('%s:%d' % (within, line), term, None if number else whole) for line, term, whole in there]
        closed += [('%s:%d' % (within, line), why, part.data if more is None else more) for line, why, more in unread]

    def narrowed(self, text, binary):
        """What is worth a search of a text that was read in the letters of another code.  Most codes lack the letters of a term.  Bytes
        that are no text make letters in each code, so there it is only the lines around the longest word of the term as it is written."""
        low = text.lower()
        rough = [ls.rough[n] for ls in self.accented for n, *_ in ls.terms]
        if not binary:
            signs = {sign for pattern in rough for sign in pattern.pattern if not sign.isascii()}
            return text if any(sign in low for sign in signs) or any(pattern.flags & re.I for pattern in rough) else ''  # a pattern of the list may name none
        found = [m.start() for pattern in rough for m in pattern.finditer(low)]
        if not found:
            return ''
        ends = [m.start() for m in re.finditer('\n', low)]
        lines = {n + more for n in {bisect.bisect_left(ends, at) for at in found} for more in range(-2, 3)}  # the other words of the term may stand there
        return '\n'.join(row if n in lines else '' for n, row in enumerate(text.split('\n')))

    def read(self, name):
        """The kind and the content of a git object."""
        if self.objects is None:
            self.objects = subprocess.Popen([*GIT, 'cat-file', '--batch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.objects.stdin.write(name.encode() + b'\n')
        self.objects.stdin.flush()
        head = self.objects.stdout.readline().decode().split()
        if len(head) != 3:
            raise Unchecked('an object is missing: %s' % name)
        return head[1], self.objects.stdout.read(int(head[2]) + 1)[:-1]

    def close(self):
        if self.objects:
            self.objects.communicate()

    def name(self, path, where=None):
        """The path as it may be shown.  With `where` it is a new name, so a term in it is a finding."""
        but = self.folders(path)
        shown = self.shown(path, '', but) or self.shown('/'.join(self.shown(part, '***', but) for part in path.split('/')), '(a file with such a name)', but)
        if where is not None:
            self.say(bytes_of(path), '%s, its name%s' % (shown, where), but=but)
        return shown

    def folders(self, path):
        """The terms that don't count in this path, because a folder is often named like an owner."""
        return () if tells_owners(path) else {'%s, line %d' % (ls.name, n) for ls in self.all for n, _ in ls.owners}

    def shown(self, text, instead, but=()):
        """The text, if no term stands in it but these, also none that only shows in the letters of another code."""
        others = [(tidy(way), self.all if asian else self.hidden) for data in bytes_of(text) for way, asian in in_other_letters(data)] if not text.isascii() else []
        return instead if any(term not in but for hits in (self.hits(text, self.all), *(self.hits(way, rules) for way, rules in others if rules)) for _, term, _ in hits) else text

    def data(self, data, path):
        found, closed = self.look(data)
        for place, term, _ in found:
            self.note('%s%s: %s' % (path, place, term))
        for place, why in closed:
            self.closed['%s%s: cannot be read, %s' % (path, place, why)] = True

    def say(self, ways, where, *names, but=()):
        """Look at what stands in no file, such as a message or a name, in each of the ways in which its bytes can be read."""
        for data in sorted(ways):
            found, closed = self.look(data, *names)
            for term in dict.fromkeys(term for _, term, _ in found if term not in but):
                self.note('%s: %s' % (where, term))
            for _, why in closed:
                self.closed['%s: cannot be read, %s' % (where, why)] = True

    def object(self, data, where, name):
        """A commit or an annotated tag as git keeps it: who, when, and the message."""
        head, _, message = data.partition(b'\n\n')
        code = re.search(rb'(?m)^encoding (.+)$', head)
        ways = {data}
        if code:
            try:
                ways.add(('%s\n\n%s' % (head.decode(code[1].decode(), 'replace'), message.decode(code[1].decode()))).encode())
            except (LookupError, UnicodeError):
                if not self.looked([name]):
                    self.closed['%s, its message or who made it: cannot be read, it is in letters of another code than it says (%s)' % (where, name)] = True
        # and git takes what is no UTF-8 for Latin-1
        self.say(ways.union(*(bytes_of(text_of(way)) for way in ways)), where + ', its message or who made it', name)
        # the merge of a signed tag keeps that tag too, with a space before each line; its message starts after a line of one space
        head = re.sub(r'(?m)^ $(\n .*)*', '', text_of(head))
        for who, zone in re.findall(r'(?m)^(?:author|committer| ?tagger) (.*?)(?: -?\d+ ([+-]\d+))?$', head):
            for ls in self.rules:
                if ls.zones and zone not in ls.zones:
                    self.note('%s: a time zone that %s does not allow' % (where, ls.name))
                if ls.authors and not any(a.fullmatch(who) for a in ls.authors):
                    self.note('%s: an author or committer that %s does not allow' % (where, ls.name))

    def files(self, paths):
        for path in paths:
            if path == '-':
                self.data(sys.stdin.buffer.read(), 'the text')
                continue
            if not os.path.isdir(path):
                folder, name = os.path.split(path)
                if folder not in self.ways:
                    self.ways[folder] = inside_of(folder or '.')
                self.file(content(path), path, self.ways[folder] + name)
                continue
            above = inside_of(path)
            names = [name for name in git('-C', path, 'ls-files', '-z', '--cached', '--others', '--exclude-standard').split(b'\0') if name]
            if not names and any(files for folder, _, files in os.walk(path) if '.git' not in folder.split(os.sep)):
                raise Unchecked('git ignores all that is in %s, so nothing looked at it: name its files, as in %s' % (path, os.path.join(path, '*')))
            left = sum(row[:2] == b'S ' for row in git('-C', path, 'ls-files', '-z', '-t', '--cached').split(b'\0'))
            if left:
                self.gaps.append('this sparse checkout leaves files out, %d in all, so nothing looked at them.  To get them: git sparse-checkout disable' % left)
            for done, name in enumerate(names):
                self.alive(done, len(names))
                inside = os.path.join(path, os.fsdecode(name))
                if os.path.islink(inside):  # git keeps where it leads, and not what is there
                    data = os.fsencode(os.readlink(inside))
                elif os.path.isfile(inside):
                    data = content(inside)
                else:  # a submodule, or deleted and not committed yet
                    continue
                self.file(data, inside, above + os.fsdecode(name))

    def file(self, data, path, name):
        """The name is what may leave; the path may lead there through folders of this computer."""
        name = text_of(os.fsencode(name))
        shown = self.name(name, '')
        self.data(data, self.shown(text_of(os.fsencode(os.path.normpath(path))), name) if shown == name else shown)

    def commits(self, revisions):
        """The commits that `git rev-list` gives for the revisions, each by itself, so that what came and went counts too."""
        names = revisions and git('rev-list', '--stdin', given=('\n'.join(revisions) + '\n').encode())
        if not names:
            return
        for commit in names.decode().split():
            self.object(self.read(commit)[1], 'commit ' + commit[:12], commit)
        # for each commit the files that differ from all of its parents (-c): `:modes objects letters`, and the path
        rows, changes, gone = iter(git('diff-tree', '--stdin', '-r', '-c', '--root', '--raw', '-z', '--no-renames', given=names).split(b'\0')), [], {}
        for row in rows:
            if not row.startswith(b':'):
                commit = text_of(row)
                continue
            path, parents = text_of(next(rows)), len(row) - len(row.lstrip(b':'))
            fields = text_of(row[parents:]).split()
            before = [thing for thing, mode in zip(fields[parents + 1:], fields[:parents]) if mode not in ('000000', '160000')]
            if fields[parents] in ('000000', '160000'):  # deleted, or a submodule
                gone.setdefault(commit, {}).update({thing: path for thing in before})
            changes.append((commit, path, fields[parents], fields[-2], before, set(fields[-1]) == {'A'}, parents))
        for done, (commit, path, mode, thing, before, added, parents) in enumerate(changes):
            self.alive(done, len(changes))
            if added:
                self.name(path, ' in commit ' + commit[:12])
            if mode not in ('000000', '160000'):  # a file that the same commit takes away elsewhere may have moved here
                self.change(thing, before, path, commit, gone.get(commit, {}) if added else {}, parents)

    def change(self, new, old, path, commit, gone, parents):
        """A term counts if its line is in none of the versions before, and what cannot be read if none of them holds the same."""
        if new in old or new in gone:
            return
        found, closed = self.known_look(new)
        if not (found or closed) or new in self.theirs():
            return
        if parents > 1:  # one side may have moved the file that the other side changed
            gone = self.lost(commit)
        old, shown, where = old + self.alike(new, path, gone), self.name(path), ' in commit ' + commit[:12]
        before = ['\n%s\n' % text_of(self.read(t)[1]) for t in old] if found else []
        seen = {why for t in old for _, why in self.known_look(t)[1]} if closed else ()
        for place, term, whole in found:
            if whole is None or not (any('\n%s\n' % whole in text for text in before) or any((term, whole) == one[1:] for t in old for one in self.known_look(t)[0])):
                self.note('%s%s%s: %s' % (shown, place, where, term))
        for place, why in closed:
            if why not in seen:
                self.closed['%s%s%s: cannot be read, %s' % (shown, place, where, why)] = True

    def theirs(self):
        """The files that the destination of a push has already, in any commit and place.  To list them takes a while, so only where something was found."""
        if self.there is None:
            self.there = set(text_of(git('rev-list', '--objects', '--no-object-names', '--missing=allow-any', '--stdin', given=b'\n'.join(self.here) + b'\n')).split()) if self.here else set()
        return self.there

    def lost(self, commit):
        """{file: its path} for what a parent of this merge has and the merge has not."""
        if commit not in self.moved:
            self.moved[commit] = {}
            for parent in git('rev-list', '--no-walk', '--parents', commit).decode().split()[1:]:
                rows = iter(git('diff-tree', '-r', '--raw', '-z', '--no-renames', '--diff-filter=D', parent, commit).split(b'\0')[:-1])
                self.moved[commit].update({text_of(row).split()[2]: text_of(path) for row, path in zip(rows, rows) if not row.startswith(b':160000')})
        return self.moved[commit]

    def alike(self, new, path, gone):
        """Which of the files that the same commit takes away may be the new one, in another place and changed: those with the same name, and
        those of about the same size, a few of each.  To look at all of them would take long where a large folder goes away."""
        if not gone:
            return []
        if more := [thing for thing in {new, *gone} if thing not in self.sizes]:
            self.sizes.update(zip(more, map(int, git('cat-file', '--batch-check=%(objectsize)', given='\n'.join(more).encode() + b'\n').split())))
        nearest = sorted(gone, key=lambda thing: abs(self.sizes[thing] - self.sizes[new]))
        return [thing for thing in nearest if gone[thing].rpartition('/')[2] == path.rpartition('/')[2]][:8] + nearest[:8]

    def known_look(self, thing):
        if thing not in self.known:
            self.known[thing] = self.look(self.read(thing)[1])
        return self.known[thing]

    def reference(self, name, thing, new=True):
        """A branch or tag by its name, if that is new; the commit that it leads to, or None."""
        if new:
            self.say(bytes_of(name), 'the name of a branch or tag', but=self.folders(name))  # often acme/topic, and refs/remotes/acme/main
        inner = thing
        kind, data = self.read(inner)
        while kind == 'tag':
            self.object(data, 'a tag', inner)
            inner = data.split(None, 2)[1].decode()
            kind, data = self.read(inner)
        if kind == 'blob':  # such as the key of somebody who signs
            self.data(data, 'the file behind a tag')
        elif kind != 'commit' and not self.looked([inner]):
            self.closed['a tag: cannot be read, a %s without a commit (%s)' % (kind, inner)] = True
        return thing if kind == 'commit' else None

    def history(self):
        """Every branch and tag of this clone, and where it stands now."""
        if git('rev-parse', '--is-shallow-repository').strip() != b'false':
            raise Unchecked('older commits are missing in this clone: get them with `git fetch --unshallow`')
        for remote in text_of(git('remote')).split():
            try:
                away = self.missing(branches_of(git('remote', 'get-url', remote).decode('utf-8', 'surrogateescape').rstrip('\n'), remote))
            except Unchecked:
                away = 'nobody knows how many'
            if away:
                self.gaps.append("%s branches or others of %s are not here, so nothing looked at them.  "
                                  "To get them: git fetch %s '+refs/*:refs/remotes/%s/all/*'" % (away, *[self.shown(remote, 'REMOTE')] * 3))
        rows = self.own('')
        here = run('rev-parse', '-q', '--verify', 'HEAD')  # it ends with 1 where there is no commit yet
        if here.returncode not in (0, 1):
            raise Unchecked('git rev-parse: %s' % text_of(here.stderr).strip())
        self.commits([thing for thing in [self.reference(name, thing) for thing, name in rows] if thing] + here.stdout.decode().split())

    def push(self, remote, url, rows):
        """What git tells its pre-push hook: `<local ref> <local object> <remote ref> <remote object>` in each row.

        Only the destination says what it has already.  The branches that this clone remembers may be those of another
        repository, if the address of the remote was changed."""
        if not self.rules:  # each list has this repository among its private ones
            return
        words, exact = command_of_push()
        options, places = wishes(words, remote)
        if options and not exact:  # nobody knows where a text ends
            options = [' '.join(words[next(n for n, word in enumerate(words) if OPTION.fullmatch(word)):])]
        for text in settings('push.pushOption') + options:
            self.say(bytes_of(text), 'an option of the push (-o)')
        if words is None:
            self.gaps.append('this computer does not show the command that pushes, so nothing looked at what stands behind its -o')
        sent = [row.rsplit(' ', 3) for row in rows if row]  # the first may be `HEAD^{/some words}`, as it was typed
        there = branches_of(url, remote)
        at = {text_of(name): thing.decode() for thing, name in there}
        others = [] if places is None else self.untold(places, at, sent, exact)
        if places is not None and not sent:  # nothing is new, or another program in the hook has read git's lines before this one
            self.notes.append('git named nothing that it sends, so every branch and tag that is only here was looked at')
        elif others:
            self.notes.append('git did not say that it sends %s.  It may send the commits even where it refuses the branch, so they were looked at too'
                              % ', '.join(self.shown(name, 'a branch') for name, _ in others))
        behind = self.missing(there, b'refs/heads/')
        self.there = None  # to be asked for
        wanted = [self.reference(name, ours, name not in at) for name, ours in [(name, ours) for _, ours, name, _ in sent if ours.strip('0')] + others]
        if any(wanted):
            if behind:
                self.notes.append('the destination has newer commits than this clone knows.  After `git fetch` only yours count')
            self.commits([thing for thing in wanted if thing] + ['^' + commit.decode() for commit in self.here])

    def untold(self, places, at, sent, exact):
        """[name, object] for what the push was asked to send and git said nothing about: it is there already, or git refuses it.
        If git said nothing at all, for every branch and tag."""
        found, own, told = [], self.own(''), {name for _, _, name, _ in sent}
        for place in places:
            before, colon, goal = place.removeprefix('+').rpartition(':')  # as git does it, because `HEAD^{/fix: typo}` has one too
            asked, goal = (before, goal) if colon else (goal, '')
            source, goal = (text_of(name.encode('utf-8', 'surrogateescape')) for name in (asked, goal))
            if '*' in source and source[0] != '^':
                found += [(name, thing) for thing, name in own if fits(source, name) and not any(fits(other[1:], name) for other in places if other[0] == '^')]
            elif not source and colon and not goal:  # and nothing before the colon, but something behind it, takes a branch away
                found += [(name, thing) for thing, name in own if name in at and name not in told and run('merge-base', '--is-ancestor', at[name], thing).returncode]
            elif source and source[0] != '^':
                thing, _, kind = text_of(git('cat-file', '--batch-check=%(objectname) %(objecttype)', given=asked.encode('utf-8', 'surrogateescape') + b'\n')).strip().rpartition(' ')
                here = run('symbolic-ref', '-q', 'HEAD').stdout.decode().strip() if source == 'HEAD' else ''
                if kind != 'missing':
                    found.append((goal or here or source, thing))
                elif exact:  # git has looked at it before
                    raise Unchecked('the push names a branch that is not here')
                else:  # the words are not the ones that were typed
                    self.gaps.append('this computer does not show where a word of the command ends, so nothing looked at %s, which it seems to name' % self.shown(source, 'a branch'))
        if not sent:
            found += [(name, thing) for thing, name in own if name.startswith(('refs/heads/', 'refs/tags/'))]
        known = {*at.values(), *(ours for _, ours, _, _ in sent)}
        return [(name, thing) for name, thing in dict.fromkeys(found) if thing not in known]

    def own(self, start):
        """[object, name] for each of the names here that start this way."""
        return [row.split(' ', 1) for row in text_of(git('for-each-ref', '--format=%(objectname) %(refname)')).split('\n') if ' ' in row and row.partition(' ')[2].startswith(start)]

    def missing(self, there, start=b''):
        """How many of these branches and others lead to an object that this clone doesn't have.  `here` gets those that it has."""
        r = run('cat-file', '--batch-check', given=b''.join(thing + b'\n' for thing, _ in there), GIT_NO_LAZY_FETCH='1')  # a clone with a filter would get each of them now
        if r.returncode:
            raise Unchecked('git cat-file: %s' % text_of(r.stderr).strip())
        rows = r.stdout
        self.here |= set(re.findall(rb'(?m)^(\w+) (?:commit|tag) ', rows))
        away = set(re.findall(rb'(?m)^(\w+) missing$', rows))
        return sum(thing in away for thing, name in there if name.startswith(start))

    def mark(self, url, text):
        """The text with two signs more before each line: `= ` if the same line, or the same behind the sign of a diff, is public already."""
        if any(ls.keeps(url) or ls.hides(url) for ls in self.all) or any(self.hits(url, self.all)) or not re.match(r'(?:https?|file)://[^/@]*/|/', url):
            raise Unchecked('--mark needs the https address, or the folder, of a public repository, without a name or a password in it')
        with tempfile.TemporaryDirectory() as empty:  # as somebody whom it doesn't know: without a password, and at this very address
            env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_CONFIG', 'GIT_ASKPASS', 'SSH_ASKPASS', 'GIT_DIR'))}
            more = [(name, value) for name in ('http.proxy', 'http.sslCAInfo') for value in settings(name)[-1:]]
            for n, (name, value) in enumerate(more):  # not as words of the command, which others on this computer can see
                env.update({'GIT_CONFIG_COUNT': str(len(more)), 'GIT_CONFIG_KEY_%d' % n: name, 'GIT_CONFIG_VALUE_%d' % n: value})
            asked = subprocess.run(['git', 'ls-remote', '--', url, 'HEAD'], cwd=empty, capture_output=True, env={
                **env, 'HOME': empty, 'XDG_CONFIG_HOME': empty, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CEILING_DIRECTORIES': os.path.dirname(empty),
                'GIT_TERMINAL_PROMPT': '0', 'LC_ALL': 'C'})
        main = asked.stdout.decode().split()[:1]
        if asked.returncode or not main:
            raise Unchecked('nobody but you can read the repository for --mark, or it is empty or away')
        if run('cat-file', '-e', main[0]).returncode:
            raise Unchecked('the newest commit of the repository for --mark is missing here: get it with `git fetch`')
        rows = [row.split(None, 3) for row in git('ls-tree', '-r', '-z', '--full-tree', main[0]).split(b'\0') if row]
        public = {line for row in rows if row[1] == b'blob' for line in text_of(self.read(row[2].decode())[1]).split('\n') if line.strip()}
        return ''.join(('= ' if line in public or line[:1] in ('+', '-', ' ') and line[1:] in public else '  ') + line + '\n' for line in text.split('\n'))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--list', action='append', metavar='FILE', help='a list of private terms; may be given several times')
    ap.add_argument('--history', action='store_true')
    ap.add_argument('--push', nargs=2, metavar=('REMOTE', 'URL'))
    ap.add_argument('--mark', nargs=2, metavar=('URL', 'OUT'))
    ap.add_argument('paths', nargs='*', metavar='PATH')
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # the name of a file may hold letters that the screen doesn't know
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    if sum(map(bool, (a.history, a.push, a.paths))) != 1:
        ap.error('give paths, --history or --push')
    if a.mark and (len(a.paths) != 1 or os.path.isdir(a.paths[0]) or os.path.realpath(a.paths[0]) == os.path.realpath(a.mark[1])):
        ap.error('--mark needs one text, and another file for OUT')
    search = Search([])
    try:
        if a.mark and os.path.isfile(a.mark[1]):  # nobody is to take an older one for this one
            if not all(line[:2] in (b'', b'= ', b'  ') for line in content(a.mark[1]).split(b'\n')):
                raise Unchecked('--mark puts nothing in the place of a file that it did not write')
            if os.path.islink(a.mark[1]):
                open(a.mark[1], 'w').close()
            else:
                os.remove(a.mark[1])
        search = Search(lists(a.list), a.push and a.push[1])
        if a.mark:
            data = sys.stdin.buffer.read() if a.paths == ['-'] else content(a.paths[0])
            search.data(data, 'the text')
            if not search.found and (not search.closed or only_named(search)):
                marked = search.mark(a.mark[0], text_of(data))
                with open(a.mark[1], 'w', encoding='utf-8') as f:
                    f.write(marked)
        elif a.paths:
            search.files(a.paths)
        elif a.history:
            search.history()
        else:
            search.push(*a.push, text_of(sys.stdin.buffer.read()).split('\n'))
        code = tell(search)
    except Exception as e:  # also one that nobody thought of: what was not looked at must not pass
        why = str(e) if isinstance(e, (Unchecked, OSError)) else 'the guard itself failed, ' + fault(e)
        print('leaks: not checked: %s' % search.shown(why, 'the reason holds a private term'), file=sys.stderr)
        code = 2
    finally:
        search.close()
    return code


def only_named(search):
    """Whether what cannot be read holds nothing up here.  If the guard itself failed on it, it always does."""
    return not any(FAULT % '' in what for what in search.closed) and run('config', 'leaks.unread').stdout.strip() == b'name'


def tell(search):
    """Print what was found, and what to do about it; the code to end with."""
    alike = {}
    for what in [*search.found, *search.closed]:
        alike.setdefault(re.sub(r':\d+', '', what), []).append(what)
    try:
        for same in alike.values():
            print('\n'.join(same[:5] + ['  and %d more lines like the last one' % (len(same) - 5)] * (len(same) > 5)), flush=True)
    except BrokenPipeError:  # whoever reads it has seen enough, as with `| head`
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    keys_among = sum(KEY in what for what in search.found)
    notes = search.gaps + (search.notes if search.found or search.closed else [])
    if search.found:
        notes.append('%d found' % len(search.found) + ('.  The number after a list is the line in it' if len(search.found) > keys_among else ''))
        if any(re.search(r'(?:^| in )commit [0-9a-f]{12}', what) for what in search.found):
            notes.append('git keeps what a later commit takes away, so change the commits that are named: git commit --amend, or git rebase')
    if keys_among:
        notes.append('take a key out, and have it replaced if it was real.  If it is only for a test: git config --add leaks.seen NAME, for the name in brackets')
    if search.closed:
        notes.append('look at what cannot be read.  If it holds nothing private: git config --add leaks.seen NAME, for the name in brackets')
    for note in notes:
        print('leaks: %s.' % note, file=sys.stderr)
    return 1 if search.found else 2 if search.closed and not only_named(search) else 0


if __name__ == '__main__':
    sys.exit(main())
