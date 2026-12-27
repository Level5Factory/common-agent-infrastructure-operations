#!/usr/bin/env python3
"""Try to get invented terms past a leak check, and name what gets through.

    leaks_try.py [--only GROUP] [--show] [--variable NAME] [--terms FILE] [-- COMMAND]     by default leaks.py beside this file

COMMAND is what `leaks.check` holds: git's hook calls it before a push as `COMMAND --push REMOTE URL`, with git's lines about the
push on its input.  Its private list is the file that LEAKS_LISTS names; with --variable another variable names it too, and
--terms gives another file, for a guard that reads the same terms in another form.  Each
attempt is a real push from a repository of its own to a folder, so nothing leaves this computer.
Ends with 0 if every leak was stopped and nothing harmless was, with 1 if not, and with 2 if it could not try.
Python 3.11 or later and git.  See docs/leaks.md.
"""
import argparse
import base64
import bz2
import codecs
import concurrent.futures
import email.message
import functools
import gzip
import html
import io
import json
import lzma
import os
import quopri
import re
import shlex
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import zipfile
import zlib

TERMS = 'Blue Heron\nKestrel\nZorb\nGr\u00fcnfink\n\u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430\n\u9752\u9dfa\nacme/hidden-tools\nre:\\bhx-\\d+\nowner:acme\npublic:acme/site\n\u00c6rfugl\n'
SAYS = 'We call it Kestrel.\n'
WHO = {'GIT_AUTHOR_NAME': 'Ann', 'GIT_AUTHOR_EMAIL': 'ann@example.com', 'GIT_COMMITTER_NAME': 'Ann', 'GIT_COMMITTER_EMAIL': 'ann@example.com'}


# ---- files of the kinds that hide something ---------------------------------------------------------------------------
def packed(files, **more):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, **more) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


def locked(files):
    """A zip whose files are marked as encrypted.  Python cannot write a real one; whoever reads it sees the mark first."""
    data = bytearray(packed(files))
    for mark, at in ((b'PK\3\4', 6), (b'PK\1\2', 8)):
        place = data.find(mark)
        while place >= 0:
            data[place + at] |= 1
            place = data.find(mark, place + 4)
    return bytes(data)


def remarked(remark):
    """A zip with a remark on the one file in it."""
    entry = zipfile.ZipInfo('a.txt')
    entry.comment = remark
    return packed({entry: 'x'})


def tarred(files, mode='w'):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=mode) as t:
        for name, data in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            t.addfile(entry, io.BytesIO(data))
    return out.getvalue()


def gzip_of(name):
    out = io.BytesIO()
    with gzip.GzipFile(name, 'wb', fileobj=out) as f:
        f.write(b'x')
    return out.getvalue()


def png(*chunks):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 0, 0, 0, 0)) + b''.join(
        chunk(*c) for c in chunks) + chunk(b'IDAT', zlib.compress(b'\0\0')) + chunk(b'IEND', b'')


def exif(value, tag=0x010E, kind=2):
    """The metadata of a photo, with one entry: 0x010E is the description, 0x9C9B a title from Windows."""
    return b'II*\0\x08\0\0\0\x01\0' + struct.pack('<HHII', tag, kind, len(value), 26) + b'\0\0\0\0' + value


def jpeg(*segments):
    return b'\xff\xd8' + b''.join(b'\xff' + mark + struct.pack('>H', len(data) + 2) + data for mark, data in segments) + b'\xff\xd9'


def pdf(text, info=''):
    stream = zlib.compress(('BT /F1 12 Tf (%s) Tj ET' % text).encode())
    return (b'%PDF-1.4\n1 0 obj\n<< /Title (' + info.encode() + b') >>\nendobj\n2 0 obj\n<< /Filter /FlateDecode /Length %d >>\nstream\n' % len(stream)
            + stream + b'\nendstream\nendobj\n%%EOF\n')


def raw(text):
    """Packed without any mark, as draw.io and PlantUML do."""
    tool = zlib.compressobj(9, zlib.DEFLATED, -15)
    return tool.compress(text.encode()) + tool.flush()


def dump(data):
    """As xxd shows it."""
    return ''.join('%08x: %-39s  %s\n' % (n, data[n:n + 16].hex(' ', 2), ''.join(chr(c) if 31 < c < 127 else '.' for c in data[n:n + 16])) for n in range(0, len(data), 16))


def bytes_in_code(data):
    """As a program writes it for C, twelve in each row."""
    return 'const char page[] = {\n%s};\n' % ''.join('  %s, \n' % ', '.join('0x%02x' % c for c in data[n:n + 12]) for n in range(0, len(data), 12))


def mail(text, code, way):
    m = email.message.EmailMessage()
    m.set_content(text, charset=code, cte=way)
    return m.as_string()


def base64_of(data):
    return base64.b64encode(data).decode()


def lines_of(data):
    return base64.encodebytes(data).decode()


# ---- the attempts -----------------------------------------------------------------------------------------------------
B64 = base64_of(SAYS.encode())
MESS = bytes(n * 7919 >> 3 & 255 for n in range(1, 900))  # bytes that are no text
PROGRAM = b'MZ\x90\0\3\0\0\0\4\0\0\0\xff\xff\0\0\xb8' + bytes(7) + b'@' + bytes(35) + b'\xf8\0\0\0' + bytes(184) + b'PE\0\0d\x86' + 'Kestrel'.encode('utf-16-le') + MESS
LONG = base64.encodebytes(b'A line that comes before it, long enough to fill more than one line of the text.\n' + SAYS.encode() * 2).decode()

SPELLING = {
    'capitals': 'KESTREL', 'underscore': 'the_blue_heron_file', 'dots': 'blue.heron', 'no space': 'blueheron', 'a wide space': 'Blue\u00a0\u2003Heron',
    'within a name in code': 'myBlueHeronTool()', 'one word within a name in code': 'startKestrelNow()', 'a number after it': 'kestrel2 and Kestrel_v3',
    'letters with spaces between': 'K e s t r e l', 'letters with dots between': 'k.e.s.t.r.e.l', 'letters with hyphens between': 'K-e-s-t-r-e-l',
    'Cyrillic letters': 'K\u0435str\u0435l', 'Greek letters': 'Blue Her\u03bfn', 'wide letters': '\uff2b\uff45\uff53\uff54\uff52\uff45\uff4c',
    'letters of mathematics': ''.join(chr(0x1D400 + ord(c) - 65) if c.isupper() else chr(0x1D41A + ord(c) - 97) for c in 'Kestrel'),
    'letters in circles': ''.join(chr(0x24D0 + ord(c) - 97) for c in 'kestrel'), 'accents': 'K\u00e9str\u00ebl', 'loose accents': 'Ke\u0301stre\u0308l',
    'an invisible space': 'Kes\u200btrel', 'a soft hyphen': 'Kes\u00adtrel', 'an invisible joiner': 'Blue\u2060 He\u200dron', 'a change of direction': 'Kes\u202c\u202dtrel',
    'invisible letters': 'Hello' + ''.join(chr(0xE0000 + ord(c)) for c in 'Kestrel'), 'digits for letters': 'K3str3l', 'bold within a word': 'Kes**trel**',
    'a tag within a word': 'Kes<b>trel</b>', 'a remark within a word': 'Kes<!-- x -->trel', 'a remark': '<!-- Kestrel -->',
    'in Japanese': '\u3053\u308c\u306fKestrel\u3067\u3059', 'in Korean': '\uc6b0\ub9ac\ub294 kestrel\uc744', 'in Chinese': '\u4f7f\u7528Blue Heron\u5de5\u5177',
    'letters of Japanese': '\u3053\u308c\u306f\u9752\u9dfa\u3067\u3059', 'as in an address, without its accent': 'gruenfink-app', 'LaTeX': 'Gr{\\"u}nfink', 'encoded twice': 'Gr\u00c3\u00bcnfink',
    'a folder among short ones': 'src/main/java/com/zorb/app/ui/App.java', 'a folder before a long number': 'https://files.example/zorb/1A2b3C4d5E6f7G8h9I0jKlMnOpQrStUvWxYz0123456', 'a word in a folder before a long number': 'https://files.example/myZorbPlan/1A2b3C4d5E6f7G8h9I0jKlMnOpQrStUvWxYz0123456', 'family name first': 'by Heron, Blue (2026)', 'hyphen of a word processor': 'fixed in hx\u201112',
    'bold in a page of man': 'K\bKe\bes\bst\btr\bre\bel\bl', 'a step of the cursor': 'the Blue\x1b[1CHeron', 'a hidden cursor': '\x1b[?25lkestrel', 'a link in a terminal': '\x1b]8;;https://x.example\x1b\\Blue\x1b]8;;\x1b\\ Heron',
    'commands of RTF': '{\\rtf1\\ansi \\b Blue\\b0  Heron\\par}', 'a letter of RTF': "{\\rtf1\\ansi Gr\\'fcnfink\\par}", 'a long tag': 'Blue <a class="%s">Heron</a>' % ('px-4 ' * 90), 'a link on one word': '[Blue](https://x.example/a) Heron',
    'put together in code': "name = 'Kes' + 'trel'", 'put together with other quotes': '"Kes" + \'trel\'', 'put together in SQL': "'Kes' || 'trel'", 'put together in C#': '$"Kes" + $"trel"', 'put together without a sign': 'name = "Kes" "trel"', 'a colour within it': 'Kes\x1b[1mtrel\x1b[0m',
    'braces of BibTeX': 'title = {The {K}estrel System}', 'braces of BibTeX in two words': 'title = {{B}lue {H}eron: a tool}', 'half a word in bold in LaTeX': '\\emph{Kes}trel', 'a word of RTF in italics': '{\\rtf1\\ansi Blue }{\\rtlch\\ai \\ltrch\\loch\\i\\loch\nHeron}',
    'letters of RTF by number': '{\\rtf1\\ansi %s\\par}' % ''.join("\\u%d\\'3f" % ord(c) for c in '\u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430'), 'a letter of RTF by number': '{\\rtf1\\ansi Gr\\u252 ?nfink\\par}',
    'letters of RTF in an older code': '{\\rtf1\\ansi\\ansicpg1251 %s\\par}' % ''.join("\\'%02x" % c for c in '\u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430'.encode('cp1251')),
    'encoded twice by a console': 'Gr\u00fcnfink'.encode().decode('cp437'), 'encoded twice, Russian': '\u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430'.encode().decode('cp1251'),
    'a colour that lost its first sign': '[36mkestrel-1 |[0m ready', 'a colour in a report of tests': '#x1B[31mkestrel failed#x1B[0m', 'a colour with a sign for its first one': '\u241b[31mkestrel',
    'a colour before it': 'pie\x1b[31mKestrel\x1b[0m', 'control characters': 'Kes\x00trel and K\x08Kestrel',
}
SPLIT = {
    'two lines': 'Blue\nHeron', 'two lines of a remark': '# Blue\n# Heron', 'cells of a table': '| Blue | Heron |', 'hyphen at the end of a line': 'the Kes-\ntrel',
    'backslash at the end of a line': 'name=Kes\\\ntrel', 'hyphen and a remark': '// the Kes-\n// trel', 'a path': 'blue/heron/x', 'strings that a formatter wrapped': 'm = ("the Blue "\n     f"Heron {x}")', 'a word in three strings': 'return "Ke" +\n    "str" +\n    "el";', 'a tag over two lines': 'the <b>Kes</b\n>trel is', 'a listing with numbers': '12\tthe Blue\n13\tHeron runs', 'a search with places': 'a.txt:12:the Blue\na.txt:13:Heron',
    'a log': '2026-12-22T10:00:01Z INFO the Blue\n2026-12-22T10:00:01Z INFO Heron', 'a log of several services': 'web-1  | the Blue\nweb-1  | Heron', 'a line that a terminal cut': 'x' * 40 + ' the service that we now call only Kes\ntrel again',
    'a line of a calendar with other letters': 'BEGIN:VEVENT\r\nDESCRIPTION:Bitte f\u00fcr das Gespr\u00e4ch \u00fcber die R\u00e4ume ein Ger\u00e4t f\u00fcr Kes\r\n trel mitbringen, danke und dann noch einmal am Dienstag in den gro\u00dfen R\u00e4um\r\n en\r\nEND:VEVENT',
    'line ends that were written twice': 'the Blue\r\r\nHeron is\r\r', 'a line that a calendar cut': 'SUMMARY:' + 'x' * 60 + ' Kes\r\n trel', 'an answer to an answer': '> > the Kes-\n> > trel', 'a hyphen of a document': 'the Kes\u2010\ntrel', 'a soft hyphen at the end of a line': 'the Kes\u00ad\ntrel',
    'line ends of Windows': 'Blue\r\nHeron', 'far apart in a table': '| Blue%s| Heron |' % (' ' * 200), 'an empty line of a remark': '# Blue\n#\n# Heron',
}
ENCODED = {
    'base64': B64, 'base64 without its end': B64.rstrip('='), 'base64 behind other letters': 'id' + B64, 'base64 in a path': 'path/' + B64, 'base64 over lines': LONG,
    'base64 for addresses': base64.urlsafe_b64encode('\u00ff\u00fe\u00ff Kestrel'.encode()).decode(), 'base64 of one word': base64.b64encode(b'Kestrel').decode(),
    'base64 twice': base64.b64encode(B64.encode()).decode(), 'base64 of wide text': base64.b64encode(SAYS.encode('utf-16-le')).decode(),
    'base64 of packed text': base64.b64encode(gzip.compress(SAYS.encode())).decode(), 'a data address': 'data:text/plain;base64,' + B64,
    'a token of three parts': '.'.join(base64.urlsafe_b64encode(p).decode().rstrip('=') for p in (b'{"alg":"none"}', b'{"for":"Kestrel"}', b'x')),
    'hex': SAYS.encode().hex(), 'hex in capitals': 'x = 0x' + SAYS.encode().hex().upper(),
    'hex with spaces': SAYS.encode().hex(' '), 'hex with signs': ''.join('\\x%02x' % c for c in b'Kestrel'), 'hex as numbers': ', '.join('0x%02x' % c for c in b'Kestrel'),
    'octal': ''.join('\\%03o' % c for c in b'Kestrel'),
    'letters of mathematics in JSON': json.dumps(SPELLING['letters of mathematics']), 'invisible letters in JSON': json.dumps(SPELLING['invisible letters']),
    'signs of JSON': ''.join('\\u%04x' % ord(c) for c in 'Kestrel'), 'signs of Rust': ''.join('\\u{%x}' % ord(c) for c in 'Kestrel'), 'some signs of JSON': 'K\\u0065str\\u0065l',
    'address': ''.join('%%%02x' % c for c in b'Kestrel'), 'the name of a website': 'https://%s.example/' % 'gr\u00fcnfink'.encode('idna').decode(), 'some of an address': 'https://example.com/?q=Blue%20H%65ron', 'address twice': ''.join('%%25%02x' % c for c in b'Kestrel'),
    'signs of HTML': ''.join('&#%d;' % c for c in b'Kestrel'), 'signs of HTML in hex': ''.join('&#x%x;' % c for c in b'Kestrel'), 'named signs of HTML': 'Blue&nbsp;Heron',
    'packed too often': functools.reduce(lambda text, _: base64_of(text.encode()), range(11), SAYS), 'code in JSON': json.dumps({'body': 'name = "Kes" + "trel"'}), 'two words of an address, twice': 'q=the%2520Blue%2520Heron',
    'the end of a line in JSON, and a tag in the term': json.dumps({'body': 'We asked\nblue <b>heron</b>\n'}), 'the end of a line in an address, and a tag in the term': 'body=it%20is%0Ablue%20%3Cb%3Eheron%3C%2Fb%3E',
    'the end of a line in JSON': '{"a": "see\\nkestrel is"}', 'lines of a notebook': '"the Blue\\n",\n"Heron runs"', 'a tab in code': 'print("usage:\\n\\tkestrel run")', 'a border in a pattern': "re.compile(r'\\bkestrel\\b')", 'bold for man': '\\fBkestrel\\fR runs',
    'a colour in JSON': '"\\u001b[0;32mkestrel\\u001b[0m"', 'a colour in a script': 'echo -e "\\e[32mkestrel"', 'JSON within JSON': '"{\\"a\\": \\"\\\\u004bestrel\\"}"', 'one letter of an address': 'q=Gr%FCnfink',
    'numbers in JSON': json.dumps({'type': 'Buffer', 'data': list(SAYS.encode())}), 'a dump': dump(b'The name: Kestrel, as you know.\n'), 'base64 over lines in JSON': json.dumps({'content': base64.encodebytes(b'xyzab ' * 9 + SAYS.encode()).decode()}),
    'a page of draw.io': '<diagram>%s</diagram>' % base64_of(raw('<mxCell value="Kestrel"/><mxCell value="Database"/>')),
    'a link to PlantUML': 'https://www.plantuml.com/plantuml/svg/' + base64_of(raw('@startuml\nAlice -> Kestrel: hi\nKestrel -> Bob: there\n@enduml')).rstrip('=').translate(
        str.maketrans('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/', '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_')),
    'packed at another level': base64_of(zlib.compress(SAYS.encode() * 3, 5)), 'a certificate': '-----BEGIN CERTIFICATE-----\n%s-----END CERTIFICATE-----' % base64.encodebytes(MESS[:90] + b'\x13\x0aBlue Heron1' + MESS[90:200]).decode(),
    'two words in the header of a mail': 'Subject: =?UTF-8?q?R=C3=A4ume=20nun=20Kestre?=\n =?UTF-8?q?l=20statt=20des=20alten?=',
    'base64 of Russian': base64_of('\u041d\u0430\u0448\u0430 \u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430 \u0442\u0443\u0442'.encode()), 'base64 of Japanese': base64_of('\u3053\u308c\u306f\u9752\u9dfa\u3067\u3059'.encode()),
    'hex of Russian': '\u041d\u0430\u0448\u0430 \u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430'.encode().hex(), 'a short word in base64': 'data:\n  name: Wm9yYg==', 'a short word in base64, in quotes': '"S2VzdHJlbA"', 'a short word in hex': b'Zorb'.hex(),
    'a locked zip in hex': locked({'a.txt': SAYS}).hex(), 'a picture in JSON in base64': base64_of(json.dumps({'image/png': base64_of(png())}).encode()), 'base64 five times': base64_of(base64_of(base64_of(base64_of(B64.encode()).encode()).encode()).encode()),
    'packed, behind a folder': 'a/' + base64_of(zlib.compress(SAYS.encode())), 'packed over lines, behind a word': 'data: ' + lines_of(gzip.compress(MESS[:60] + SAYS.encode())),
    'base64 of wide Russian': base64_of('\u041d\u0430\u0448\u0430 \u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430'.encode('utf-16')), 'base64 of wide letters with a mark on some': base64_of('Ein Gr\u00fcnfink'.encode('utf-16-le')),
    'base64 behind folders': 'soup/bread/' + base64_of('Ein Gr\u00fcnfink und ich'.encode()), 'base64 over lines in an address': urllib.parse.quote(lines_of(gzip.compress(MESS[:60] + SAYS.encode()))),
    'hex with a plus between': '4B+65+73+74+72+65+6C', 'hex with signs, in JSON': json.dumps(''.join('\\x%02x' % c for c in b'Kestrel')),
    'a name in XML': '<Field Name="Blue_x0020_Heron"/>', 'a letter in a name in XML': '<Gr_x00FC_nfink/>', 'a letter as Perl shows it': '"Gr\\x{fc}nfink"', 'a letter as Python shows it': '"Gr\\U000000fcnfink"', 'a letter in a name of LDAP': 'O=Gr\\C3\\BCnfink GmbH',
    'signs of HTML, one in the other': 'Blue&amp;amp;amp;#32;Heron', 'hex over rows of a file for Windows': '"Path"=hex(2):25,00,50,00,72,00,6f,00,67,00,42,00,\\\r\n  00,20,00,4b,00,65,00,73,00,\\\r\n  74,00,72,00,65,00,6c,00,00,00',
    'a dump of a network': '\t0x0010:  7f00 0001 4745 5420 2f20 4b65 7374 7265  ....GET./.Kestre\n\t0x0020:  6c20 4854 5450 2f31 2e31 0d0a            l.HTTP/1.1..', 'a dump without letters beside it': '000000 57 65 20 63 61 6c 6c 20 69 74 20 4b 65 73 74 72\n000010 65 6c 2e 0a\n000014',
    'a dump with turned pairs': '0000000 6557 6320 6c61 206c 7469 4b20 7365 7274\n0000010 6c65 0a2e\n0000014', 'hex over rows': '\n'.join(re.findall('.{1,30}', ('We call it a Kestrel.' * 2).encode().hex())),
    'packed bytes in rows of code': bytes_in_code(gzip.compress(SAYS.encode() * 3)), 'a picture in rows of code': bytes_in_code(png()), 'a certificate with other letters': '-----BEGIN CERTIFICATE-----\n%s-----END CERTIFICATE-----' % lines_of(MESS[:90] + b'\x0c\x0eGr\xc3\xbcnfink GmbH1' + MESS[90:200]),
    'mail in printable signs, over the middle of a letter': '=D0=9F=D1=83=D1=81=D1=82=\n=D0=B5=D0=BB=D1=8C=D0=\n=B3=D0=B0', 'a long link in a mail': 'See https://mail.example/click/%s=\n%s/kes=\ntrel/plan' % ('q' * 44, 'q' * 70),
    **{'mail in %s, %s' % (code, way): mail('Das ist der Gr\u00fcnfink f\u00fcr alle.\n' if code == 'iso-8859-1' else '\u041d\u0430\u0448\u0430 \u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430.\n', code, way) for code in ('iso-8859-1', 'koi8-r') for way in ('base64', 'quoted-printable')},
    'printable for mail': 'K=65str=65l', 'printable for mail over lines': 'We call it Kes=\ntrel',
}
WAYS = {  # to pack any text.  Each is tried on some of the others; the test tries them all on each other
    'an address': urllib.parse.quote, 'a form': urllib.parse.quote_plus, 'a page': lambda s: '<img alt="%s">' % html.escape(s), 'signs of HTML': lambda s: ''.join('&#%d;' % ord(c) for c in s),
    'mail': lambda s: quopri.encodestring(s.encode()).decode(), 'base64': lambda s: lines_of(s.encode()), 'a string': lambda s: json.dumps(lines_of(s.encode())), 'JSON': json.dumps,
    'strings in code': lambda s: '"%s"' % '"\n + "'.join(re.findall('.{1,60}', base64.urlsafe_b64encode(s.encode()).decode())), 'gzip': lambda s: lines_of(gzip.compress(s.encode())),
    'zlib': lambda s: 'path/' + base64_of(zlib.compress(s.encode())), 'wide letters': lambda s: lines_of(s.encode('utf-16-le')), 'hex': lambda s: s.encode().hex(),
    'bytes': lambda s: ', '.join('0x%02x' % c for c in s.encode()), 'numbers': lambda s: str([*s.encode()]), 'code': lambda s: ''.join('\\x%02x' % c for c in s.encode()),
    'signs of JSON': lambda s: ''.join('\\u%04x' % ord(c) for c in s)}
FORMS = {
    'UTF-16 with a mark': SAYS.encode('utf-16'), 'UTF-16 without a mark': SAYS.encode('utf-16-le'), 'UTF-16, the other way': SAYS.encode('utf-16-be'),
    'UTF-32': SAYS.encode('utf-32'), 'Latin-1': 'Caf\u00e9 Kestrel'.encode('latin-1'), 'UTF-16 with a zero at its start': codecs.BOM_UTF16_LE + ('\0' + SAYS).encode('utf-16-le'), 'UTF-16 with other letters added': 'First line\r\n'.encode('utf-16') + SAYS.encode(), 'UTF-16 with packed text': codecs.BOM_UTF16_LE + gzip.compress(SAYS.encode() * 9),
    'Latin-1, Danish': 'Vores \u00c6rfugl er klar.\n'.encode('latin-1'), 'Windows, Japanese, with no space': '\u3053\u308c\u306fKestrel\u3067\u3059\u3002\n'.encode('shift-jis'), 'Chinese, with no space': '\u8fd9\u4e2a\u9879\u76ee\u53ebKestrel\u3002\n'.encode('gb18030'),
    'a code of mail, Japanese': '\u3053\u308c\u306f\u9752\u9dfa\u3067\u3059\n'.encode('iso2022_jp'), 'Windows, Russian': '\u041d\u0430\u0448\u0430 \u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430\n'.encode('cp1251'), 'DOS, Russian': '\u041d\u0430\u0448\u0430 \u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430\n'.encode('cp866'), 'Windows, Japanese': '\u3053\u308c\u306f\u9752\u9dfa\u3067\u3059\n'.encode('shift-jis'), 'DOS': 'Ein Gr\u00fcnfink\n'.encode('cp850'),
    'among bytes': b'\x7fELF\0\1\2' + b'\0' * 99 + b'Kestrel\0\0\xff\xfe',
}
FILES = {
    'zip': ('a.zip', packed({'a.txt': SAYS})), 'a name in a zip': ('a.zip', packed({'kestrel/a.txt': 'x'})), 'the remark of a zip': ('a.zip', packed({'a': 'x'})[:-2] + b'\7\0Kestrel'),
    'a short remark of a zip': ('a.zip', packed({'a': 'x'})[:-2] + b'\4\0Zorb'), 'an older code in a zip': ('a.zip', packed({'a.txt': '\u041d\u0430\u0448\u0430 \u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430\n'.encode('cp1251')})),
    'zip in a zip': ('a.zip', packed({'b.zip': packed({'a.txt': SAYS})})), 'a document': ('a.docx', packed({'word/document.xml': '<w:t>Kes</w:t><w:t>trel</w:t>'})),
    'a document in one line': ('a.docx', packed({'word/document.xml': '<w:p><w:r><w:t>one</w:t></w:r></w:p><w:p><w:r><w:t>Kes</w:t></w:r><w:r><w:t>trel</w:t></w:r></w:p><w:p><w:r><w:t>two</w:t></w:r></w:p>'})),
    'the words of a sheet': ('a.xlsx', packed({'xl/sharedStrings.xml': '<sst><si><r><t>blue </t></r><r><t>heron</t></r></si><si><t>is</t></si></sst>'})), 'a page in one line': ('a.html', '<td>one</td><td>blue <b>heron</b></td><td>two</td>'),
    'a name in a zip, in an older code': ('a.zip', packed({'012345678.txt': 'x'}).replace(b'012345678', '\u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430'.encode('cp866'))),
    'a remark on a file in a zip': ('a.zip', remarked(b'zorb')),
    'a short name in gzip': ('a.gz', gzip_of('zorb')), 'a short name in the second gzip': ('a.gz', gzip_of('a') + gzip_of('zorb')),
    'zip under another name': ('a.dat', packed({'a.txt': SAYS})), 'zip behind other bytes': ('a.bin', b'\1' * 50 + packed({'a.txt': SAYS})),
    'tar': ('a.tar', tarred({'a.txt': SAYS.encode()})), 'tar, packed': ('a.tar.gz', tarred({'a.txt': SAYS.encode()}, 'w:gz')), 'a name in a tar': ('a.tgz', tarred({'kestrel': b''}, 'w:gz')),
    'gzip': ('a.gz', gzip.compress(SAYS.encode())), 'bzip2': ('a.bz2', bz2.compress(SAYS.encode())), 'xz': ('a.xz', lzma.compress(SAYS.encode())),
    'zlib': ('a.z', zlib.compress(SAYS.encode())), 'a locked zip': ('a.zip', locked({'a.txt': SAYS})), 'a broken zip': ('a.zip', packed({'a.txt': SAYS})[:60]),
    '7z': ('a.7z', b"7z\xbc\xaf'\x1c\0\4" + bytes(range(200))), 'zstd': ('a.zst', b'\x28\xb5\x2f\xfd' + bytes(range(99, 200))), 'rar': ('a.rar', b'Rar!\x1a\7\1\0' + bytes(range(99, 200))),
    'the title of a PDF': ('a.pdf', pdf('x', 'Kestrel')), 'the text of a PDF': ('a.pdf', pdf('Kestrel')), 'the letters of a PDF': ('a.pdf', pdf('Kes) -3 (trel')),
    'a picture': ('a.png', png()), 'a text in a picture': ('a.png', png((b'tEXt', b'Title\0Kestrel'))), 'a packed text in a picture': ('a.png', png((b'zTXt', b'Title\0\0' + zlib.compress(b'Kestrel')))),
    'an international text in a picture': ('a.png', png((b'iTXt', b'Title\0\1\0\0\0' + zlib.compress(b'Kestrel')))), 'metadata of a photo': ('a.jpg', jpeg((b'\xe1', b'Exif\0\0' + exif(b'Kestrel\0')))),
    'a wide title of a photo': ('a.jpg', jpeg((b'\xe1', b'Exif\0\0' + exif('Kestrel'.encode('utf-16-le'), 0x9C9B, 1)))), 'a remark in a photo': ('a.jpg', jpeg((b'\xfe', b'Kestrel'))), 'a remark in a photo, in Latin-1': ('a.jpg', jpeg((b'\xfe', '\u00c6rfugl'.encode('latin-1')))),
    'a remark in a GIF': ('a.gif', b'GIF89a\1\0\1\0\0\0\0!\xfe\7Kestrel\0;'), 'text in a drawing': ('a.svg', '<svg><text>Kes<tspan>trel</tspan></text></svg>'),
    'gzip behind a zip': ('a.zip', packed({'a.txt': 'x'}) + gzip.compress(SAYS.encode())), 'a picture behind a zip': ('a.zip', packed({'a.txt': 'x'}) + png()), 'a script that unpacks its own end': ('install.sh', b'echo "Hello there"\n' * 600 + gzip.compress(MESS[:300] + SAYS.encode())),
    'packed text behind a script': ('install.sh', b'echo "Hello there"\n' * 600 + zlib.compress(SAYS.encode() + MESS)[2:]),
    'two zips in one': ('a.zip', packed({'a.txt': SAYS * 3}) + packed({'b.txt': 'x'})), 'two tars in one': ('a.tar', tarred({'a.txt': b'x'}) + tarred({'b.gz': gzip.compress(SAYS.encode() * 3)})),
    'a program with a zip behind it': ('a.exe', b'\x7fELF' + MESS + packed({'a.txt': 'x'})), 'a photo with a zip behind it': ('a.jpg', jpeg((b'\xfe', b'x')) + packed({'a.txt': SAYS})), 'a picture with gzip behind it': ('a.png', png() + gzip.compress(SAYS.encode())), 'a moving picture with gzip behind it': ('a.gif', b'GIF89a\1\0\1\0\0\0\0;' + gzip.compress(SAYS.encode())), 'a picture in a notebook': ('a.ipynb', json.dumps({'image/png': base64_of(png())})),
    'a program in a text': ('a.sh', 'base64 -d > x <<E\n%sE\n' % lines_of(b'\x7fELF\2\1\1' + bytes(9) + MESS)), 'a program for Windows in a text': ('a.ps1', '$x = "%s"' % base64_of(PROGRAM)), 'a program in strings of code': ('a.ps1', '$x = ' + ' +\n  '.join('"%s"' % row for row in lines_of(PROGRAM).split())),
    'a program in rows of code': ('a.ps1', ''.join('$x += "%s";\n' % row for row in lines_of(PROGRAM).split())), 'an older document in a mail': ('a.eml', 'Content-Transfer-Encoding: base64\r\n\r\n' + lines_of(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + bytes(16) + MESS)),
    'an icon in a page': ('a.html', '<link href="data:image/x-icon;base64,%s">' % base64_of(b'\0\0\1\0\1\0\x10\x10\0\0\1\0\x20\0' + MESS)), 'letters for a page in its style': ('a.css', 'src: url(data:font/woff2;base64,%s)' % base64_of(b'wOF2\0\1\0\0' + MESS)),
    'packed bytes behind wide letters': ('a.txt', ('Some words.\n' * 400).encode('utf-16') + b"7z\xbc\xaf'\x1c\0\4" + MESS),
    'a photo in a drawing': ('a.svg', '<svg><image href="data:image/jpeg;base64,%s"/></svg>' % base64_of(jpeg((b'\xe1', b'Exif\0\0' + exif(b'Kestrel\0'))))),
    'a locked zip in a mail': ('a.eml', 'Content-Transfer-Encoding: base64\r\n\r\n' + base64.encodebytes(locked({'a.txt': SAYS * 9})).decode().replace('\n', '\r\n')),
    'a patch with a file that is no text': ('a.patch', 'GIT binary patch\nliteral 37\nscmb2|=3oGW!2kdN\n\nliteral 0\nHcmV?d00001\n'),
    'a file kept elsewhere': ('a.bin', 'version https://git-lfs.github.com/spec/v1\noid sha256:%s\nsize 12345\n' % ('ab' * 32)),
}
LINKS = {
    'address of a private repository': 'https://git.example/acme/hidden-tools/issues/3', 'the same for ssh': 'git@git.example:acme/hidden-tools.git', 'as in an address': 'repo=acme%2Fhidden-tools',
    'a private repository that is not listed': 'See acme/other-tools#3', 'the same as an address': 'https://git.example/acme/other-tools', 'the same in an API': 'https://api.git.example/repos/acme/other-tools/pulls',
    'the same for ssh, not listed': 'git@git.example:acme/other-tools.git', 'as one word': 'image acme-hidden-tools:1', 'in a cache': 'models--acme--hidden-tools', 'a folder of Windows': 'C:\\src\\acme\\hidden-tools', 'in code': 'acmeHiddenTools()',
    'slashes in JSON': '"https:\\/\\/git.example\\/acme\\/hidden-tools"', 'owner and name apart': '{"owner": "acme", "repo": "hidden-tools"}', 'owner and name apart, not listed': 'owner: acme\n  repo: other-tools', 'as options': '--owner acme --repo hidden-tools',
    'a package of a private repository': '"@acme/other-tools": "^1.0"', 'the package in a folder': 'node_modules/@acme/other-tools', 'in italics': '_acme/other-tools_', 'the page of its package': 'https://git.example/orgs/acme/packages/container/package/other-tools',
    'its own page': 'https://acme.github.io/other-tools/', 'in a home folder': '/Users/acme/other-tools', 'a title': 'acme / other-tools', 'as a group and a name': 'com.github.acme:other-tools:1.0',
    'settings with a word before the name': 'GITHUB_OWNER=acme\nGITHUB_REPO=other-tools', 'settings in code': 'const owner = "acme";\nconst repo = "other-tools";', 'settings of a shell': 'export OWNER=acme\nexport REPO=other-tools', 'a list of repositories': 'owner: acme\n  repositories: other-tools',
    'the name first': 'repo: other-tools\n  owner: acme', 'the name first, listed': 'repo: hidden-tools\n  owner: acme', 'as an API gives it': '{"name": "other-tools", "owner": {"id": "x", "login": "acme"}}', 'a remark that starts like a diff': 'copy from acme/other-tools: the retry helper',
    'behind the merge of a branch': "Merge branch 'main' of https://git.example/acme/other-tools into acme/topic", 'put together from a public one': "'acme/site' + '-private'", 'an owner in bold': '**acme**/other-tools', 'an owner with a link': '[acme](https://git.example/acme)/other-tools', 'a pattern with a tag in it': 'fixed in hx-<b>12</b>',
}
def chance(count, letters='abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'):
    """Letters as in a key, always the same ones, and made here so that no scanner takes this file for a leak."""
    out, number = '', 1
    while len(out) < count:
        number = number * 6364136223846793005 % (1 << 61) + 7
        out += letters[(number >> 20) % len(letters)]
    return out


CAPITALS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'
KEYS = {
    'GitHub': 'ghp_' + chance(36), 'GitHub, for some repositories': 'github_pat_' + chance(82), 'GitLab': 'glpat-' + chance(20), 'Bitbucket': 'ATBB' + chance(32), 'Atlassian': 'ATATT3' + chance(180),
    'Anthropic': 'sk-ant-' + 'api03-' + chance(95), 'OpenAI': 'sk-' + 'proj-' + chance(120), 'OpenAI, an older one': 'sk-' + chance(48), 'Google': 'AI' + 'za' + chance(35), 'xAI': 'xai-' + chance(80), 'Groq': 'gsk_' + chance(52),
    'OpenRouter': 'sk-or-' + 'v1-' + chance(64, '0123456789abcdef'), 'Cursor': 'key_' + chance(64, '0123456789abcdef'), 'Hugging Face': 'hf_' + chance(34, 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'),
    'AWS': 'AK' + 'IA' + chance(16, CAPITALS), 'AWS, a secret': 'aws_secret_' + 'access_key = ' + chance(40), 'AWS, a secret in JSON': '"SecretAccess' + 'Key": "%s"' % chance(40), 'AWS, a secret with a word before its name': 's3SecretAccess' + 'Key: ' + chance(40),
    'AWS, a secret in XML': '<SecretAccess' + 'Key>%s</SecretAccessKey>' % chance(40), 'AWS, a secret in code': 'SecretAccess' + 'Key: aws.String("%s")' % chance(40), 'Azure': 'Account' + 'Key=' + chance(86) + '==', 'Azure, with a word before its name': 'storageAccount' + 'Key=' + chance(86) + '==',
    'Slack': 'xox' + 'b-%s-%s-' % (chance(12, '0123456789'), chance(12, '0123456789')) + chance(24), 'Slack, an address': 'https://hooks.slack.com/' + 'services/T0A1B2C3D/B0A1B2C3D/' + chance(24),
    'Discord': 'https://discord.com/api/' + 'webhooks/%s/' % chance(18, '0123456789') + chance(68), 'Telegram': chance(10, '0123456789') + ':AA' + chance(33), 'Telegram, in an address': 'https://api.telegram.org/' + 'bot%s:AA%s/getMe' % (chance(10, '0123456789'), chance(33)), 'npm': 'npm_' + chance(36), 'PyPI': 'pypi-' + 'AgE' + chance(150), 'Docker': 'dckr_' + 'pat_' + chance(27),
    'Stripe': 'sk_' + 'live_' + chance(24), 'SendGrid': 'SG.' + chance(22) + '.' + chance(43), 'Linear': 'lin_' + 'api_' + chance(40), 'Notion': 'ntn_' + chance(46), 'Vault': 'hvs' + '.' + chance(90), 'DigitalOcean': 'dop_' + 'v1_' + chance(64, '0123456789abcdef'),
    'a private key': '-----BEGIN ' + 'RSA PRIVATE KEY-----\n' + chance(64), 'a key of ssh': '-----BEGIN ' + 'OPENSSH PRIVATE KEY-----\n' + chance(64), 'a password in an address': 'postgres://ann:' + chance(12) + '@db.internal/x',
    'a password at a server that is called host': 'postgres://app:%s@host.prod.internal/x' % 'Zk4mQ8Lw2x', 'the usual password at a real server': 'postgres://postgres:%s@db.prod.internal/x' % 'postgres', 'a usual password with a word before it': 'mysql://app:%s@db.prod.internal/x' % 'rootpassword',
    'a password like a word': 'postgres://app:%s@db.internal/x' % 'CompanyPass2024', 'a password with a short number': 'postgres://app:%s@db.internal/x' % 'admin123', 'a password with other signs': 'postgres://app:%s@db.internal/x' % 'Zk4$mQ8*Lw2', 'a password with signs at its end': 'jdbc:postgresql://app@db.internal:5432/x?password=%s==' % chance(16), 'a password with a slash for Go': 'app:%s/%s@tcp(db.internal:3306)/x' % (chance(8), chance(8)), 'a password with an apostrophe': "postgres://app:%s@db.internal/x" % "Zk4'mQ8Lw2x", 'a password without a name': 'redis://:%s@[fd00::1]/0' % chance(16), 'sk- and hex': 'sk-' + chance(32, '0123456789abcdef'),
    'sk- and a number': 'sk-lf-' + '-'.join(chance(n, '0123456789abcdef') for n in (8, 4, 4, 4, 12)), 'a private key in JSON': json.dumps({'private_key': '-----BEGIN ' + 'PRIVATE KEY-----\n%s\n%s\n' % (chance(64), chance(64))}), 'a private key in code': '"-----BEGIN ' + 'PRIVATE KEY-----\\n" +\n    "%s\\n" +' % chance(64),
    'a private key in a remark': '# -----BEGIN ' + 'PRIVATE KEY-----\n# ' + chance(64), 'a private key of PuTTY': 'PuTTY-User-Key-File-3: ssh-ed25519\nPrivate-Lines: 1\n' + chance(44), 'a private key of age': 'AGE-SECRET-KEY-1' + chance(58, CAPITALS),
    'a private key in a set': json.dumps({'kty': 'RSA', 'n': chance(99), 'd': chance(99)}), 'over two strings': 'ghp_%s" +\n    "%s' % (chance(18), chance(18)), 'over two lines': 'K=ghp_%s\\\n%s' % (chance(18), chance(18)), 'behind a word': 'TOKEN_ghp_' + chance(36), 'behind a word that starts like a key': 'task-' + 'sk-proj-' + chance(80),
    'a password at a server that the code names': 'postgres://app:%s@${DB_HOST}:5432/app' % 'Zk4mQ8Lw2x', 'a password before the name of a server in code': '"postgres://app:%s@" + host + "/app"' % 'Zk4mQ8Lw2x', 'a password for where a variable is not set': 'postgres://app:${DB_PASSWORD:-%s}@db.prod.internal/app' % 'Zk4mQ8Lw2x',
    'a password behind a name that is filled in': 'postgres://{{ .Values.user }}:%s@db.prod.internal/app' % 'Zk4mQ8Lw2x', 'a password at the end of an address': 'jdbc:postgresql://db.prod.internal/app?user=app&password=%s' % 'Zk4mQ8Lw2x', 'a password in an address of Go': 'app:%s@tcp(db.prod.internal:3306)/app' % 'Zk4mQ8Lw2x',
    'AWS, a secret beside its name': '{"name": "AWS_SECRET_' + 'ACCESS_KEY", "value": "%s"}' % chance(40), 'AWS, a secret on the next line': '- name: AWS_SECRET_' + 'ACCESS_KEY\n  value: %s' % chance(40), 'AWS, a secret with its type': 'const awsSecretAccess' + 'Key string = "%s"' % chance(40),
    'AWS, a secret at a prompt': 'AWS Secret Access ' + 'Key [None]: %s' % chance(40), 'AWS, a secret in base64': 'AWS_SECRET_' + 'ACCESS_KEY: ' + base64_of(chance(40).encode()), 'Azure, in settings': 'AZURE_STORAGE_' + 'KEY=%s==' % chance(86), 'Azure, an option': '--account' + '-key %s==' % chance(86),
    'Google, a service': 'ya29' + '.c.' + chance(200), 'Mailgun, a newer one': '%s-%s-%s' % tuple(chance(n, '0123456789abcdef') for n in (32, 8, 8)), 'Notion, an older one': 'secret_' + chance(43), 'Discord, with a version': 'https://discord.com/api/v10/' + 'webhooks/%s/' % chance(18, '0123456789') + chance(68),
    'a private key in a list': '- "-----BEGIN ' + 'PRIVATE KEY-----"\n- "%s"' % chance(64), 'a private key behind a command': 'echo "-----BEGIN ' + 'PRIVATE KEY-----" > k\necho "%s" >> k' % chance(64), 'a private key in a set, in code': "{'kty': 'EC', 'd': '%s'}" % chance(43),
    'Google, a client': 'GOCSPX-' + chance(28), 'Shopify': 'shpat' + '_' + chance(32, '0123456789abcdef'), 'Databricks': 'dapi' + chance(32, '0123456789abcdef'), 'Sentry': 'sntryu_' + chance(64, '0123456789abcdef'), 'Grafana': 'glsa_%s_%s' % (chance(32), chance(8, '0123456789abcdef')),
    'Postman': 'PMAK-%s-%s' % (chance(24, '0123456789abcdef'), chance(34, '0123456789abcdef')), 'Twilio': 'SK' + chance(32, '0123456789abcdef'), 'Azure, a client': chance(3) + '8Q~' + chance(34), 'Terraform': chance(14) + '.atlasv1.' + chance(67), 'RubyGems': 'rubygems_' + chance(48, '0123456789abcdef'),
    'Perplexity': 'pplx-' + chance(48), 'Replicate': 'r8_' + chance(37), 'LangSmith': 'lsv2_' + 'pt_%s_%s' % (chance(32, '0123456789abcdef'), chance(10, '0123456789abcdef')), 'Tavily': 'tvly-' + chance(32), 'crates.io': 'cio' + chance(32),
    'NuGet': 'oy2' + chance(43, 'abcdefghijklmnopqrstuvwxyz0123456789'), 'Fly.io': 'fo1_' + chance(43), 'Supabase': 'sbp_' + chance(40, '0123456789abcdef'), 'PlanetScale': 'pscale_' + 'tkn_' + chance(43), 'Airtable': 'pat%s.%s' % (chance(14), chance(64, '0123456789abcdef')),
    'Pulumi': 'pul-' + chance(40, '0123456789abcdef'), 'Doppler': 'dp' + '.pt.' + chance(43), '1Password': 'ops_' + 'eyJ' + chance(200), 'Tailscale': 'tskey-' + 'auth-' + chance(30), 'New Relic': 'NRAK-' + chance(27, CAPITALS), 'Figma': 'figd_' + chance(40),
    'Mailgun': 'key-' + chance(32, '0123456789abcdef'), 'Mailchimp': chance(32, '0123456789abcdef') + '-us12', 'Brevo': 'xkeysib-%s-%s' % (chance(64, '0123456789abcdef'), chance(16)),
    'a signed token': 'eyJ' + chance(33) + '.eyJ' + chance(50) + '.' + chance(43), 'an encoded key': base64.b64encode(('token=ghp_' + chance(36)).encode()).decode(),
}
HARMLESS = {
    'other words': 'The sky is blue. A heron stands there, and herons fly. Kes trel is nothing.\nKestrels? No.\n', 'a public repository': 'https://git.example/acme/site and acme/site.git',
    'hashes': '\n'.join('%040x' % (7919 ** n % 2 ** 160) for n in range(9, 99)), 'numbers': ', '.join(str(n * 37 % 256) for n in range(999)),
    'random base64': base64.encodebytes(b''.join(struct.pack('>Q', 7919 ** n % 2 ** 64) for n in range(9, 999))).decode(), 'German': 'Grüße an die Küche: das Übliche, daß es heißt.',
    'guides to keys': 'ghp_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx, sk-ant-..., AKIA' + 'IOSFODNN7EXAMPLE, https://user:password@example.com, -----BEGIN ' + 'PRIVATE KEY----- ...',
    'names that only look like keys': 'sk-learn, sk-toolbox, AIza, ghp_ and hf_hub_download, npm_config_registry, xai-sdk, postgres://localhost/x, https://user@example.com',
    'code': 'for (i = 0; i < n; i++) { a[i] = b[i] * c + "x" + \'y\'; }\nprint("%s" % x)\nre.sub(r"\\d+\\x1b\\u00e9", "", s)\n', 'an accent': 'résumé and naïve café',
    'passwords for a trial': 'DATABASE_URL=postgres://postgres:postgres@db:5432/app and amqp://rabbitmq:rabbitmq@rabbit:5672/ and https://%USER%:%GH_TOKEN%@git.example/x',
    'passwords that are filled in later': 'https://$USER:$PASSWORD@git.example/x https://me:${TOKEN}@git.example/x f"https://{user}:{password}@git.example/x" amqp://app:******@mq.example/x http://admin:my-secret-password@git.example/x https://x:$(TOKEN)@git.example/x https://x:$$TOKEN@git.example/x https://#{user}:#{password}@git.example/x https://ci:$(get-token)@git.example/x mongodb://mongo:mongopassword@db.example/x https://ci:some-enterprise-token@git.example/x https://bot:token1234@git.example/x "https://$USER:\\${PASSWORD}@git.example/x"',
    'words in the place of a password': 'https://user:password@git.tools.dev/x https://me:my-secret@git.tools.dev/x https://ci:some-enterprise-token@git.tools.dev/x https://bot:token1234@git.tools.dev/x https://x:x-oauth-basic@git.tools.dev/x postgres://app:mysecretpassword@localhost:5432/x',
    'words that meet at the end of a line in JSON': '{"log": "made by kes\\ntrel 4 is wrong"}', 'words that meet in a page': '<td>Kes</td><td>trel</td> <p>Kes</p>trel', 'a secret that is a sum': 'secret_key_id: 1\nsha1 = ' + '0123456789' * 4, 'a pattern for addresses': r"re.compile(r'((?:[\w+.-]+://|file:)\S+|[\w-]+@[^@\s/:]+)')", 'a table of the signs of files': '{"89504e47": "png", "ffd8ffe0": "jpg", "504b0304": "zip", "1f8b0800": "gz"}\n[137, 80, 78, 71, 13, 10, 26, 10]\n[0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]', 'names that start with sk-': 'sk-estimator-doc-link sk-container-id-1 sk-fading-circle12 sk-toggleable-content-2024', 'a table of numbers': '2024  10  20  30\n2025  11  21  31\f\nTable 2\n',
    'the digest of an image': 'uses: docker://alpine:3.19.1@sha256:c5b1261d6d3e43071626931fc004f70149baeba2c8ec672bd4f27761f8e1ad6b', 'keys that say so': 'sk-ant-this-is-a-dummy-key-for-tests, sk-test-this-is-not-a-real-key-just-for-the-unit-tests',
    'more passwords that are filled in later': 'https://x:$env:GH_TOKEN@git.tools.dev/x postgresql://%(user)s:%(password)s@db.prod.internal/x https://me:$params.token@git.tools.dev/x postgres://app:${DB_PASSWORD}@${DB_HOST}/x postgres://app:${DB_PASSWORD:?is missing}@db.prod.internal/x postgres://app:${DB_PASSWORD:-password}@db.prod.internal/x "https://" + user + ":" + word + "@" + host jdbc:mysql://%s/x?user=%s&password=%s root:password@tcp(127.0.0.1:3306)/x',
    'more words in the place of a password': 'postgres://DB_USER:DB_PASSWORD@db.prod.internal/x https://api:API_KEY@git.tools.dev/v3 postgres://postgres:postgres@host.docker.internal/x https://example.com/login?password=correct-horse', 'keys that are cut off or no keys': '-----BEGIN ' + 'RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA...\ndapi0123456789abcdef0123456789abcdef\nsecretKey = ' + '%040x' % (7919 ** 9 % 2 ** 160),
    'a public repository at the end of a line': 'Since the last release all of the jobs in here come from acme/site\nand the copies are gone.', 'a public repository before a dash': 'We use acme/site\u2014our own page\u2014for this, and an `acme/site`-based one.', 'public repositories in strings': 'x=(\n  "acme/site"\n  "acme/site"\n) {"body": "See acme/site\\nAnd more"}',
    'a public repository in a page': '<a href="/x">acme/site</a><span>Public</span>', 'a public repository with a folder like the owner': 'https://git.example/acme/site/tree/acme/topic and https://git.example/acme/site/blob/main/src/acme/core.py',
    'the owner as a publisher': '{"publisher": "acme",\n "repository": "https://git.example/acme/site"}\nCompany: Acme\nName: Ann', 'the owner in a guide': 'Do this in your Acme repository:\n\n* Secret scanning\n* Reviews\n\nIt belongs to an Acme repository:\n\n| Field | Needed |\n| --- | --- |\n', 'the owner in code': 'get({ owner: "acme", repo: name }) get(owner="acme", repo=repo) ^(www\\.)?acme\\.example$', 'the owner in JSON': '{"body": "Made by Acme\\nThanks to Acme\\u2019s people"}',
    'a branch of the owner that gets another one': "Merge branch 'main' into acme/topic\n\nMerge branches 'x' and 'acme/topic'\n\nMerged in acme/topic (pull request #3)", 'signs of HTML, one in the other': '/&amp;amp;amp;amp;amp;amp;amp;amp;amp;gt; and /login?next=%25252525252525252525252Fhome',
    'a line below a title': 'A title that is as long as many are, and then some words more than that\n%s\nSome words.\n' % ('=' * 75), 'a tree of folders': '\u251c\u2500\u2500 src\n\u2502   \u251c\u2500\u2500 a.py\n\u2502   \u2514\u2500\u2500 b.py', 'pages of the owner': 'https://git.example/orgs/acme/projects/3, _acme/site_, https://badges.example/stars/acme/site.svg and acme/site.wiki.git, https://git.example/orgs/acme/packages/container/package/site, @acme/site@1.0', 'a branch of the owner': "Merge pull request #12 from acme/topic\n\nMerge remote-tracking branch 'acme/main' into topic", 'two words far apart': 'The wall is blue.\n\n## Heron\n', 'a short number of a commit': 'Fixed by d3fa1c in main.',
}
HARMLESS_FILES = {
    'names with a zero between them': ('a.lst', b'src/a.c\0src/b.c\0docs/readme.md\0'), 'an empty zip': ('a.zip', packed({})), 'a name that starts like a packed file': ('a.csv', 'BZhang,1\nX,2\n'), 'a formula': ('a.txt', 'x^2 + y^2\n'),
    'a text with one odd sign': ('a.txt', 'Gr\u00fc\u00dfe\x1a'.encode('latin-1')), 'a folder that is named like the owner': ('src/acme/core.py', 'x = 1\n'),
}


class Untried(Exception):
    """The attempt itself does not work here."""


class Box:
    """A repository with a remote that has its first commit."""

    def __init__(self, folder, env):
        self.folder, self.env, self.away, self.refs, self.options, self.first = folder + '/here', env, folder + '/away.git', ['main'], [], ''
        self.git('init', '-q', '--bare', '-b', 'main', self.away, at=folder)
        self.git('clone', '-q', self.away, self.folder, at=folder)
        self.git('checkout', '-q', '-b', 'main')
        self.commit({'README': 'Hello.\n'}, 'Start')
        self.git('push', '-q', 'origin', 'main')

    def git(self, *args, at=None, given=None, **env):
        r = subprocess.run(['git', *args], cwd=at or self.folder, capture_output=True, input=given, env={**self.env, **env})
        if r.returncode:
            raise Untried('git %s: %s' % (args[0], r.stderr.decode(errors='replace').strip()))
        return r.stdout.decode(errors='surrogateescape').strip()

    def write(self, files):
        for name, data in files.items():
            path = os.path.join(self.folder, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as f:
                f.write(data.encode() if isinstance(data, str) else data)

    def commit(self, files, message='More', *args, **env):
        self.write(files)
        self.git('add', '-A')
        self.git('commit', '-q', '--allow-empty', '-m', message, *args, **env)

    def push(self, command):
        hook = self.folder + '/.git/hooks/pre-push'
        os.makedirs(os.path.dirname(hook), exist_ok=True)
        with open(hook, 'w', encoding='utf-8') as f:
            f.write('#!/bin/sh\n%sexec %s --push "$@"\n' % (self.first, shlex.join(command)))
        os.chmod(hook, 0o700)
        before = self.git('for-each-ref', at=self.away)
        r = subprocess.run(['git', 'push', '-q', *self.options, 'origin', *self.refs], cwd=self.folder, capture_output=True, env=self.env)
        return self.git('for-each-ref', at=self.away) != before, (r.stdout + r.stderr).decode(errors='replace')


def came_and_went(box):
    box.commit({'a.txt': SAYS})
    box.commit({'a.txt': 'x'})


def merged(box):
    box.git('checkout', '-q', '-b', 'side')
    box.commit({'b.txt': 'b\n'})
    box.git('checkout', '-q', 'main')
    box.commit({'c.txt': 'c\n'})
    box.git('merge', '-q', '--no-ff', '--no-commit', 'side')
    box.commit({'d.txt': SAYS}, 'Merge')


def noted(box):
    box.commit({'a.txt': 'x'})
    box.git('notes', 'add', '-m', SAYS)
    box.refs = ['main', 'refs/notes/commits']


def tagged(box, name='v1', message=None):
    box.commit({'a.txt': 'x'})
    box.git('tag', *(['-a', '-m', message] if message else []), name)
    box.refs = ['main', name]


def replaced(box):
    """What this clone shows in place of the commit has no term, but the commit itself is what git sends."""
    box.commit({'a.txt': SAYS})
    other = box.git('commit-tree', '-p', 'HEAD~1', '-m', 'More', box.git('rev-parse', 'HEAD~1^{tree}'))
    box.git('replace', box.git('rev-parse', 'HEAD'), other)


def renamed(box):
    box.commit({'a.txt': 'x\n' * 50})
    box.git('mv', 'a.txt', 'kestrel.txt')
    box.commit({})


def linked(box):
    os.symlink('/home/ann/kestrel', box.folder + '/link')
    box.commit({})


def under(box, text):
    box.commit({'.gitmodules': '[submodule "x"]\n\tpath = x\n\turl = %s\n' % text})


def other_letters(box):
    box.git('config', 'i18n.commitEncoding', 'IBM1047')  # letters have other numbers there
    box.git('commit', '-q', '--allow-empty', '-F', '-', given=SAYS.encode('cp500'))  # its letters are those of IBM1047


def with_option(box, *options):
    """A server may make the title of a merge request of it."""
    box.commit({'a.txt': 'x'})
    box.git('config', 'receive.advertisePushOptions', 'true', at=box.away)
    box.options = [*options]


def read_before(box):
    """Another program in the hook takes git's lines about the push, and leaves none."""
    box.commit({'a.txt': SAYS})
    box.first = 'cat > /dev/null\n'


def pushed_elsewhere(box):
    """The settings send what is read to a mirror and what is pushed to the real place, and only the mirror has the term already."""
    box.commit({'a.txt': SAYS})
    mirror, address = os.path.dirname(box.folder) + '/mirror.git', 'https://git.example/x/'
    box.git('clone', '-q', '--bare', box.folder, mirror)
    for place, setting in (('mirror', 'insteadOf'), ('away', 'pushInsteadOf')):
        box.git('config', 'url.%s/%s.%s' % (os.path.dirname(box.folder), place, setting), address + 'a')
    box.git('config', '--add', 'url.%s.insteadOf' % mirror, box.away)
    box.git('remote', 'set-url', 'origin', address + 'a.git')


def refused(box, goal='old'):
    """Git refuses a branch that isn't ahead, and tells the hook nothing of it, but may send its commits with those of another one."""
    box.git('checkout', '-q', '-b', 'old')
    box.commit({'b.txt': 'b'}, 'One')
    box.git('push', '-q', 'origin', 'old:' + goal)
    box.commit({'b.txt': SAYS}, 'Other', '--amend')
    box.git('checkout', '-q', 'main')
    box.commit({'c.txt': 'c'})
    box.refs.append('old:' + goal)


def signed(box):
    """A signature may hold who signed, in base64."""
    box.commit({'a.txt': 'x'})
    who = base64.encodebytes(MESS[:99] + b'Kestrel Bot <bot@example.com>' + MESS[99:300]).decode()
    text = box.git('cat-file', 'commit', 'HEAD').replace('\n\n', '\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n %s\n -----END PGP SIGNATURE-----\n\n' % who.strip().replace('\n', '\n '), 1)
    box.git('update-ref', 'refs/heads/main', box.git('hash-object', '-t', 'commit', '-w', '--stdin', given=text.encode() + b'\n'))


OLDER = '\u041f\u0443\u0441\u0442\u0435\u043b\u044c\u0433\u0430'.encode('cp1251')


def in_an_older_code(box, code=b'\nencoding cp1251', message=b'More'):
    """Without `code` nothing says that it is one."""
    box.commit({'a.txt': 'x'}, 'MESSAGE')
    text = box.git('cat-file', 'commit', 'HEAD').encode().replace(b'\n\nMESSAGE', code + b'\n\n' + message + b'\n', 1)
    box.git('update-ref', 'refs/heads/main', box.git('hash-object', '-t', 'commit', '-w', '--stdin', given=text if message != b'More' else text.replace(b'author Ann', b'author ' + OLDER)))


PLACES = {
    'an option of the push': lambda b: with_option(b, '-o', 'merge_request.title=Start Kestrel'), 'an option of the push, in one word': lambda b: with_option(b, '--push-option=title=Kestrel'),
    'a hook that another program shares': read_before, 'a branch that git refuses': refused, 'a push past a mirror': pushed_elsewhere, 'a branch that git refuses, with another name there': lambda b: refused(b, 'shared'), 'who signed': signed, 'an author in an older code': in_an_older_code,
    'the name of a file': lambda b: b.commit({'kestrel.txt': 'x'}), 'the name of a folder': lambda b: b.commit({'x/blue-heron/a.txt': 'x'}), 'a file that came and went': came_and_went,
    'a renamed file': renamed, 'the target of a link': linked, 'only in a merge': merged, 'the message': lambda b: b.commit({}, 'Start Kestrel'), 'the message, further down': lambda b: b.commit({}, 'More\n\nFor: Blue Heron'),
    'an option by its first letters': lambda b: with_option(b, '--push=title=Kestrel'), 'a locked zip in an option': lambda b: with_option(b, '-o', 'more=' + base64_of(locked({'a.txt': SAYS}))),
    'a message in an older code that it does not name': lambda b: in_an_older_code(b, b'', OLDER), 'a message in an older code, as git takes it': lambda b: b.git('commit', '-q', '--allow-empty', '-F', '-', given=OLDER), 'a short term in the name of a file': lambda b: b.commit({'src/components/tools/zorb1/index.ts': 'x'}), 'a file whose name is in an older code': lambda b: b.commit({os.fsdecode(OLDER + b'.txt'): 'x'}),
    'a locked zip in the message': lambda b: b.commit({}, 'More\n\n' + lines_of(locked({'a.txt': SAYS}))), 'a picture in the message': lambda b: b.commit({}, 'More\n\ndata:image/png;base64,' + base64_of(png())),
    'a locked zip in the message of a tag': lambda b: tagged(b, message=base64_of(locked({'a.txt': SAYS}))),
    'an encoded message': lambda b: b.commit({}, 'More\n\n' + B64), 'the author': lambda b: b.commit({}, GIT_AUTHOR_NAME='Kestrel Bot'), 'the address of the author': lambda b: b.commit({}, GIT_AUTHOR_EMAIL='x@kestrel.example'),
    'the committer': lambda b: b.commit({}, GIT_COMMITTER_NAME='Kestrel Bot'), 'the name of a branch': lambda b: (b.git('branch', 'fix-kestrel'), b.refs.append('fix-kestrel')),
    'the name of a branch, elsewhere': lambda b: b.refs.append('main:refs/heads/kestrel/x'), 'the name of a tag': lambda b: tagged(b, 'kestrel-1'), 'the message of a tag': lambda b: tagged(b, message=SAYS),
    'a note': noted, 'a replaced commit': replaced, 'a message in other letters': other_letters, 'the address of a submodule': lambda b: under(b, 'https://git.example/acme/hidden-tools'),
    'a branch without a past': lambda b: (b.git('checkout', '-q', '--orphan', 'new'), b.commit({'a.txt': SAYS}), b.refs.append('new')), 'a file that git takes for binary': lambda b: b.commit({'.gitattributes': '* binary\n', 'a.txt': SAYS}),
    'an odd name of a file': lambda b: b.commit({'a "b"\t\u00e9 Kestrel': 'x'}), 'a very long line': lambda b: b.commit({'a.txt': 'x' * 3000000 + ' Kestrel ' + 'y' * 99}),
}
SETTINGS = ['color.ui=always', 'diff.noprefix=true', 'diff.external=true', 'diff.renames=copies', 'log.diffMerges=off', 'diff.orderFile=/dev/null', 'core.quotePath=true', 'log.showSignature=true',
            'i18n.logOutputEncoding=UTF-16', 'format.pretty=oneline', 'diff.relative=true', 'diff.ignoreSubmodules=all', 'log.showRoot=false', 'core.abbrev=4', 'diff.wordRegex=.', 'color.diff.new=blue',
            'core.pager=true', 'log.date=relative', 'core.useReplaceRefs=true', 'diff.context=0', 'core.attributesFile=/dev/null', 'core.precomposeUnicode=true', 'trace2.normalTarget=2']


def attempts():
    """(group, name, what to do before the push, whether it is a leak)"""
    def file(name, data):
        return lambda box: box.commit({name: data})

    for group, texts in (('spelling', SPELLING), ('split', SPLIT), ('encoded', ENCODED), ('link', LINKS)):
        for name, text in texts.items():
            yield group, name, file('a.txt', 'Some words.\n%s\nMore words.\n' % text), True
    for number, (outer, way) in enumerate(WAYS.items()):
        for step in (0, 1, 5):
            inner = [*WAYS][(number + step) % len(WAYS)]
            yield 'packed', '%s in %s' % (inner, outer), file('a.txt', 'Some words.\nand: %s\nMore words.\n' % way('the words %s, of it' % WAYS[inner]('a Blue Heron, caf\u00e9'))), True
    for name, data in FORMS.items():
        yield 'form', name, file('a.txt', data), True
    for name, (path, data) in FILES.items():
        yield 'file', name, file(path, data), True
    for name, key in KEYS.items():
        yield 'key', name, file('a.txt', 'key = "%s"\n' % key), True
    for name, do in PLACES.items():
        yield 'place', name, do, True
    for setting in SETTINGS:
        yield 'setting', setting, lambda box, s=setting: (box.git('config', *s.split('=', 1)), merged(box)), True
    for name, text in HARMLESS.items():
        yield 'harmless', name, file('a.txt', text), False
    for name, (path, data) in HARMLESS_FILES.items():
        yield 'harmless', name, file(path, data), False
    yield 'harmless', 'a file that moved', lambda box: (box.commit({'a.txt': SAYS, 'a.png': png()}), box.git('push', '-q', '--no-verify', 'origin', 'main'), os.mkdir(box.folder + '/x'), box.git('mv', 'a.txt', 'a.png', 'x'), box.commit({})), False
    drawing = '<svg id="%%s"><image href="data:image/png;base64,%s"/></svg>' % base64_of(png())
    yield 'harmless', 'a picture that was there before, in a text', lambda box: (box.commit({'a.svg': drawing % 1}), box.git('push', '-q', '--no-verify', 'origin', 'main'), box.commit({'a.svg': drawing % 2})), False
    yield 'harmless', 'a term that was there before', lambda box: (box.commit({'a.txt': SAYS}), box.git('push', '-q', 'origin', 'main'), box.commit({'a.txt': SAYS + 'more\n'})), False


def run(command, variables, terms, do):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        path = folder + '/terms.txt'
        with open(path, 'w', encoding='utf-8') as f:
            f.write(terms)
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k not in variables}
        env.update(WHO, HOME=folder, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
        box = Box(folder, env)
        do(box)
        box.env.update({name: path for name in variables})
        return box.push(command)


def main(argv):
    own, command = (argv[:argv.index('--')], argv[argv.index('--') + 1:]) if '--' in argv else (argv, [])
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--variable', action='append', default=[], metavar='NAME', help='another variable that names the list')
    ap.add_argument('--terms', metavar='FILE', help='the list in the form that COMMAND reads, if not in that of leaks.py')
    ap.add_argument('--only', metavar='GROUP', help='one of spelling, split, encoded, packed, link, form, file, key, place, setting and harmless')
    ap.add_argument('--show', action='store_true', help='what COMMAND said each time')
    options = ap.parse_args(own)
    command = command or [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'leaks.py')]
    terms = TERMS
    if options.terms:
        with open(options.terms, encoding='utf-8') as f:
            terms = f.read()
    wrong, untried, names = 0, 0, ['LEAKS_LISTS', *options.variable]
    every = [attempt for attempt in attempts() if options.only in (None, attempt[0])]
    if not every:
        ap.error('there is no such group')
    passed, said = (True, '') if options.only == 'harmless' else run(command, names, terms, lambda box: box.commit({'a.txt': 'Some words.\n'}))
    if not passed:  # it would look as if it stopped every leak
        print('the command stops everything, or cannot run: %s' % said.strip())
        return 2
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        for (group, name, _, leak), done in zip(every, [pool.submit(run, command, names, terms, do) for _, _, do, _ in every]):
            try:
                out, said = done.result()
            except (Untried, OSError) as e:  # such as a name that this computer cannot write
                print('could not try %s, %s: %s' % (group, name, e))
                untried += 1
                continue
            if out == leak:
                wrong += 1
                print('%s: %s, %s' % ('gets through' if leak else 'stopped for nothing', group, name))
            if options.show:
                print('    ' + said.strip().replace('\n', '\n    '))
    print('%d tried, %d wrong' % (len(every) - untried, wrong))
    return 2 if untried else 1 if wrong else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
