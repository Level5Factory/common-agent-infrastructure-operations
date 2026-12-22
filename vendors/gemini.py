"""Ask a Gemini model through the Gemini API, in OpenAI's form: https://ai.google.dev/gemini-api/docs/openai  See asking.py for what a vendor's file does.

What the free tier gets, Google uses to improve its products, and people may read it.  What a paid account sends, it does not use:
https://ai.google.dev/gemini-api/terms on 2026-12-22.  A key does not tell which of the two it is, so take care with private text.
"""
import os

from shared import chat

NAME = 'the Gemini API'
API = 'https://generativelanguage.googleapis.com/v1beta/openai'
MODEL = 'gemini-4-hydrogen'
EFFORTS = ('low', 'medium', 'high')
# Dollars for a million tokens, read, written and read from the cache, at the paid tier: https://ai.google.dev/gemini-api/docs/pricing on 2026-12-22
PRICES = {'gemini-4-hydrogen': (1.5, 7.5, .075), 'gemini-helium': (1.5, 7.5, .075)}


def answer(asked, limit, used, begun):
    return chat.answer(NAME, API, os.environ['API_KEY'].strip(), PRICES, asked, limit, used, begun)
