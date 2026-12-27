"""Ask a free model through the gateway of Kilo Code, in OpenAI's form: https://kilo.ai/docs/gateway/authentication  See asking.py for what a
vendor's file does.

It works without a key, and then a limit holds for each internet address, which machines of a code host share with strangers.  What it gets may go
to vendors that keep it and train on it, and some of these allow it for a trial only: https://kilo.ai/docs/gateway/models-and-providers on 2026-12-22.
So compare with it, but let no work depend on it.
"""
import os

from shared import chat

NAME = 'the Kilo gateway'
API = 'https://api.kilo.ai/api/gateway'
MODEL = 'kilo-auto/free'  # it picks one of the free models, and the answer says which
LACKS = ('form', 'effort', 'same')


def answer(asked, limit, used, begun):
    return chat.answer(NAME, API, os.environ.get('API_KEY', '').strip() or None, {'kilo-auto/free': (0, 0)}, asked, limit, used, begun)
