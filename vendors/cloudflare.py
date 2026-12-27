"""Ask a model at Cloudflare Workers AI, in OpenAI's form: https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/

The key is the number of the account and the API token with a colon between them, because Cloudflare wants both.  See asking.py for what a
vendor's file does.

Cloudflare does not train on what it gets, unless you allow it: https://developers.cloudflare.com/workers-ai/platform/privacy/ on 2026-12-22.
"""
import os
import re

from asking import NoAnswer
from shared import chat

NAME = 'Cloudflare Workers AI'
API = 'https://api.cloudflare.com/client/v4/accounts/%s/ai/v1'
MODEL = '@cf/openai/gpt-oss-120b'
LACKS = ('form', 'same')
EFFORTS = ('low', 'medium', 'high')
PRIVATE = True
# Dollars for a million tokens, read and written: https://developers.cloudflare.com/workers-ai/models/gpt-oss-120b/ on 2026-12-22
PRICES = {'@cf/openai/gpt-oss-120b': (.35, .75)}


def answer(asked, limit, used, begun):
    account, _, token = os.environ['API_KEY'].strip().partition(':')
    if not re.fullmatch('[0-9a-f]{32}', account) or not token:
        raise NoAnswer('The key for Cloudflare has to be the number of the account and an API token, with a colon between them, but %s.' % (
            'the token is missing' if not token else 'that is no number of an account' if account else 'the number is missing'))
    return chat.answer(NAME, API % account, token, PRICES, asked, limit, used, begun)
