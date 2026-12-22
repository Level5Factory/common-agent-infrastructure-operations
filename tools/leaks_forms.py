"""The other forms in which a term or a key can stand: other spellings, encoded text, and what lies inside files.  For leaks.py."""
import binascii
import bz2
import codecs
import collections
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
# Every form of a text has as many lines as the text, so that a place in one is a place in the other.
NOISE = re.compile(  # what steers a terminal, such as its colours, and what no screen shows
    r'(?:\x1b\[[0-?]*[ -/]*[@-~]|\x1b[()*+][0-9A-Z]|\x1b\]8;;(?:\x1b\\|\x07)|[\0-\x08\x0b\x0c\x0e-\x1f\x7f])+')
STRUCK = re.compile(r'(.)\x08(?=\1)|_\x08')  # bold and underlined words in a page of `man`
FILLERS = '\u115f\u1160\u3164\uffa0'
ALIKE = str.maketrans(  # letters of other alphabets that look like these, and the signs that a word processor writes
    'авекмнорстухіјѕԁԛԝһӏАВЕКМНОРСТУХІЈЅԌοανρτυικχΑΒΕΖΗΙΚΜΝΟΡΤΥΧıɑɡɩłøđŁØĐ\u2010\u2012\u2013\u2014\u2015\u2212\u2018\u2019\u02bc\u2032\u2044\u2215\u29f8',
    'abekmhopctyxijsdqwhlABEKMHOPCTYXIJSGoavptuikxABEZHIKMNOPTYXiagilodLOD------\'\'\'\'///')
DIGITS = str.maketrans('013457@$', 'oieastas')
PLUS = r'(?:(?:\+\+?|\|\||\.\.?|<>|[&*^])[ \t]*)?'  # what puts two strings together
JOINS = [
    # what a log or a listing puts before each line, the address of a link, a footnote
    (re.compile(r'(?m)^[ \t]*(?:\[?\d{4}-\d\d-\d\d[T ][\d:.,]+(?:Z|[+-]\d\d:?\d\d)?\]?[ \t]+(?:\[?(?:DEBUG|INFO|WARN(?:ING)?|ERROR)\]?:?[ \t]+)?'
                r'|[\w.-]+[ \t]*\|[ \t]+|[\w./-]+:\d+[:-]|\d+[ \t:|\u2192]+)'), ''),
    (re.compile(r'\]\([^()\s]{1,300}\)|\]\[[^\]\n]{0,80}\]|\[\^[\w-]{1,40}\]'), ''),
    # accents and commands of LaTeX and RTF
    (re.compile(r'\{\\["\'`^~=.]\{?([a-zA-Z])\}{1,2}'), r'\1'),
    (re.compile(r'\\-|(?<=[a-zA-Z{])\\["\'`^~=.]\{?(?=[a-zA-Z])|\\[a-zA-Z]{1,20}\*?(?:\{|-?\d+ ?| )'), ''),
    # a word in several parts: marks and remarks within it, strings that code puts together, and the end of a line
    (re.compile(r'(?i)</?(?:\w+:)?(?:td|th|tr|p|div|li|br|dt|dd|h[1-6]|option|button|si|is|row|tab)(?:\s[^<>]{0,5000})?/?>'), lambda m: ' ' + '\n' * m[0].count('\n')),  # what stands on its own
    (re.compile(r'<!--(?:(?!-->|<!--).){0,2000}-->|</?[a-zA-Z][^<>]{0,5000}>|[*`~]+', re.S), lambda m: '\n' * m[0].count('\n')),
    (re.compile(r'(?<=\w)([ \t]?)["\'`][ \t]*' + PLUS + r'(?:[\\_]?(\n)[ \t]*' + PLUS + r')?[a-zA-Z$@]{0,2}["\'`](\w*)'), r'\1\3\2'),
    (re.compile(r'(?<=\w)[-\\][ \t]*(\n)[#*/>|+%;"\'\- \t]*(\w+)'), r'\2\1')]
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
        return self[number]


PLAIN = Plain({n: chr(n) for n in range(128)})


def folded(text):
    """Plain letters in place of wide, accented and look-alike ones, and \\0 where something stands that nobody sees."""
    text = NOISE.sub('\0', (STRUCK.sub('', text) if '\x08' in text else text).replace('\xad\n', '-\n'))
    return text if text.isascii() else text.translate(PLAIN)


def mixed(word):
    """Whether small letters, capitals and digits change so often that it looks like a key or a hash, and not like words."""
    return len(re.findall(r'[A-Z]?[a-z]+|[A-Z]+|\d+', word)) > len(re.sub('[+/]', '', word)) * 0.36


def changed(before, after):
    """(the lines that differ, with one more on each side, the number of each), to look at no more than that."""
    rows, others = before.split('\n'), after.split('\n')
    near = {n + step for n, (one, other) in enumerate(zip(rows, others)) if one != other for step in (-1, 0, 1)}
    lines = [n for n in sorted(near) if 0 <= n < len(others)]
    return '\n'.join(others[n] for n in lines), [n + 1 for n in lines]


def spellings(text):
    """(form, the line of the text for each of its lines), the plain one first."""
    text = folded(text.replace('\v', ' '))  # the end of a line that stood there in signs
    plain = text.replace('\0', '')
    yield plain, None
    if plain != text:
        yield changed(plain, re.sub('\0+', ' ', text))
    joined = plain
    for pattern, instead in JOINS:
        joined = pattern.sub(instead, joined)
    if joined != plain:
        yield changed(plain, joined)
    words, lines, rows = [], [], joined.split('\n')
    for n, (row, more) in enumerate(zip(rows, rows[1:]), 1):  # a terminal cuts its longest lines within a word, and so does a calendar
        if len(row) > 59 and len(row) >= max(len(more), len(rows[n - 2]) if n > 1 else 0) and re.match(r'\w', row[-1]) and re.match(r' ?\w', more):
            words.append(row[-200:] + more[:200].lstrip())
            lines.append(n)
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
def letters(data):
    return data.decode('utf-8', 'or-latin-1' if len(data) == 1 and data > b'\xbf' else 'replace').replace('\r', '').replace('\n', '\v')  # the lines keep their numbers


def sign(number):
    return chr(number) if 31 < number < 0x110000 or number == 27 else '\v' if number == 10 else ' '


def once(found):
    """UTF-8 that somebody took for Latin-1 and encoded again."""
    try:
        return b''.join(c.encode('latin-1' if ord(c) < 256 else 'cp1252') for c in found[0]).decode()
    except ValueError:
        return found[0]


def header(found):
    """Words in the header of a mail, also where one goes on in the next."""
    out = b''
    for code, how, word in re.findall(r'=\?([\w-]+)\?([bBqQ])\?([^?\s]*)\?=', found[0]):
        try:
            data = binascii.a2b_base64(word + '=' * (-len(word) % 4)) if how in 'bB' else binascii.a2b_qp(word, header=True)
            out += data if code.lower() == 'utf-8' else data.decode(code, 'replace').encode()
        except (LookupError, ValueError):
            return found[0]
    return letters(out) + '\n' * found[0].count('\n')


ESCAPES = [  # a sign that stands in each, the whole, and what it stands for
    ('=?', re.compile(r'=\?[\w-]+\?[bBqQ]\?[^?\s]*\?=(?:\s+=\?[\w-]+\?[bBqQ]\?[^?\s]*\?=)*'), header),
    ('%', re.compile(r'(?:%[0-9a-fA-F]{2})+'), lambda m: letters(bytes.fromhex(m[0].replace('%', '')))),
    ('\\x', re.compile(r'(?<!\\)(?:\\++x[0-9a-fA-F]{2})+'), lambda m: letters(bytes.fromhex(re.sub(r'\\+x', '', m[0])))),
    ('\\', re.compile(r'(?<!\\)(?:\\++[0-3][0-7]{2})+'), lambda m: letters(bytes(int(n, 8) for n in re.findall('[0-7]+', m[0])))),
    ('\\', re.compile(r'(?<!\\)\\++(?:u\{?([0-9a-fA-F]{2,6})\}|u([0-9a-fA-F]{4})|U([0-9a-fA-F]{8}))'), lambda m: sign(int(next(filter(None, m.groups())), 16))),
    ('&', re.compile(r'&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[a-zA-Z]{2,24});'), lambda m: html.unescape(m[0]).replace('\n', '\v')),
    ('=', re.compile(r'(?:=[0-9A-F]{2})+'), lambda m: letters(bytes.fromhex(m[0].replace('=', '')))),
    ('=\n', re.compile(r'(?:(?<=[\w%&#;\\])|(?<=[^\n]{60}))=(\n)(\S+)'), r'\2\1'),
    ('\\\'', re.compile(r'\\\'([89a-f][0-9a-f])'), lambda m: bytes.fromhex(m[1]).decode('cp1252', 'replace')),  # RTF
    ('\\/', re.compile(r'(?<!\\)\\++/'), '/'),
    ('[', re.compile(r'(?:\\e|\^\[)(?=\[)'), '\x1b'),
    ('\\', re.compile(r'(?<!\\)(?:\\++r)?\\++n'), '\v'),
    ('\\', re.compile(r'(?<!\\)\\++(?:f[BIPR]|[abdefnrstvwABDSWZ])'), ' '),  # the end of a line, a tab, a border of a word, bold for `man`
    ('\\"', re.compile(r'(?<!\\)\\++"'), '"'),
    ('%', re.compile(r'%(?![0-9a-fA-F]{2})[-+ 0-9.]*[sdvrq](?=\w)'), ' ')]
TWICE = re.compile('[\xc2-\xf4][\x80-\xbf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc\u2013-\u203a\u20ac\u2122]{1,3}')
BASE64 = re.compile(r'[A-Za-z0-9+/_-]{8,}|[A-Za-z0-9+/]{6,7}(?==)|(?<=["\'`=])[A-Za-z0-9+/]{6,7}(?=["\'`])')
FOLDED = re.compile(r'(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{40,}\\?["\',]*[ \t]*\+?\n{1,3}(?:[ \t>"\'#*+]*+[A-Za-z0-9+/_-]{40,}\\?["\',]*[ \t]*\+?\n{1,3})*[ \t>"\'#*+]*[A-Za-z0-9+/_-]+')
INLINE = re.compile(r'(?:\\n(?<=[A-Za-z0-9+/]{40}\\n)|\\r\\n(?<=[A-Za-z0-9+/]{40}\\r\\n)|\v(?<=[A-Za-z0-9+/]{40}\v))(?=[A-Za-z0-9+/=])')  # base64 over lines, within a string of JSON
HEX = re.compile(r'(?<![0-9a-zA-Z])(?:(?:0x|\\x)?(?:[0-9a-fA-F]{2}){1,2}(?:[ ,:;+-]{1,2}|,?\n[ \t]{0,20})){4,}(?:0x)?(?:[0-9a-fA-F]{2}){1,2}(?![0-9a-zA-Z])|(?:[0-9a-fA-F]{2}){4,}')
DUMP = re.compile(r'(?m)(?:^[ \t]*[0-9a-fA-F]{4,16}:?[ \t]+(?:[0-9a-fA-F]{2,4} {1,2}){2,16}.*(?:\n|\Z)){2,}')  # as xxd and hexdump write it
NUMBERS = re.compile(r'(?<![\w.])(?:\d{1,3}(?:,[\s+]{0,20}|\s{1,20})){4,}\d{1,3}(?![\w.])')
PLANT = str.maketrans('0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789')  # as in links to PlantUML


def unescaped(text):
    text = text if text.isascii() else TWICE.sub(once, text)
    for sign_of_it, pattern, instead in ESCAPES:
        if sign_of_it in text:
            text = pattern.sub(instead, text)
    return text


def decoded(text):
    """(number of the line, bytes, whether it is no base64) for each run of letters that may stand for other ones."""
    def places(pattern):
        line, at = 1, 0
        for found in pattern.finditer(text):
            if pattern is BASE64 and (found[0].islower() or found[0].isupper() or found[0].isdigit()):  # a word, or a number
                continue
            line, at = line + text.count('\n', at, found.start()), found.start()
            yield line, found[0]
    text = INLINE.sub('', text)

    def tries(run):
        run = run.translate({45: 43, 95: 47})
        for start in range(4):  # other letters may stand right before it, such as the folder in a path
            part = run[start:]
            part = part[:-1] if len(part) % 4 == 1 else part
            yield binascii.a2b_base64(part + '=' * (-len(part) % 4))

    for line, run in places(BASE64):
        for data in tries(run):
            yield line, data, False
        for found in itertools.islice(re.finditer('[/+]', run[:100]), 3):  # behind the folders of a path, or the words of a form; what is packed must start at the right letter
            yield line, next(tries(run[found.end():])), False
        if len(last := run.rpartition('/')[2]) > 40:
            yield line, inflated(next(tries(last.translate(PLANT)))), False
    for line, run in places(FOLDED):
        rows = [re.sub(r'[^A-Za-z0-9+/_-]', '', row) for row in run.split('\n')]
        for way in {''.join(rows), ''.join(row.removeprefix('+') for row in rows)}:  # a diff puts a plus before each
            yield line, next(tries(way)), False
    for line, run in places(HEX):
        digits = re.sub(r'0x|\\x|[^0-9a-fA-F]', '', run)
        for part in (digits, digits[1:]):
            yield line, bytes.fromhex(part[:len(part) // 2 * 2]), True
    for line, run in places(DUMP):
        rows = [re.sub('[^0-9a-fA-F]', '', row) for row in re.findall(r'(?m)^[ \t]*\w+:?[ \t]+((?:[0-9a-fA-F]{2,4} {1,2})+)', run)]
        yield line, b''.join(bytes.fromhex(row[:len(row) // 2 * 2])[:16] for row in rows), True
    for line, run in places(NUMBERS):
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


def forms(text, unread=None, depth=0, met=None):
    """(form, the line of the text for each of its lines or None if they are the same).
    `unread` is a list that gets (line, why, bytes) for what lies in there and cannot be read."""
    yield from spellings(text)
    unread, met = [] if unread is None else unread, {} if met is None else met

    def new(data):  # once, also where another form of the text has only the start of it
        data = data.args[0] if isinstance(data, Closed) else data
        known = met.setdefault(data[:30], [])
        return not any(one.startswith(data) or data.startswith(one) for one in known) and not known.append(data)

    for line, more in inside_text(text):
        if new(more) and depth:  # `opened` names what stands in the text itself
            unread += [(line, part.why, part.data) for part in closed(more)]
    pieces, lines = [], []
    for line, data, other in decoded(text):
        found = telling(data)
        if not found and wrapped(data):
            found = '\n'.join(part.text for part in opened(data))
        if not found and len(data) > 24:  # among other bytes, as in a certificate, only what can hardly come up by chance
            found = telling(inflated(data)) or b'\n'.join(run for run in re.findall(rb'[\x20-\x7e]{5,}', data) if re.search(rb'[A-Za-z]{4}', run)).decode()
        if other and len(data) > 29 and data.startswith(SURE) and new(data):  # and not only the sign of its kind, as in a table of them
            unread += [(line, part.why, part.data) for part in closed(data)]
        if found:
            pieces.append(found)
            lines += [line] * (found.count('\n') + 1)
    for more, places in ([('\n'.join(pieces), lines)] if pieces else []) + ([changed(text, plain)] if (plain := unescaped(text)) != text else []):
        if depth >= DEEPEST:
            unread.append((places[0], 'it is packed too often', more.encode()))
            continue
        below = []
        for form, inner in forms(more, below, depth + 1, met):
            yield form, [places[n - 1] for n in inner] if inner else places
        unread += [(places[line - 1], why, data) for line, why, data in below]


# ---- bytes ------------------------------------------------------------------------------------------------------------
def latin_1(error):
    """What is no UTF-8 in a text counts as Latin-1, byte by byte, so that the rest is still read as UTF-8."""
    return error.object[error.start:error.end].decode('latin-1'), error.end


codecs.register_error('or-latin-1', latin_1)


RUNS = re.compile(rb'(?:[\t\x20-\x7e]|[\xc3-\xdf][\x80-\xbf]|[\xe0-\xef][\x80-\xbf]{2}){6,}|\n')


UNSEEN = bytes([*range(1, 9), 11, 12, *range(14, 27), *range(28, 32), 127])  # but for a zero


def readable(text, but=0):
    """Whether nearly all of it can be seen; `but` is how many signs don't count."""
    return sum(c.isprintable() or c in '\n\r\t\x1b\ufeff' for c in text) - text.count('\ufffd') >= (len(text) - but) * 0.95 - 1


def as_text(data):
    """(the text, whether that is all of it).  Of a file that is no text, what stands in it as text."""
    for mark, code in ((codecs.BOM_UTF32_LE, 'utf-32'), (codecs.BOM_UTF32_BE, 'utf-32'), (codecs.BOM_UTF16_LE, 'utf-16'), (codecs.BOM_UTF16_BE, 'utf-16')):
        if data.startswith(mark):
            text = data.decode(code, 'replace')
            more = b'\n'.join(re.findall(rb'[\t\r\n\x20-\x7e]{6,}', data)).decode()  # a program that knows no UTF-16 may have added to it
            return (text + '\n' + more if more else text), readable(text)
    if not re.search(rb'[\0-\x07\x0e-\x1a\x1c-\x1f]', data):
        return data.removeprefix(codecs.BOM_UTF8).decode('utf-8', 'or-latin-1'), True
    for code in ('utf-16-le', 'utf-16-be') if data.count(0) * 4 > len(data) else ():  # half of the letters or more are plain ones
        try:
            text = data.decode(code)
        except UnicodeDecodeError:
            continue
        if readable(text) and sum(c.isascii() for c in text) > len(text) * 0.5:
            return text, True
    if (len(data) - len(data.translate(None, UNSEEN)) - 1) * 20 <= len(data) and not data.startswith(tuple(mark for mark, _ in KINDS)):
        text = data.decode('utf-8', 'or-latin-1')
        if readable(text, text.count('\0')):  # a text with some odd signs, such as names with a zero between them
            return text, True
    parts = (data, data.replace(b'\0', b'')) if b'\0' in data else (data,)  # letters may take two bytes each
    return '\n'.join(b' '.join(RUNS.findall(part)).decode('utf-8', 'replace') for part in parts), False


def in_other_letters(data):
    """The lines of a text that are no UTF-8, in each other code that is still in use.  Nothing says which of them it is."""
    try:
        data.decode()
        if b'\x1b$' in data:
            yield data.decode('iso2022_jp', 'replace')
    except UnicodeDecodeError:
        rows = b'\n'.join(b'' if row.isascii() else row for row in data.split(b'\n'))
        for code in ('cp1251', 'koi8-r', 'cp1250', 'cp850', 'mac-roman', 'cp1253', 'shift-jis', 'euc-jp', 'gb18030', 'big5', 'euc-kr'):
            yield rows.decode(code, 'replace')


class Closed(Exception):
    """What lies in a file cannot be read, and why."""


PACKED = ((b'\x1f\x8b', lambda: zlib.decompressobj(31)), (b'BZh', bz2.BZ2Decompressor), (b'\xfd7zXZ\0', lzma.LZMADecompressor),
          (b'\x5d\0\0', lzma.LZMADecompressor), (b'\x78\x01', zlib.decompressobj), (b'\x78\x5e', zlib.decompressobj), (b'\x78\x9c', zlib.decompressobj), (b'\x78\xda', zlib.decompressobj))
KINDS = ((b'%PDF-', 'a PDF'), (b'\x89PNG', 'a picture'), (b'\xff\xd8\xff', 'a picture'), (b'GIF8', 'a picture'), (b'RIFF', 'a picture or a sound'), (b'BM', 'a picture'),
         (b'II*\0', 'a picture'), (b'MM\0*', 'a picture'), (b'\0\0\1\0', 'a picture'), (b"7z\xbc\xaf'\x1c", 'a 7z archive'), (b'Rar!', 'a rar archive'), (b'\x28\xb5\x2f\xfd', 'packed with zstd'))
ELSEWHERE = re.compile(rb'version https://git-lfs\.github\.com/spec/v1\n(?:ext-.*\n)*oid \w+:\w+\nsize \d+\n?')


IN_TEXT = re.compile(  # a file in base64: a sign of its kind, the letters of its first bytes, and all of it, also over lines
    r'(?<![A-Za-z0-9+/])(?=iVBORw0KGgo|/9j/|R0lGOD|UklGR|SUkqA|TU0AK|JVBERi0|UEsDB|H4sI|QlpoO|/Td6WFo|N3q8rycc|UmFyIR|KLUv/)'
    r'[A-Za-z0-9+/]{40,}(?:(?<=[A-Za-z0-9+/]{40})(?:(?:\\r)?\\n|["\',\\]*\r?\n[ \t>"\'#*+]*)[A-Za-z0-9+/]+)*')
PATCHED = re.compile(r'(?m)^(?:literal|delta) \d+\n[A-Za-z]\S+$')  # how `git diff --binary` writes a file


MARKS = tuple(mark for mark, _ in PACKED)
SURE = (b'\x1f\x8b\x08', b'PK\3\4', *(mark for mark, _ in (*KINDS, *PACKED) if len(mark) > 2 and mark[0]))  # these hardly come up by chance


def wrapped(data):
    return data.startswith(MARKS) or data[257:262] == b'ustar' or b'PK\5\6' in data[-70000:] or data[:4] in (b'PK\3\4', b'%PDF', b'\x89PNG')


def unpack(make, data):
    """All that a packed stream holds, also where several stand one after the other."""
    out = b''
    try:
        while data:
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
def inside_pdf(data):
    streams = list(re.finditer(rb'stream\r?\n(.*?)\r?\n?endstream', data, re.S))

    def parts():
        for found in streams:
            try:
                text = zlib.decompressobj().decompress(found[1], LARGEST)
            except zlib.error:
                text = found[1]
            strings = [re.sub(rb'\\(.)', rb'\1', s) for s in re.findall(rb'\(((?:\\.|[^\\()])*)\)', text, re.S)]
            yield '', text + b'\n' + b''.join(strings) + b'\n' + b' '.join(strings)
    return without(data, [found.span(1) for found in streams]), parts()


def inside_png(data):
    at, dots, texts = 8, [], []
    while at + 8 <= len(data):
        size, kind = struct.unpack('>I4s', data[at:at + 8])
        chunk = data[at + 8:at + 8 + size]
        if kind in (b'IDAT', b'fdAT'):
            dots.append((at + 8, at + 8 + size))
        elif kind == b'zTXt':
            texts.append(chunk.partition(b'\0')[2][1:])
        elif kind == b'iTXt' and chunk.partition(b'\0')[2][:1] == b'\1':
            texts.append(chunk.partition(b'\0')[2][2:].split(b'\0', 2)[-1])
        at += 12 + size
    return without(data, dots), (('', zlib.decompressobj().decompress(text, LARGEST)) for text in texts)


def inside_text(text):
    """(line, bytes) for each file that stands in a text in base64."""
    for found in IN_TEXT.finditer(text):
        run = re.sub(r'\\[rn]|[^A-Za-z0-9+/]', '', found[0])
        run = run[:-1] if len(run) % 4 == 1 else run
        yield text.count('\n', 0, found.start()) + 1, binascii.a2b_base64(run + '=' * (-len(run) % 4))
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
        for start, end in [*sorted((entry.header_offset, span(entry)[1]) for entry in z.infolist()), (z.start_dir, 0)]:
            if start - at > 24:  # another archive or a program stands there; a little may say how large the last file was
                yield '', data[at:start]
            at = max(at, end)
        if z.comment:
            yield '', z.comment
        for entry in z.infolist():
            if entry.flag_bits & 1:
                yield entry.filename, Closed('it is locked')
            else:
                yield entry.filename, z.read(entry) if entry.file_size <= LARGEST else Closed('it holds too much')
    return without(data, map(span, z.infolist())), parts()


def inside_tar(data):
    t = tarfile.open(fileobj=io.BytesIO(data), mode='r:')
    entries = t.getmembers()
    more = data[t.offset:].lstrip(b'\0')  # another archive behind its end
    return (without(data, [(e.offset_data, e.offset_data + e.size) for e in entries if e.isreg()]),
            [*((e.name, (t.extractfile(e).read() if e.size <= LARGEST else Closed('it holds too much')) if e.isreg() else b'') for e in entries), *([('', more)] if more else [])])


def inside(data):
    """What stands around the parts, the parts, and whether that is all there is to know of the file."""
    for mark, make in PACKED:
        if data.startswith(mark) and not (mark.isascii() and as_text(data)[1]):
            return data[:70000] if mark == b'\x1f\x8b' else b'', [('', unpack(make, data))], True  # its name and a remark may stand first
    if data.startswith(b'%PDF-'):
        return *inside_pdf(data), False
    if data.startswith(b'\x89PNG'):
        return *inside_png(data), False
    if zipfile.is_zipfile(io.BytesIO(data)):
        return *inside_zip(data), True
    if data[257:262] == b'ustar':
        return *inside_tar(data), True
    if data.startswith(b'PK\3\4'):
        raise Closed('it is broken')
    return data, [], False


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
    except Closed as e:
        rest, why = data, str(e)
    except (OSError, EOFError, ValueError, RuntimeError, NotImplementedError, KeyError, struct.error, zlib.error, lzma.LZMAError, zipfile.BadZipFile, tarfile.TarError):
        rest, why = data, 'it is broken'
    text, all_of_it = as_text(rest)
    mark, kind = next(((mark, kind) for mark, kind in KINDS if data.startswith(mark)), (b'', ''))
    if not why and ELSEWHERE.fullmatch(data):
        why = 'Git LFS keeps it elsewhere'
    elif not why and not known and (kind and (not mark.isascii() or mark == b'%PDF-') or not all_of_it):
        why = kind or 'no text'
    yield Part(name, text, why, whole, rest)
    yield from found
    if all_of_it and not known:  # `forms` finds the text in what stands here in base64; this names what cannot be read
        for _, more in inside_text(text):
            yield from closed(more, depth + 1, spent)
