"""Minimal stdlib Slack Web API transport. No tokens in argv, state or errors."""
import json
import os
from pathlib import Path
import re
import stat
import urllib.error
import urllib.parse
import urllib.request


class SlackError(RuntimeError):
    def __init__(self, code):
        self.code = code if re.fullmatch(r'[a-z_]+', str(code)) else 'unknown_error'
        super().__init__('Slack API error: ' + self.code)


class RateLimited(SlackError):
    def __init__(self, retry_after):
        super().__init__('ratelimited')
        try:
            self.retry_after = max(1, int(retry_after))
        except (TypeError, ValueError):
            self.retry_after = 60


def token(kind):
    name = 'SLACK_' + kind.upper() + '_TOKEN'
    value = os.environ.get(name)
    if value:
        return value.strip()
    path = os.environ.get(name + '_FILE')
    if not path:
        raise ValueError('configure_' + name + '_or_' + name + '_FILE')
    p = Path(path).expanduser()
    if not p.is_file() or stat.S_IMODE(p.stat().st_mode) != 0o600:
        raise ValueError('token_file_must_be_a_private_regular_file_mode_0600')
    value = p.read_text().strip()
    if not value:
        raise ValueError('token_file_is_empty')
    return value


def default_user_token():
    return token('user')


def default_bot_token():
    return token('bot')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(NoRedirect())
ALLOWED_METHODS = {'auth.test', 'conversations.replies', 'conversations.history',
                   'chat.postMessage', 'chat.getPermalink', 'reactions.add', 'reactions.get'}


def api_call(method, credential, params=None, json_body=None):
    if method not in ALLOWED_METHODS:
        raise ValueError('unsupported_slack_method')
    url = 'https://slack.com/api/' + method
    data = None
    if params:
        url += '?' + urllib.parse.urlencode(params)
    headers = {'Authorization': 'Bearer ' + credential, 'User-Agent': 'slack-task-followup/0.1'}
    if json_body is not None:
        headers['Content-Type'] = 'application/json; charset=utf-8'
        data = json.dumps(json_body).encode()
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with OPENER.open(request, timeout=25) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise RateLimited(exc.headers.get('Retry-After')) from None
        raise SlackError('http_error') from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise SlackError('transport_error') from None
    if not isinstance(payload, dict):
        raise SlackError('invalid_response')
    if not payload.get('ok'):
        raise SlackError(payload.get('error', 'unknown_error'))
    return payload


def add_reactions(credential, channel, ts, emojis):
    for emoji in emojis:
        try:
            api_call('reactions.add', credential,
                     json_body={'channel': channel, 'timestamp': ts, 'name': emoji})
        except SlackError as exc:
            if exc.code != 'already_reacted':
                raise
        # Read-back verifies that this user actually owns the reaction.
        user = api_call('auth.test', credential)['user_id']
        result = api_call('reactions.get', credential, params={'channel': channel, 'timestamp': ts})
        reactions = result.get('message', {}).get('reactions', [])
        if not any(r.get('name') == emoji and user in r.get('users', []) for r in reactions):
            raise SlackError('reaction_verification_failed')
