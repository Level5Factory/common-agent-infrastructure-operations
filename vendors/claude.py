"""Ask a model through the Claude API: https://platform.claude.com/docs/en/api/messages.  See asking.py for what a vendor's file does.

Unless you allow it, Anthropic does not train on what comes through this API: https://privacy.claude.com/en/articles/7996868-is-my-data-used-for-model-training
on 2026-12-22.
"""
import json
import os

from asking import NoAnswer, hushed
from shared import web

NAME = 'the Claude API'
PRIVATE = True
API = 'https://api.anthropic.com/v1/messages'
MODEL = 'claude-opus-5-6'
# Dollars for a million tokens, read and written: https://platform.claude.com/docs/en/about-claude/pricing on 2026-12-22
PRICES = {'claude-fable-5-2': (8, 40, .2), 'claude-opus-5-6': (4, 20, .2), 'claude-opus-5-5': (4, 20, .2), 'claude-opus-4-8': (5, 25, .5),
          'claude-sonnet-5-6': (2, 10, .1), 'claude-sonnet-5-5': (2, 10, .1), 'claude-haiku-5-5': (.1, .5, .01)}
LARGE = {'claude-haiku-5-5': (100000, (.5, 2.5, .05))}  # above so many tokens to read, the cached ones too, all of a request costs this
SPENT = 'credit balance is too low'  # https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers
SERVERS = ('api_error', 'overloaded_error', 'timeout_error')  # faults of its own: https://platform.claude.com/docs/en/api/errors on 2026-12-27
CACHED = {'cache_control': {'type': 'ephemeral'}}  # what comes up to here costs a quarter more, and next to nothing if it is read again within five minutes


def message(asked):
    documents = [{'type': 'document', 'title': name, 'source': {'type': 'text', 'media_type': 'text/plain', 'data': text}} for name, text in asked['files']]
    if asked['same']:
        documents[asked['same'] - 1].update(CACHED)
    return {'model': asked['model'], 'thinking': {'type': 'adaptive'}, 'max_tokens': asked['most'],
            'output_config': {'effort': asked['effort'], 'format': {'type': 'json_schema', 'schema': asked['form']}},
            'fallbacks': 'default',  # a safety filter can stop a review of harmless security work: then another model may do it
            'system': asked['brief'], 'messages': [{'role': 'user', 'content': [*documents, {'type': 'text', 'text': asked['question']}]}]}


def claude(path, body):
    """What the Claude API sends back for a request."""
    key = os.environ['API_KEY'].strip()
    return web.sent(NAME, API + path, key, {'anthropic-version': '2026-10-21', 'x-api-key': key, 'anthropic-beta': 'server-side-fallback-2026-07-01'}, body, SPENT)


def answer(asked, limit, used, begun):
    """Only the end of an answer says how many tokens it has.  One that breaks off counts with as many as it was allowed."""
    body = message(asked)
    with claude('/count_tokens', {k: body[k] for k in ('model', 'thinking', 'output_config', 'system', 'messages')}) as counted:
        size = json.load(counted)['input_tokens']
    most = body['max_tokens']
    if limit - size < most:
        # without the numbers, which not everybody may see: see SHOW_USAGE
        raise NoAnswer('Claude was not asked' + (' again' if used['output_tokens'] else '') + ', because `max-tokens` leaves too little for all that it has to read and a full answer. Make that smaller or the limit larger.')
    text, stop = None, None
    took = {'input_tokens': 0, 'output_tokens': 0, 'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 0}
    try:
        with claude('', {**body, 'stream': True}) as sent:
            # in pieces, while it is being written, so that a long one does not time out
            for event in web.events(sent):
                kind = event['type']
                if kind == 'message_start':
                    used['model'] = event['message']['model']
                    took.update({k: event['message']['usage'].get(k) or 0 for k in took})
                    begun()
                elif kind == 'content_block_start':
                    took['output_tokens'] = most
                    if event['content_block']['type'] == 'text':
                        text = ''  # the last text is the answer
                elif kind == 'content_block_delta' and event['delta']['type'] == 'text_delta':
                    text += event['delta']['text']
                elif kind == 'message_delta':
                    stop = event['delta']['stop_reason']
                    took.update({k: event['usage'].get(k) or took[k] for k in took})
                elif kind == 'error':
                    raise NoAnswer(event['error']['message'], 20, public=hushed(NAME, event['error'].get('type') in SERVERS))
                elif kind == 'message_stop':
                    break
            else:
                raise NoAnswer('The Claude API broke off its answer.', 20)
    finally:
        used.update({k: used.get(k, 0) + n for k, n in took.items() if n or k in used})
        above, more = LARGE.get(used['model'], (float('inf'), None))  # another model may have answered the time before
        prices = more if sum(n for k, n in took.items() if k.endswith('input_tokens')) > above else PRICES.get(used['model'])
        used['cost_usd'] = None if prices is None or used['cost_usd'] is None else round(used['cost_usd'] + web.cost(took, *prices), 6)
    if stop == 'max_tokens':
        raise NoAnswer('The answer did not fit in {:,} tokens, and the next one most likely would not either. Make what it has to read smaller or the `effort` lower.'.format(most))
    if stop != 'end_turn':
        # an answer that did not fit the wanted form can do so the next time
        raise NoAnswer('Claude stopped early: %s.' % stop, 0 if stop == 'schema_enforcement_failed' else None)
    return text
