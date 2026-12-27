"""The other forms in which a term or a key can stand: other spellings, encoded text, and what lies inside files.  For leaks.py."""
import binascii
import bisect
import bz2
import codecs
import collections
import functools
import html
import io
import itertools
import lzma
import re
import struct
import tarfile
import unicodedata
import zipfile
import zlib

DEPTH, DEEPEST, LARGEST, MOST = 4, 8, 1 << 28, 20000  # how often a file and a text may be wrapped, and how much and how many files may come out of it


# ---- a text -----------------------------------------------------------------------------------------------------------
# Every line of a form knows which lines of the text it is made of, so that a place in one is a place in the other.
SEAM = '\uffff'  # stands where the end of a line was, if what stood on both sides of it belongs together
NOISE = re.compile(  # what steers a terminal, such as its colours, and what no screen shows
    r'(?:\x1b\[[0-?]*[ -/]*[@-~]|\x1b[()*+][0-9A-Z]|\x1b\]8;;(?:\x1b\\|\x07)|[\0-\x08\x0b\x0c\x0e-\x1f\x7f])+')
STRUCK = re.compile(r'(.)\x08(?=\1)|_\x08')  # bold and underlined words in a page of `man`
FILLERS = '\u115f\u1160\u3164\uffa0'
ALIKE = str.maketrans(  # letters of other alphabets that look like these, and the signs that a word processor writes
    'авекмнорстухіјѕԁԛԝһӏАВЕКМНОРСТУХІЈЅԌοανρτυικχΑΒΕΖΗΙΚΜΝΟΡΤΥΧıɑɡɩłøđŁØĐ\u2010\u2012\u2013\u2014\u2015\u2212\u2018\u2019\u02bb\u02bc\u2032\u2044\u2215\u29f8',
    'abekmhopctyxijsdqwhlABEKMHOPCTYXIJSGoavptuikxABEZHIKMNOPTYXiagilodLOD------\'\'\'\'\'///')
DIGITS = str.maketrans('013457@$', 'oieastas')
PLUS = r'(?:(?:\+\+?|\|\||\.\.?|<>|[&*^])[ \t]*)?'  # what puts two strings together
JOINS = [
    # what a log or a listing puts before each line, the address of a link, a footnote
    (re.compile(r'(?m)^[ \t]*(?:\[?\d{4}-\d\d-\d\d[T ][\d:.,]+(?:Z|[+-]\d\d:?\d\d)?\]?[ \t]+(?:\[?(?:DEBUG|INFO|WARN(?:ING)?|ERROR)\]?:?[ \t]+)?'
                r'|[\w.-]+[ \t]*\|[ \t]+|[\w./-]+:\d+[:-]|\d+[ \t:|\u2192]+)'), ''),
    (re.compile(r'\]\([^()\s]{1,300}\)|\]\[[^\]\n]{0,80}\]|\[\^[\w-]{1,40}\]'), ''),
    # accents and commands of LaTeX and RTF
    (re.compile(r'\{\\["\'`^~=.]\{?([a-zA-Z])\}{1,2}'), r'\1'),
    (re.compile(r'\\-|(?<=[a-zA-Z{])\\["\'`^~=.]\{?(?=[a-zA-Z])|\\[a-zA-Z]{1,20}\*?(?:\{|-?\d+ ?| |(?=[\\{}\n]))'), ''),
    (re.compile(r'(?<=\w)[{}]{1,3}(?=\w)|(?<![\w$])\{(?=\w{1,20}\}\w)'), ''),
    # a word in several parts: marks and remarks within it, strings that code puts together, and the ends of lines
    (re.compile(r'(?i)</?(?:\w+:)?(?:td|th|tr|p|div|li|br|dt|dd|h[1-6]|option|button|si|is|row|tab)(?:\s[^<>]{0,5000})?/?>'), lambda m: ' ' + '\n' * m[0].count('\n')),  # what stands on its own
    (re.compile(r'<!--(?:(?!-->|<!--).){0,2000}-->|</?[a-zA-Z][^<>]{0,5000}>|[*`~]+', re.S), lambda m: SEAM * m[0].count('\n')),
    (re.compile(r'(?<=\w)([ \t]?)["\'`][ \t]*' + PLUS + r'(?:[\\_]?(\n)[ \t]*' + PLUS + r')?(?:(?<!["\'`])[a-zA-Z$@]{1,2}|[bfruBFRU$@]{1,2})?["\'`]'), lambda m: m[1] + SEAM * bool(m[2])),
    (re.compile(r'(?<=\w)[-\\][ \t]*\n[#*/>|+%;"\'\- \t]*(?=\w)'), SEAM)]
PULLED = re.compile(r'(?<!\w)\w*+(?:%s\w*+)+' % SEAM)
SPACED = re.compile(r'(?<![^\W_])(?:[^\W\d_][ .*|_-]{1,3}){3,}[^\W\d_](?![^\W_])')
MIXED = re.compile(r'(?<![\w@$])(?=[A-Za-z]*[\d@$])[A-Za-z\d@$]{4,24}(?![\w@$])')


class Plain(dict):
    """For str.translate: what each sign counts as.  It fills itself, so that each sign is looked up once."""

    def __missing__(self, number):
        out = []
        for c in unicodedata.normalize('NFKD', chr(number)):
            kind = unicodedata.category(c)
            if '\U000e0020' <= c <= '\U000e007e':  # letters that nobody sees, but that a model reads
                out.append('\0%s\0' % chr(ord(c) - 0xe0000))
            elif kind in ('Cf', 'Cc', 'Co', 'Cn') or c in FILLERS or c == '\ufffd':
                out.append('\0')
            elif kind != 'Mn':
                out.append(' ' if kind in ('Zs', 'Zl', 'Zp') else c.translate(ALIKE))
        self[number] = ''.join(out)
        if len(out) > 1 and not chr(number).isalnum() and any(map(str.isalpha, out)):  # one sign for a word, such as the one for a trade mark: no part of the word before it
            self[number] = '\0%s\0' % self[number]
        return self[number]


class Seen(dict):
    """For str.translate: takes out what nobody sees, and leaves all else as it is."""

    def __missing__(self, number):
        self[number] = None if unicodedata.category(chr(number)) == 'Cf' or chr(number) in FILLERS else number
        return self[number]


PLAIN, SEEN = Plain({n: chr(n) for n in range(128)}), Seen()


def folded(text):
    """Plain letters in place of wide, accented and look-alike ones, and \\0 where something stands that nobody sees."""
    text = NOISE.sub('\0', (STRUCK.sub('', text) if '\x08' in text else text).replace('\xad\n', '-\n'))
    return text if text.isascii() else text.translate(PLAIN)


def mixed(word):
    """Whether small letters, capitals and digits change so often that it looks like a key or a hash, and not like words."""
    return len(re.findall(r'[A-Z]?[a-z]+|[A-Z]+|\d+', word)) > len(re.sub('[+/]', '', word)) * 0.36


def numbered(text):
    """(its lines, the first and the last line that each is made of).  A word over several lines stands whole in the first of them, and what
    is behind it in the last."""
    if SEAM in text:
        text = PULLED.sub(lambda m: m[0].replace(SEAM, '') + SEAM * m[0].count(SEAM) + '\n', text)
    rows, places, line = [], [], 1
    for row in text.split('\n'):
        whole = row.rstrip(SEAM)
        more = len(row) - len(whole)
        rows.append(whole)
        places.append((line, line + more))
        line += more or 1
    return rows, places


def changed(before, rows, places):
    """The lines that differ, with three more on each side, and where they stand, to look at no more than that."""
    others = before.split('\n')
    near = {n + step for n, (row, (first, last)) in enumerate(zip(rows, places)) if first != last or row != others[first - 1] for step in range(-3, 4)}
    lines = [n for n in sorted(near) if 0 <= n < len(rows)]
    return '\n'.join(rows[n] for n in lines), [places[n] for n in lines]


def spellings(text):
    """(form, the line of the text for each of its lines), the plain one first."""
    if not text.isascii() and (seen := text.translate(SEEN)) != text:  # with its accents, for the regular expressions
        yield seen, None
    text = folded(text.replace('\v', ' '))  # the end of a line that stood there in signs
    plain = text.replace('\0', '')  # and without a SEAM, which PLAIN takes for a sign that nobody sees
    yield plain, None
    if plain != text:
        yield changed(plain, *numbered(re.sub('\0+', ' ', text)))
    joined = plain
    for pattern, instead in JOINS:
        joined = pattern.sub(instead, joined)
    rows, places = numbered(joined)
    if joined != plain:
        yield changed(plain, rows, places)
    words, lines, dates = [], [], 'BEGIN:V' in plain
    for n, (row, more) in enumerate(zip(rows, rows[1:]), 1):  # a terminal cuts its longest lines within a word, and so does a calendar
        if (len(row) > 59 and len(row) >= max(len(more), len(rows[n - 2]) if n > 1 else 0) or dates and more[:1] == ' ') and re.match(r'\w', row[-1:]) and re.match(r' ?\w', more):
            words.append(row[-200:] + more[:200].lstrip())
            lines.append((places[n - 1][0], places[n][1]))
    for pattern, instead in ((SPACED, lambda word: re.sub(r'[\W_]', '', word)), (MIXED, lambda word: '' if re.fullmatch('[0-9a-f]+', word) or len(word) > 12 and mixed(word) else word.translate(DIGITS))):
        line, at = 1, 0
        for found in pattern.finditer(plain):
            word = instead(found[0])
            if word:
                line, at = line + plain.count('\n', at, found.start()), found.start()
                words.append(word)
                lines.append(line)
    if words:
        yield '\n'.join(words), lines


# ---- encoded text -----------------------------------------------------------------------------------------------------
def letters(data, code=None):
    try:
        text = data.decode()
    except UnicodeDecodeError:
        text = data.decode(code, 'replace') if code else data.decode('utf-8', 'or-latin-1' if len(data) == 1 and data > b'\xbf' else 'replace')
    return text.replace('\r', '').replace('\n', '\v')  # the lines keep their numbers


@functools.lru_cache(4)
def codes_of(text):
    """([place], [code]) for each part of a mail or page that names the code of its letters."""
    found = [(m.start(), m[1].lower()) for m in re.finditer(r'(?i)\bcharset=["\']?([\w-]{2,20})', text)]
    return [place for place, _ in found], [code for _, code in found]


def code_at(text, place):
    """The code of the letters at this place, if the text names one that is not UTF-8."""
    places, codes = codes_of(text)
    code = codes[bisect.bisect(places, place) - 1] if places and places[0] < place else 'utf-8'
    try:
        return None if codecs.lookup(code).name in ('utf-8', 'ascii') or not isinstance(b'x'.decode(code), str) else code
    except (LookupError, UnicodeError):
        return None


def sign(number):
    return chr(number) if 31 < number < 0x110000 or number == 27 else '\v' if number == 10 else ' '


def once(found):
    """UTF-8 that somebody took for Latin-1 and encoded again."""
    try:
        return b''.join(c.encode('latin-1' if ord(c) < 256 else 'cp1252') for c in found[0]).decode()
    except ValueError:
        return found[0]


def of_a_console(found):
    """UTF-8 that a console or an editor read in a code of its own."""
    for code in ('cp437', 'cp850', 'cp866', 'cp1251') if CONSOLE.search(found[0]) else ():
        try:
            return found[0].encode(code).decode()
        except ValueError:
            pass
    return found[0]


def of_rtf(found):
    """There a sign has its number in decimal, and behind it stands what older programs show in its place."""
    out, instead = sign(int(found[1]) % 65536), found[2] or ''
    return out + ('' if instead[:1] in ('\\', '?', *unicodedata.normalize('NFKD', out)[:1]) else instead)


def rtf_byte(found):
    page = re.search(r'\\ansicpg(\d{3,5})', found.string[:2000])
    try:
        return bytes.fromhex(found[0].replace("\\'", '')).decode('cp' + page[1] if page else 'cp1252', 'replace')
    except LookupError:
        return found[0]


def of_a_website(found):
    """A name in other letters, as addresses carry it."""
    try:
        return found[0][4:].encode().decode('punycode')
    except ValueError:
        return found[0]


def of_utf_8(found):
    """The bytes of letters, as OpenSSL and LDAP write them in a name."""
    try:
        text = bytes.fromhex(found[0].replace('\\', '')).decode()
    except ValueError:
        return found[0]
    return found[0] if text.isascii() else text


def header(found):
    """Words in the header of a mail, also where one goes on in the next."""
    out = b''
    for code, how, word in re.findall(r'=\?([\w-]+)\?([bBqQ])\?([^?\s]*)\?=', found[0]):
        try:
            data = binascii.a2b_base64(word + '=' * (-len(word) % 4)) if how in 'bB' else binascii.a2b_qp(word, header=True)
            out += data if code.lower() == 'utf-8' else data.decode(code, 'replace').encode()
        except (LookupError, ValueError):
            return found[0]
    return letters(out)


ESCAPES = [  # a sign that stands in each, the whole, and what it stands for
    ('&amp;', re.compile('&(?:amp;)+'), '&'),  # one in the other, as often as it was written
    ('%25', re.compile('%(?:25)+(?=[0-9a-fA-F]{2})'), '%'),
    ('[', re.compile(r'(?:\\[eE]|\^\[|#x1[bB];?|&#(?:[xX]1[bB]|27);|[\u241b\u2190])(?=\[)|(?<![\x1b\w])(?=\[(?:\d{1,3}(?:;\d{1,3})*m|[0-2]K)\w)'), '\x1b'),  # a colour, also where the sign before it is lost
    ('{\\rtf', re.compile(r"(?<!\\)\\++u(-?[1-9]\d{0,4}) ?(\\+'[0-9a-fA-F]{2}|[^\\{}\s])?"), of_rtf),
    ('n--', re.compile(r'(?i)(?<![\w-])xn--[a-z0-9-]{2,59}'), of_a_website),
    ('=?', re.compile(r'=\?[\w-]+\?[bBqQ]\?[^?\s]*\?=(?:\s+=\?[\w-]+\?[bBqQ]\?[^?\s]*\?=)*'), header),
    ('%', re.compile(r'(?:%[0-9a-fA-F]{2})+'), lambda m: letters(bytes.fromhex(m[0].replace('%', '')))),
    ('\\x', re.compile(r'(?<!\\)(?:\\++x[0-9a-fA-F]{2})+'), lambda m: letters(bytes.fromhex(re.sub(r'\\+x', '', m[0])))),
    ('\\', re.compile(r'(?<!\\)(?:\\[0-9a-fA-F]{2}){2,}'), of_utf_8),
    ('\\', re.compile(r'(?<!\\)(?:\\++[0-3][0-7]{2})+'), lambda m: letters(bytes(int(n, 8) for n in re.findall('[0-7]+', m[0])))),
    ('\\', re.compile(r'(?<!\\)\\++(?:[ux]\{?([0-9a-fA-F]{2,6})\}|u([0-9a-fA-F]{4})|U([0-9a-fA-F]{8}|[0-9a-fA-F]{4}))'), lambda m: sign(int(next(filter(None, m.groups())), 16))),
    ('_x', re.compile(r'_x([0-9a-fA-F]{4})_'), lambda m: sign(int(m[1], 16))),  # a name in XML
    ('&', re.compile(r'&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[a-zA-Z]{2,24});'), lambda m: html.unescape(m[0]).replace('\n', '\v')),
    ('=\n', re.compile(r'(?:(?<=[\w%&#;\\])|(?<=[^\n]{60})(?<!=))=\n(?:\S*(?<!=)=\n)*\S*'), lambda m: m[0].replace('=\n', '')),
    ('=', re.compile(r'(?:=[0-9A-F]{2})+'), lambda m: letters(bytes.fromhex(m[0].replace('=', '')), code_at(m.string, m.start()))),
    ('\\\'', re.compile(r'(?:\\\'[89a-fA-F][0-9a-fA-F])+'), rtf_byte),
    ('\\/', re.compile(r'(?<!\\)\\++/'), '/'),
    ('\\', re.compile(r'(?<!\\)(?:\\++r)?\\++n'), '\v'),
    ('\\', re.compile(r'(?<!\\)\\++(?:f[BIPR]|[abdefnrstvwABDSWZ])'), ' '),  # the end of a line, a tab, a border of a word, bold for `man`
    ('\\"', re.compile(r'(?<!\\)\\++"'), '"'),
    ('%', re.compile(r'%(?![0-9a-fA-F]{2})[-+ 0-9.]*[sdvrq](?=\w)'), ' ')]
TWICE = re.compile('[\xc2-\xf4][\x80-\xbf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc\u2013-\u203a\u20ac\u2122]{1,3}')
OTHER = re.compile('[^\\0-\\x7f]{2,}')
CONSOLE = re.compile('[\\u251c\\u252c\\u2500\\u253c\\u2568\\u2564\\u0393\\u0420\\u0421\\u0413\\u0412\\u0432]')  # the first of two or three bytes, as these codes show it
HALVES = re.compile('[\ud800-\udfff]')  # JSON writes a sign beyond the first 65536 as two
BASE64 = re.compile(r'[A-Za-z0-9+/_-]{8,}|[A-Za-z0-9+/]{6,7}(?==)|(?<=["\'`=])[A-Za-z0-9+/]{6,7}(?=["\'`])')
FOLDED = re.compile(r'(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{40,}\\?["\',]*[ \t]*\+?\n{1,3}(?:[ \t>"\'#*+]*+[A-Za-z0-9+/_-]{40,}\\?["\',]*[ \t]*\+?\n{1,3})*[ \t>"\'#*+]*[A-Za-z0-9+/_-]+')
INLINE = re.compile(r'(?:\\n(?<=[A-Za-z0-9+/]{40}\\n)|\\r\\n(?<=[A-Za-z0-9+/]{40}\\r\\n)|\v(?<=[A-Za-z0-9+/]{40}\v))(?=[A-Za-z0-9+/=])')  # base64 over lines, within a string of JSON
HEX = re.compile(r'(?<![0-9a-zA-Z])(?:(?:0x|\\x)?(?:[0-9a-fA-F]{2}){1,2}(?:[ ,:;+-]{1,2}|[ \t,:;]{0,3}\\?\n[ \t]{0,20})){4,}(?:0x)?(?:[0-9a-fA-F]{2}){1,2}(?![0-9a-zA-Z])|(?:[0-9a-fA-F]{2}){4,}(?:\n[ \t]{0,20}(?:[0-9a-fA-F]{2})+(?![0-9a-zA-Z]))*')
DUMP = re.compile(r'(?m)(?:^[ \t]*(?:0x)?[0-9a-fA-F]{4,16}:?[ \t]+(?:[0-9a-fA-F]{2,4}(?: {1,2}|$)){1,16}.*(?:\n|\Z)){2,}')  # as xxd and hexdump write it
NUMBERS = re.compile(r'(?<![\w.])(?:\d{1,3}(?:,[\s+]{0,20}|\s{1,20})){4,}\d{1,3}(?![\w.])')
PLANT = str.maketrans('0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789')  # as in links to PlantUML


def put(instead, found):
    """What it stands for, and behind that a SEAM for each end of a line that is gone.  A sign that looks like one is none."""
    out = instead(found).replace(SEAM, '')
    return out + SEAM * (len(re.findall('[\n%s]' % SEAM, found[0])) - out.count('\n'))


def unescaped(text):
    text = text if text.isascii() else OTHER.sub(of_a_console, TWICE.sub(once, text)).replace(SEAM, '')
    for sign_of_it, pattern, instead in ESCAPES:
        if sign_of_it in text:
            text = pattern.sub(instead if isinstance(instead, str) else functools.partial(put, instead), text)
    if HALVES.search(text):
        text = text.encode('utf-16', 'surrogatepass').decode('utf-16', 'replace')
    return text


def decoded(text):
    """((first line, last line), bytes, whether it is no base64) for each run of letters that may stand for other ones."""
    def places(pattern):
        line, at = 1, 0
        for found in pattern.finditer(text):
            if pattern is BASE64 and (found[0].islower() or found[0].isupper() or found[0].isdigit()):  # a word, or a number
                continue
            line, at = line + text.count('\n', at, found.start()), found.start()
            yield (line, line + found[0].count('\n')), found[0], at
    text = INLINE.sub('', text)

    def also(data, at):  # as a mail says, whose letters are in an older code
        code = code_at(text, at)
        return [data.decode(code, 'replace').encode()] if code else []

    def tries(run):
        run = run.translate({45: 43, 95: 47})
        for start in range(4):  # other letters may stand right before it, such as the folder in a path
            part = run[start:]
            part = part[:-1] if len(part) % 4 == 1 else part
            yield binascii.a2b_base64(part + '=' * (-len(part) % 4))

    for line, run, at in places(BASE64):
        for data in [*tries(run), *also(next(tries(run)), at)]:
            yield line, data, False
        for found in itertools.islice(re.finditer('[/+]', run[:100]), 3):  # behind the folders of a path, or the words of a form; what is packed must start at the right letter
            yield line, next(tries(run[found.end():])), False
        if len(last := run.rpartition('/')[2]) > 40:
            yield line, inflated(next(tries(last.translate(PLANT)))), False
    for line, run, at in places(FOLDED):
        rows = [re.sub(r'[^A-Za-z0-9+/_-]', '', row) for row in run.split('\n')]
        for way in {''.join(rows), ''.join(row.removeprefix('+') for row in rows)}:  # a diff puts a plus before each
            for data in [data := next(tries(way)), *also(data, at)]:
                yield line, data, False
    for line, run, _ in places(HEX):
        digits = re.sub(r'0x|\\x|[^0-9a-fA-F]', '', run)
        for part in (digits, digits[1:]):
            yield line, bytes.fromhex(part[:len(part) // 2 * 2]), True
    for line, run, _ in places(DUMP):
        rows = re.findall(r'(?m)^[ \t]*\w+:?[ \t]+((?:[0-9a-fA-F]{2,4}(?: {1,2}|$))+)', run)
        yield line, b''.join(bytes.fromhex(''.join(re.findall('[0-9a-fA-F]{2}', row)))[:16] for row in rows), True
        yield line, b''.join(bytes.fromhex(''.join(two + one for one, two in re.findall(r'\b([0-9a-fA-F]{2})([0-9a-fA-F]{2})\b', row)))[:16] for row in rows), True  # each pair is turned there
    for line, run, _ in places(NUMBERS):
        numbers = [int(n) for n in re.findall(r'\d+', run)]
        if max(numbers) < 256:
            yield line, bytes(numbers), True


SHOWN = bytes([*range(32, 127), 9, 10, 13])


def telling(data):
    """The bytes as text if they look like one.  Most runs of letters are no code for others, and give a mess."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) or data.count(0) * 3 > len(data):
        text, all_of_it = as_text(data[:len(data) // 2 * 2])
        if all_of_it:
            return text
        data = data.replace(b'\0', b'')
    if len(data) < 4:
        return ''
    if len(data.translate(None, SHOWN)) * 7 < len(data):
        return data.decode('utf-8', 'replace')
    try:  # most letters of the world take two bytes or more, so look at what they make
        text = data.decode()
    except UnicodeDecodeError:
        return ''
    return text if sum(c.isprintable() or c in '\n\r\t' for c in text) > len(text) * 0.9 else ''


def inflated(data):
    """Text that is packed without any mark, as draw.io keeps its pages."""
    tool = zlib.decompressobj(-15)
    try:
        out = tool.decompress(data, LARGEST)
    except zlib.error:
        return b''
    return out if tool.eof and len(tool.unused_data) < 4 else b''


def span(line):
    return (line, line) if isinstance(line, int) else line


def forms(text, unread=None, depth=0, met=None, spent=None):
    """(form, the line of the text for each of its lines, or (first, last) of the lines that it is made of, or None if they are the same).
    `unread` is a list that gets (line, why, bytes) for what lies in there and cannot be read."""
    yield from spellings(text)
    unread, met, spent = [] if unread is None else unread, {} if met is None else met, [0, 0] if spent is None else spent

    def new(data):  # once, also where another form of the text has only the start of it
        data = data.args[0] if isinstance(data, Closed) else data
        known = met.setdefault(data[:30], [])
        return not any(one.startswith(data) or data.startswith(one) for one in known) and not known.append(data)

    for line, more in inside_text(text):
        if new(more) and depth:  # `opened` names what stands in the text itself
            unread += [(line, part.why, part.data) for part in closed(more, 0, spent)]
    pieces, lines = [], []
    for line, data, other in decoded(text):
        found = telling(data)
        if not found and wrapped(data):
            found = '\n'.join(part.text for part in opened(data, spent=spent))
            if spent[0] > LARGEST or spent[1] > MOST:  # all that is packed in this text counts together
                unread.append((line[0], 'it holds too much', data))
                break
        if not found and len(data) > 24:  # among other bytes, as in a certificate, only what can hardly come up by chance
            found = telling(inflated(data)) or '\n'.join(run for run in (run.decode('utf-8', 'replace') for run in RUNS.findall(data)) if len(run) > 4 and re.search(r'[^\W\d_]{4}', run))
        if other and len(data) > 29 and SURE.match(data) and new(data):  # and not only the sign of its kind, as in a table of them
            unread += [(line[0], part.why, part.data) for part in closed(data, 0, spent)]
        if found:
            pieces.append(found)
            lines += [line] * (found.count('\n') + 1)
    for more, places in ([('\n'.join(pieces), lines)] if pieces else []) + ([changed(text, *numbered(plain))] if (plain := unescaped(text)) != text else []):
        if depth >= DEEPEST:
            unread.append((span(places[0])[0], 'it is packed too often', more.encode()))
            continue
        if not more.isascii():  # as it is, for the regular expressions of a list
            yield more, places
        below = []
        for form, inner in forms(more, below, depth + 1, met, spent):
            yield form, [places[n - 1] if isinstance(n, int) else (span(places[n[0] - 1])[0], span(places[n[1] - 1])[1]) for n in inner] if inner else places
        unread += [(span(places[line - 1])[0], why, data) for line, why, data in below]


# ---- bytes ------------------------------------------------------------------------------------------------------------
def latin_1(error):
    """What is no UTF-8 in a text counts as Latin-1, byte by byte, so that the rest is still read as UTF-8."""
    return error.object[error.start:error.end].decode('latin-1'), error.end


codecs.register_error('or-latin-1', latin_1)


RUNS = re.compile(rb'(?:[\t\n\x20-\x7e]|\xc2[\xa0-\xbf]|[\xc3-\xdf][\x80-\xbf]|[\xe0-\xef][\x80-\xbf]{2}){4,}|\n')


ODD = re.compile(rb'[\1-\7\x0e-\x1a\x1c-\x1f]')  # what no text has, but for a zero


def readable(text, but=0):
    """Whether nearly all of it can be seen; `but` is how many signs don't count."""
    return sum(c.isprintable() or c in '\n\r\t\x1b\ufeff' for c in text) - text.count('\ufffd') >= (len(text) - but) * 0.95 - 1


def text_all_through(odd):
    """Whether no part of it is packed or a program: there, odd signs come up again and again.  `odd` says where they stand."""
    last = collections.deque(maxlen=4)
    for place in odd:
        last.append(place)
        if len(last) == 4 and last[3] - last[0] < 64:
            return False
    return True


def odd_ones(text):
    """Where a text has signs that no letters or marks are, as packed bytes give when two of them count as one."""
    return (n for n, c in enumerate(text) if not c.isascii() and (c == '\ufffd' or unicodedata.category(c) in ('Cc', 'Cn', 'Co', 'Cs')))


def as_text(data):
    """(the text, whether that is all of it).  Of a file that is no text, what stands in it as text."""
    for mark, code in ((codecs.BOM_UTF32_LE, 'utf-32'), (codecs.BOM_UTF32_BE, 'utf-32'), (codecs.BOM_UTF16_LE, 'utf-16'), (codecs.BOM_UTF16_BE, 'utf-16')):
        if data.startswith(mark):
            try:
                text = data.decode(code, 'strict' if code == 'utf-32' else 'replace')
            except UnicodeDecodeError:  # UTF-16 with a zero at its start looks the same
                continue
            more = b'\n'.join(re.findall(rb'[\t\r\n\x20-\x7e]{4,}', data)).decode()  # a program that knows no UTF-16 may have added to it
            return (text + '\n' + more if more else text), readable(text) and text_all_through(odd_ones(text))
    if not re.search(rb'[\0-\x07\x0e-\x1a\x1c-\x1f]', data):
        return data.removeprefix(codecs.BOM_UTF8).decode('utf-8', 'or-latin-1'), True
    for code in ('utf-16-le', 'utf-16-be') if data.count(0) * 4 > len(data) else ():  # half of the letters or more are plain ones
        try:
            text = data.decode(code)
        except UnicodeDecodeError:
            continue
        if readable(text) and sum(c.isascii() for c in text) > len(text) * 0.5 and text_all_through(odd_ones(text)):
            return text, True
    if text_all_through(found.start() for found in ODD.finditer(data)) and not data.startswith(tuple(mark for mark, _ in KINDS)):
        text = data.decode('utf-8', 'or-latin-1')
        if readable(text, text.count('\0')):  # a text with some odd signs, such as names with a zero between them
            return text, True
    parts = (data, data.replace(b'\0', b'')) if b'\0' in data else (data,)  # letters may take two bytes each
    return '\n'.join(b' '.join(RUNS.findall(part)).decode('utf-8', 'replace') for part in parts), False


ONE_BYTE = ('cp1252', 'cp1250', 'iso8859-2', 'iso8859-15', 'cp1254', 'cp1257', 'cp850', 'cp852', 'mac-roman', 'cp1253', 'cp1251', 'koi8-r', 'cp866', 'iso8859-5', 'mac-cyrillic', 'cp1255', 'cp1256', 'cp874')
MORE_BYTES = ('cp932', 'euc-jp', 'gb18030', 'cp950', 'cp949')
IN_PAIRS = re.compile(rb'(?:[\x81-\xfe][\x40-\xfe]){3}')


def in_other_letters(data):
    """(the lines of a text that are no UTF-8, whether it can be Chinese, Japanese or Korean) in each other code that is still in use.
    Nothing says which of them it is.  The lines next to them stay too, because a term may go on there."""
    try:
        data.decode()
        if b'\x1b$' in data:
            yield data.decode('iso2022_jp', 'replace'), True
    except UnicodeDecodeError:
        rows = data.split(b'\n')
        plain = [True, True, *(row.isascii() for row in rows), True, True]
        rows = b'\n'.join(b'' if all(plain[n:n + 5]) else row for n, row in enumerate(rows))
        met = set()
        for code in ONE_BYTE + MORE_BYTES:
            text = rows.decode(code, 'replace')
            if text not in met:  # many codes have the same letters in the same places
                met.add(text)
                yield text, code in MORE_BYTES and bool(IN_PAIRS.search(rows)) and text.count('\ufffd') * 30 <= sum(not c.isascii() for c in text)


class Closed(Exception):
    """What lies in a file cannot be read, and why."""


PACKED = ((b'\x1f\x8b', lambda: zlib.decompressobj(31)), (b'BZh', bz2.BZ2Decompressor), (b'\xfd7zXZ\0', lzma.LZMADecompressor),
          (b'\x5d\0\0', lzma.LZMADecompressor), (b'\x78\x01', zlib.decompressobj), (b'\x78\x5e', zlib.decompressobj), (b'\x78\x9c', zlib.decompressobj), (b'\x78\xda', zlib.decompressobj))
KINDS = ((b'%PDF-', 'a PDF'), (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1', 'a document of an older kind'), (b'\x89PNG', 'a picture'), (b'\xff\xd8\xff', 'a picture'), (b'GIF8', 'a picture'), (b'RIFF', 'a picture or a sound'), (b'BM', 'a picture'),
         (b'II*\0', 'a picture'), (b'MM\0*', 'a picture'), (b'\0\0\1\0', 'a picture'), (b'\x7fELF', 'a program'), (b'MZ', 'a program'), (b'\xcf\xfa\xed\xfe', 'a program'),
         (b'\xce\xfa\xed\xfe', 'a program'), (b'\xca\xfe\xba\xbe\0\0\0', 'a program'), (b'\0asm', 'a program'), (b"7z\xbc\xaf'\x1c", 'a 7z archive'), (b'Rar!', 'a rar archive'), (b'\x28\xb5\x2f\xfd', 'packed with zstd'))
ELSEWHERE = re.compile(rb'version https://git-lfs\.github\.com/spec/v1\n(?:ext-.*\n)*oid \w+:\w+\nsize \d+\n?')


QUOTED = r'["\'](?: ?[+&.,])?[ \t\\]*\r?\n[ \t+&.]*b?["\']'  # between two strings of one text in code
IN_TEXT = re.compile(  # a file in base64: a sign of its kind, the letters of its first bytes or what stands before it, and all of it, also over lines
    r'(?<![A-Za-z0-9+/])(?=iVBORw0KGgo|/9j/|R0lGOD|UklGR|SUkqA|TU0AK|JVBERi0|UEsDB|H4sI|QlpoO|/Td6WFo|N3q8rycc|UmFyIR|KLUv/|f0VMR|TV[o-r]|z/rt/|zvrt/|yv66vgAA|0M8R4KGx|AGFzb|Qk[0-3].{5}AAAA[A-P]|AAABAA|(?<=;base64,))'
    r'[A-Za-z0-9+/]{40,}(?:(?<=[A-Za-z0-9+/]{40})(?:(?:\\r)?\\n|%s|["\',\\]*\r?\n[ \t>"\'#*+]*)[A-Za-z0-9+/]+)*' % QUOTED)
PATCHED = re.compile(r'(?m)^(?:literal|delta) \d+\n[A-Za-z]\S+$')  # how `git diff --binary` writes a file


MARKS = tuple(mark for mark, _ in PACKED)
SURE = re.compile(rb'(?s)%s|MZ(?:.{58,4000}?PE\0\0|.{26}\0{8}.{4}\0{10})|BM.{4}\0{4}..\0\0[\x0c\x28\x38\x6c\x7c]\0{3}|\0\0\x01\0[\x01-\x0f]\0..[\0-\x10]\0[\0\x01]\0' % b'|'.join(  # these hardly come up by chance
    re.escape(mark) for mark in (b'\x1f\x8b\x08', b'PK\3\4', *(mark for mark, _ in (*KINDS, *PACKED) if len(mark) > 2 and mark != b'\0\0\1\0'))))


BEHIND = re.compile(rb'(?s)(?<=.)(?:\x1f\x8b\x08[\0-\x1f]|BZh[1-9]1AY&SY|\xfd7zXZ\0|PK\x03\x04)')  # a packed file behind a script or a program


def wrapped(data):
    return data.startswith(MARKS) or data[257:262] == b'ustar' or b'PK\5\6' in data[-70000:] or data[:4] in (b'PK\3\4', b'%PDF', b'\x89PNG')


def head_of(data):
    """What gzip keeps before the packed bytes: a remark of its maker, the name of the file, and another remark."""
    flags, rest, out = data[3], data[10:], []
    if flags & 4:
        size = int.from_bytes(rest[:2], 'little')
        out, rest = [rest[2:2 + size]], rest[2 + size:]
    for flag in (8, 16):
        if flags & flag:
            text, _, rest = rest.partition(b'\0')
            out.append(text)
    return out


def unpack(make, data, heads):
    """All that a packed stream holds, also where several stand one after the other.  `heads` gets what stands before each."""
    out = b''
    try:
        while data:
            heads += head_of(data) if data.startswith(b'\x1f\x8b') and len(data) > 10 else []
            tool = make()
            out += tool.decompress(data, LARGEST - len(out) + 1)
            if len(out) > LARGEST:
                raise Closed('it holds too much')
            if not tool.eof:
                raise Closed('it is broken')
            data = tool.unused_data.lstrip(b'\0')
            if data and not data.startswith(MARKS):
                return out + b'\n' + data
    except (OSError, EOFError, ValueError, zlib.error, lzma.LZMAError) as e:
        raise Closed('it is broken') from e
    return out


def without(data, spans):
    """The bytes without these parts of them, which are looked at by themselves or hold no text."""
    out, at = [], 0
    for start, end in sorted(spans):
        out.append(data[at:start])
        at = max(at, end)
    return b'\n'.join([*out, data[at:]])


# Each of these gives what stands around the parts of a file, and (name, bytes) or (name, why it cannot be read) for each part.
STREAM = re.compile(rb'(?<!end)stream\r?\n')


def inside_pdf(data):
    streams, at = [], 0
    while begin := STREAM.search(data, at):
        at = data.find(b'endstream', begin.end())
        if at < 0:
            break
        streams.append((begin.end(), at))

    def parts():
        for start, end in streams:
            try:
                text = zlib.decompressobj().decompress(data[start:end], LARGEST)
            except zlib.error:
                text = data[start:end]
            strings = [re.sub(rb'\\(.)', rb'\1', s) for s in re.findall(rb'\(((?:\\.|[^\\()])*)\)', text, re.S)]
            yield '', text + b'\n' + b''.join(strings) + b'\n' + b' '.join(strings)
    return without(data, streams), parts()


def inside_jpeg(data):
    """The same, but for the marks between the parts of its head.  They can look like letters, and then no word next to them would end."""
    marks, at = [], 2
    while data[at:at + 1] == b'\xff':
        size = 1 if data[at + 1:at + 2] == b'\xff' else 2 if data[at + 1:at + 2] in (b'\xda', b'\xd9', b'') else 4
        marks.append((at, at + size))
        if size == 2:  # the picture itself, or its end
            break
        at += 1 if size == 1 else 2 + int.from_bytes(data[at + 2:at + 4], 'big')
    return without(data, marks), ()


def inside_gif(data):
    """Each remark lies there in pieces, with one byte before them that says how long they are and can look like a letter."""
    remarks, at = [], 0
    for found in re.finditer(rb'!\xfe', data):
        if found.end() > at:
            at, pieces = found.end(), []
            while data[at:at + 1] > b'\0':
                pieces.append(data[at + 1:at + 1 + data[at]])
                at += 1 + data[at]
            remarks.append(b''.join(pieces))
    return data, (('', remark) for remark in remarks if as_text(remark)[1])  # else these two bytes stood there by chance


def inside_png(data):
    at, dots, texts = 8, [], []
    while at + 8 <= len(data):
        size, kind = struct.unpack('>I4s', data[at:at + 8])
        chunk = data[at + 8:at + 8 + size]
        if kind in (b'IDAT', b'fdAT'):
            dots.append((at + 8, at + 8 + size))
        elif data[at + 8 + size:at + 12 + size] == struct.pack('>I', zlib.crc32(kind + chunk)):  # a checksum can look like a letter, and then no word next to it would end
            dots += [(at, at + 8), (at + 8 + size, at + 12 + size)]
        if kind == b'zTXt':
            texts.append(chunk.partition(b'\0')[2][1:])
        elif kind == b'iTXt' and chunk.partition(b'\0')[2][:1] == b'\1':
            texts.append(chunk.partition(b'\0')[2][2:].split(b'\0', 2)[-1])
        at += 12 + size
    return without(data, dots), (('', zlib.decompressobj().decompress(text, LARGEST)) for text in texts)


PICTURES = ((b'\x89PNG', inside_png), (b'\xff\xd8\xff', inside_jpeg), (b'GIF8', inside_gif))


def inside_text(text):
    """(line, bytes) for each file that stands in a text in base64."""
    for found in IN_TEXT.finditer(text):
        run = re.sub(QUOTED + r'|\\[rn]|[^A-Za-z0-9+/]', '', found[0])
        run = run[:-1] if len(run) % 4 == 1 else run
        data = binascii.a2b_base64(run + '=' * (-len(run) % 4))
        if SURE.match(data) or text.startswith(';base64,', found.start() - 8):
            yield text.count('\n', 0, found.start()) + 1, data
    if found := PATCHED.search(text):
        yield text.count('\n', 0, found.start()) + 1, Closed('a patch with a file that is no text', found.string.encode())


def closed(data, *more):
    """The parts of a file that cannot be read."""
    if isinstance(data, Closed):
        return [Part('', '', data.args[0], data.args[1], b'')]
    return [part._replace(text='', raw=b'') for part in opened(data, '', *more) if part.why]


def inside_zip(data):
    z = zipfile.ZipFile(io.BytesIO(data))

    def span(entry):
        name, extra = struct.unpack('<HH', data[entry.header_offset + 26:entry.header_offset + 30])
        start = entry.header_offset + 30 + name + extra
        return start, start + entry.compress_size

    def parts():
        at = 0
        end = data.rfind(b'PK\5\6')
        for start, end in [*sorted((entry.header_offset, span(entry)[1]) for entry in z.infolist()), (z.start_dir, end + 22 + len(z.comment)), (len(data), 0)]:
            if start - at > (24 if end else 0):  # another archive or a program stands there; a little may say how large the last file was
                yield '', data[at:start]
            at = max(at, end)
        yield '', b'\n'.join([z.comment, *(entry.comment for entry in z.infolist())])
        for entry in z.infolist():
            # without the flag it may be in any code: zipfile takes it for cp437, and most tools write UTF-8
            name = entry.orig_filename if entry.flag_bits & 0x800 else entry.orig_filename.encode('cp437', 'replace').decode('utf-8', 'surrogateescape')
            if entry.flag_bits & 1:
                yield name, Closed('it is locked')
            else:
                yield name, z.read(entry) if entry.file_size <= LARGEST else Closed('it holds too much')
    return without(data, map(span, z.infolist())), parts()


def inside_tar(data):
    t = tarfile.open(fileobj=io.BytesIO(data), mode='r:')
    entries = t.getmembers()
    more = data[t.offset:].lstrip(b'\0')  # another archive behind its end

    def parts():
        for e in entries:
            yield e.name, (t.extractfile(e).read() if e.size <= LARGEST else Closed('it holds too much')) if e.isreg() else b''
        yield '', more
    return without(data, [(e.offset_data, e.offset_data + e.size) for e in entries if e.isreg()]), parts()


def inside(data):
    """What stands around the parts, the parts, and whether that is all there is to know of the file."""
    for mark, make in PACKED:
        if data.startswith(mark) and not (mark.isascii() and as_text(data)[1]):
            heads = []
            out = unpack(make, data, heads)
            return b'\n'.join(heads), [('', out)], True
    if data.startswith(b'%PDF-'):
        return *inside_pdf(data), False
    if zipfile.is_zipfile(io.BytesIO(data)):
        return *inside_zip(data), True
    if data[257:262] == b'ustar':
        return *inside_tar(data), True
    if data.startswith(b'PK\3\4'):
        raise Closed('it is broken')
    rest, parts = next((look(data) for mark, look in PICTURES if data.startswith(mark)), (data, ()))
    starts = [found.start() for found in BEHIND.finditer(data)]
    return rest, itertools.chain(parts, (('', data[start:end]) for start, end in zip(starts, [*starts[1:], len(data)]))), False


Part = collections.namedtuple('Part', 'name text why data raw')  # its text, why that is not all of it or '', what somebody has to look at then, and its bytes


def opened(data, name='', depth=0, spent=None, whole=None):
    """The file itself, and each one inside of it."""
    spent = [0, 0] if spent is None else spent
    spent[0], spent[1] = spent[0] + len(data), spent[1] + 1
    rest, found, why, known, whole = data, [], '', False, data if whole is None else whole
    try:
        if depth > DEPTH or spent[0] > LARGEST or spent[1] > MOST:
            raise Closed('it holds too much')
        rest, parts, known = inside(data)
        for inner, more in parts:
            if isinstance(more, Closed):
                found.append(Part(inner, '', str(more), whole, b''))
            else:
                found += opened(more, inner, depth + 1, spent, whole)
            if spent[0] > LARGEST or spent[1] > MOST:  # before the next one is unpacked
                raise Closed('it holds too much')
    except Closed as e:
        rest, why = data, str(e)
    except (OSError, EOFError, ValueError, RuntimeError, NotImplementedError, KeyError, struct.error, zlib.error, lzma.LZMAError, zipfile.BadZipFile, tarfile.TarError):
        rest, why = data, 'it is broken'
    text, all_of_it = as_text(rest)
    mark, kind = next(((mark, kind) for mark, kind in KINDS if data.startswith(mark)), (b'', ''))
    if not why and ELSEWHERE.fullmatch(data):
        why = 'Git LFS keeps it elsewhere'
    elif not why and not known and (kind and (not mark.isascii() or mark == b'%PDF-' or len(mark) == 2 and SURE.match(data)) or not all_of_it):
        why = kind or 'no text'
    yield Part(name, text, why, whole, rest)
    yield from found
    if all_of_it and not known:  # `forms` finds the text in what stands here in base64; this names what cannot be read
        for _, more in inside_text(text):
            yield from closed(more, depth + 1, spent)
