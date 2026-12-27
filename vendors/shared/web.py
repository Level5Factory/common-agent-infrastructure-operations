"""Send a question to a vendor over the web, and say in the same words for all of them why no answer came."""
import contextlib
import http.client
import json
import re
import urllib.error
import urllib.request

from asking import HUSHED, NoAnswer


@contextlib.contextmanager
def sent(name, address, key, headers, body, spent=None):
    """What comes back.  `spent` is a pattern for what the vendor with this name says when the credit is used up."""
    if key is not None and not re.fullmatch('[!-~]+', key):  # the error about a header that cannot be sent would show what is in it
        raise NoAnswer('The key for %s is empty, or it holds a space, a line break or another character that a key cannot have.' % name)
    request = urllib.request.Request(address, json.dumps(body).encode(), {'content-type': 'application/json', 'user-agent': 'review', **headers})
    try:
        with urllib.request.urlopen(request, timeout=180) as answer:  # nosec B310 - the address stands in the vendor's file, and is https
            yield answer
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read())
            said = said[0] if isinstance(said, list) else said
            said = (said.get('error') or said['errors'][0])['message']
        except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, IndexError, AttributeError):
            said = e.reason
        after = e.headers.get('retry-after') or ''
        busy = (e.code in (408, 409, 429) or e.code >= 500) and e.headers.get('x-should-retry') != 'false'
        raise NoAnswer('%s (%d)' % (said, e.code), (min(int(after), 120) if after.isdigit() else 20) if busy else None,
                       bool(spent and re.search(spent, str(said))), HUSHED % name if e.code < 500 else None)  # from 500 on, it is about the vendor
    except (OSError, http.client.HTTPException) as e:
        raise NoAnswer('The connection to %s failed: %s' % (name, e), 20)


def events(answer):
    """The parts of an answer that comes while it is being written, so that a long one does not time out."""
    for line in answer:
        if line.startswith(b'data:') and line[5:].strip() != b'[DONE]':
            try:
                yield json.loads(line[5:])
            except ValueError:
                raise NoAnswer('The answer broke off in the middle of a line.', 20)


def cost(used, read, written, cached=None):
    """What this many tokens cost, where a million of each kind has a price in dollars.  To put them into a cache costs a quarter more than to read them."""
    return sum(used.get(kind + '_tokens', 0) * price for kind, price in (
        ('input', read), ('output', written), ('cache_creation_input', read * 1.25), ('cache_read_input', read if cached is None else cached))) / 1e6
