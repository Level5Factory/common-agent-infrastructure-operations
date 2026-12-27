"""Ask a model in the form of OpenAI's Chat Completions, which most vendors understand: https://platform.openai.com/docs/api-reference/chat

The file of such a vendor says where to ask, for which name and price, and calls `answer`.  What else is special about it stays there.
"""
import hashlib
import hmac
import re
import secrets

from asking import NoAnswer, hushed

from shared import web


def border_for(key):
    """What stands before each file, so that no file can pretend to be another one, or the question.  It is the same with the same key, because a
    cache only finds what begins in the same way."""
    return hmac.new(key.encode(), b'border', hashlib.sha256).hexdigest()[:16] if key else secrets.token_hex(8)


def message(asked, secret):
    """The question as this form has it, with that secret in the line before each file."""
    if any(secret in (name + text).lower() for name, text in asked['files']):
        raise NoAnswer('Nobody was asked, because one of the files has the line in it that keeps the files apart. Nothing has that by chance, so look who wrote it. A new key gives another line.')
    border = '======== %s ' % secret
    files = ''.join('%s%s\n%s\n' % (border, name, text) for name, text in asked['files'])
    body = {'model': asked['model'], 'stream': True, 'stream_options': {'include_usage': True}, 'max_tokens': asked['most'], 'messages': [
        {'role': 'system', 'content': '%s\n\nEach file begins after a line with `%s` and its name. The last such line has the name `question`.' % (asked['brief'], border.strip())},
        {'role': 'user', 'content': '%s%squestion\n%s' % (files, border, asked['question'])}]}
    if asked.get('effort'):
        body['reasoning_effort'] = asked['effort']
    if 'form' in asked:
        body['response_format'] = {'type': 'json_schema', 'json_schema': {'name': 'answer', 'strict': True, 'schema': asked['form']}}
    return body


def answer(name, api, key, prices, asked, limit, used, begun):
    """What asking.py wants, from the vendor with this name at the address `api`.  Without a key, `key` is None.  `prices` has what a model costs.

    Nobody counts beforehand here, so three bytes are taken for a token, which is rather too few."""
    secret = border_for(key)
    body = message(asked, secret)
    size = len(str(body['messages']).encode()) // 3
    if limit - size < asked['most']:
        raise NoAnswer('%s was not asked%s, because `max-tokens` leaves too little for all that it has to read and a full answer. Make that smaller or the limit larger.' % (
            name, ' again' if used['output_tokens'] else ''))
    text, stop, took = '', None, {'input_tokens': 0, 'output_tokens': 0}
    try:
        with web.sent(name, api + '/chat/completions', key, {'authorization': 'Bearer %s' % key} if key else {}, body) as sent:
            for event in web.events(sent):
                if event.get('error'):
                    fault = event['error'] if isinstance(event['error'], dict) else {'message': event['error']}
                    raise NoAnswer('%s broke off: %s' % (name, fault.get('message')), 20, public=hushed(name, bool(re.fullmatch('5..', str(fault.get('code'))))))
                if not took['output_tokens']:
                    begun()
                    took = {'input_tokens': size, 'output_tokens': asked['most']}  # only the end says how many there are
                used['model'] = event.get('model') or used['model']
                for choice in event.get('choices') or []:
                    text += (choice.get('delta') or {}).get('content') or ''
                    stop = choice.get('finish_reason') or stop
                if event.get('usage'):
                    read, cached = event['usage']['prompt_tokens'], (event['usage'].get('prompt_tokens_details') or {}).get('cached_tokens') or 0
                    # what the model thinks is not in `completion_tokens` everywhere
                    took = {'input_tokens': read - cached, 'cache_read_input_tokens': cached,
                            'output_tokens': max(event['usage'].get('completion_tokens') or 0, (event['usage'].get('total_tokens') or 0) - read)}
    finally:
        used.update({k: used.get(k, 0) + n for k, n in took.items() if n or k in used})
        price = prices.get(asked['model'])
        used['cost_usd'] = None if price is None or used['cost_usd'] is None else round(used['cost_usd'] + web.cost(took, *price), 6)
    if stop == 'length':
        raise NoAnswer('The answer did not fit in {:,} tokens, and the next one most likely would not either. Make what it has to read smaller or the `effort` lower.'.format(asked['most']))
    if stop != 'stop':
        raise NoAnswer('%s stopped early: %s.' % (name, stop or 'the answer broke off'), None if stop else 20)
    return re.sub(secret, '...', text, flags=re.I)  # who reads the answer must not learn it
