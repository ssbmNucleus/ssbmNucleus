"""Lucky Stats' public read-only API and the tab's session cache."""

import json
import logging
import math
import time
from collections import OrderedDict
from concurrent.futures import Future
from contextlib import contextmanager
from datetime import timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from threading import Thread

import requests
from urllib3.exceptions import HTTPError

from core.log_redaction import redact_tokens
from tracker.luckystats import payloads


API = 'https://luckystats.gg/api/v1'
PLAYER_TTL = 24 * 60 * 60
PLAYER_BATCH_SIZE = 25
REGION_TTL = 6 * 60 * 60
EVENT_TTL = PLAYER_TTL
FANTASY_TTL = 60 * 60
PLAYER_SOURCES = ('luckystats', 'startgg', 'parrygg')
EVENT_SOURCES = (*PLAYER_SOURCES, 'liquipedia')
PAID_TIERS = {'premium', 'power', 'power_user', 'power-user', 'power user', 'poweruser'}
_CACHE_LIMIT = 128
_TIME_LIMIT = 10
_RESPONSE_LIMIT = 2 * 1024 * 1024
_UNREACHABLE = 'Could not reach Lucky Stats. Check your connection and try again.'
_INVALID_DATA = 'Lucky Stats returned data Tracker could not read.'
_log = logging.getLogger(__name__)

_ERRORS = {
    401: 'Lucky Stats did not accept this API key. Create or copy a valid key in Account Settings.',
    403: 'This API key cannot access that Lucky Stats data. Check your plan, league membership, or API access.',
    404: 'Lucky Stats could not find this data.',
    409: 'This ID matches more than one source. Choose which source to use.',
    429: 'Lucky Stats has reached its request limit.',
    503: 'Lucky Stats is temporarily unavailable. Try again in a moment.',
}


class LuckyStatsError(Exception):
    def __init__(self, status, message=None, *, sources=()):
        super().__init__(message or _ERRORS.get(status, 'Lucky Stats could not complete the request.'))
        self.status = status
        self.sources = sources


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('Nonfinite JSON number')
    return number


def _json(body):
    try:
        return json.loads(body, parse_float=_finite_float, parse_constant=_finite_float)
    except (ValueError, RecursionError):
        return None


def _header_int(headers, name):
    try:
        return max(0, int(headers[name]))
    except (KeyError, TypeError, ValueError):
        return None


def _retry_delay(headers, now):
    value = headers.get('Retry-After', '').strip()
    try:
        if value.isascii() and value.isdecimal():
            seconds = float(int(value))
        else:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                # The obsolete asctime HTTP-date format has an implicit UTC zone.
                date = date.replace(tzinfo=timezone.utc)
            seconds = date.timestamp() - now
    except (ValueError, OverflowError, OSError):
        seconds = 60
    return max(5, seconds)


def _standings(resource, field):
    rows = (resource.get(field) or {}).get('rows') or []
    if _log.isEnabledFor(logging.DEBUG):
        _log.debug('Lucky Stats %s row keys: %s', field, sorted({redact_tokens(name) for row in rows for name in row}))
    for row in rows:
        if picture := payloads.player_picture(row):
            row['profileImageUrl'] = picture
    return resource


class _NoRedirectSession(requests.Session):
    def get_redirect_target(self, response):
        # Requests otherwise drains the redirect body to prepare response.next
        # even with allow_redirects=False.
        return None


@contextmanager
def http_get(url, *, params, headers, timeout):
    with _NoRedirectSession() as session:
        with session.get(url, params=params, headers=headers, timeout=timeout,
                         stream=True, allow_redirects=False) as response:
            yield response.raw


def _request(key, path, params, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    headers = {'Authorization': f'Bearer {key}', 'Accept': 'application/json', 'Accept-Encoding': 'identity'}
    timeout = (min(4, remaining), min(5, remaining))
    with http_get(f'{API}/{path}', params=params, headers=headers, timeout=timeout) as response:
        if time.monotonic() >= deadline:
            raise TimeoutError
        status, headers = response.status, response.headers
        if status not in (200, 409):
            return status, headers, None
        if (_header_int(headers, 'Content-Length') or 0) > _RESPONSE_LIMIT:
            raise LuckyStatsError(502, _INVALID_DATA)
        if headers.get('Content-Encoding', 'identity').lower() != 'identity':
            raise LuckyStatsError(502, _INVALID_DATA)

        body = bytearray()
        read = getattr(response, 'read1', response.read)
        while True:
            chunk = read(min(65536, _RESPONSE_LIMIT - len(body) + 1), decode_content=False)
            if time.monotonic() >= deadline:
                raise TimeoutError
            if not chunk:
                return status, headers, _json(body)
            body.extend(chunk)
            if len(body) > _RESPONSE_LIMIT:
                raise LuckyStatsError(502, _INVALID_DATA)


class LuckyStatsClient:
    """Owned by the Tracker routes, which serialize calls and clear it on disconnect."""

    def __init__(self):
        self._cooldowns = {}
        self._pending = None
        self._deadline = None
        self.clear()

    @contextmanager
    def request_budget(self):
        self._deadline = time.monotonic() + _TIME_LIMIT
        try:
            yield
        finally:
            self._deadline = None

    def clear(self):
        self._key_digest = None
        self._cache = OrderedDict()
        self._windows = {}
        self._tier = None

    def use_key(self, key):
        now = time.monotonic()
        self._cooldowns = {digest: deadline for digest, deadline in self._cooldowns.items() if deadline > now}
        digest = sha256(key.encode()).digest()
        if self._key_digest != digest:
            self.clear()
            self._key_digest = digest

    def can_batch(self):
        return (self._tier or '').strip().lower() in PAID_TIERS

    def rate_limit(self):
        now = time.time()
        state = {name: window for name, window in self._windows.items() if window['resets_at'] > now}
        retry_after = max(0, math.ceil(self._cooldowns.get(self._key_digest, 0) - time.monotonic()))
        return {'tier': self._tier, 'can_batch': self.can_batch(), 'retry_after': retry_after, **state}

    def _read_rate_limit(self, headers, status, now):
        self._tier = headers.get('X-RateLimit-Tier', self._tier)
        for name, seconds in (('hour', 3600), ('day', 86400)):
            limit = _header_int(headers, f'X-RateLimit-Limit-{name}')
            remaining = _header_int(headers, f'X-RateLimit-Remaining-{name}')
            if limit and remaining is not None:
                self._windows[name] = {
                    'limit': limit, 'remaining': remaining, 'resets_at': (int(now) // seconds + 1) * seconds,
                }
        if status == 429:
            self._cooldowns[self._key_digest] = time.monotonic() + _retry_delay(headers, now)

    def _fetch(self, key, path, params):
        # Transport inactivity timeouts do not bound DNS or a slowly trickling
        # response. Release the route at the deadline and keep at most one wire
        # request outstanding if its underlying read has yet to unwind.
        if self._pending is not None and not self._pending.done():
            raise LuckyStatsError(502, _UNREACHABLE)
        now = time.monotonic()
        deadline = self._deadline if self._deadline is not None else now + _TIME_LIMIT
        if deadline <= now:
            raise LuckyStatsError(502, _UNREACHABLE)
        pending = self._pending = Future()

        def fetch():
            try:
                result = _request(key, path, params, deadline)
            except Exception as error:
                pending.set_exception(error)
            else:
                pending.set_result(result)

        Thread(target=fetch, name='LuckyStatsHTTP', daemon=True).start()
        try:
            return pending.result(timeout=max(0, deadline - time.monotonic()))
        except (HTTPError, OSError):
            raise LuckyStatsError(502, _UNREACHABLE) from None
        finally:
            if pending.done():
                self._pending = None

    def _remember(self, cache_key, expires, payload):
        self._cache[cache_key] = (expires, payload)
        self._cache.move_to_end(cache_key)
        if len(self._cache) > _CACHE_LIMIT:
            self._cache.popitem(last=False)

    def get(self, key, path, params, field, field_type, ttl=PLAYER_TTL, *, refresh=False, cache_missing=False):
        self.use_key(key)
        cache_key = (path, tuple(sorted(params.items())))
        now = time.time()
        cached = None if refresh else self._cache.get(cache_key)
        if cached and cached[0] > now:
            self._cache.move_to_end(cache_key)
            return cached[1]
        if self._cooldowns.get(self._key_digest, 0) > time.monotonic():
            raise LuckyStatsError(429)

        status, headers, payload = self._fetch(key, path, params)
        now = time.time()
        self._read_rate_limit(headers, status, now)
        if status == 404 and cache_missing:
            self._remember(cache_key, now + ttl, None)
            return None
        if status == 409:
            candidates = payload.get('allowed_sources') if isinstance(payload, dict) else None
            sources = EVENT_SOURCES if path.startswith('events/') else PLAYER_SOURCES
            if isinstance(candidates, list):
                sources = tuple(source for source in sources if source in candidates) or sources
            raise LuckyStatsError(409, sources=sources)
        if status != 200:
            raise LuckyStatsError(status if status in _ERRORS else 502)

        if path.endswith('/search'):
            if isinstance(payload, list):
                payload = {field: payload}
            elif isinstance(payload, dict) and field not in payload:
                payload = {field: payload.get('results')}
        if field is None:
            data = payload
        else:
            data = payload.get(field) if isinstance(payload, dict) else None
        if not isinstance(data, field_type):
            raise LuckyStatsError(502, _INVALID_DATA)

        expires = now + ttl
        self._remember(cache_key, expires, payload)
        if path in ('players/search', 'players/resolve', 'stream/players'):
            requested = params.get('ids') if path == 'players/resolve' and params.get('source') == 'luckystats' else None
            self._remember_player_pictures([data] if field == 'player' else data, now, expires,
                                           resolved=path == 'players/resolve', requested=requested)
        return payload

    def _remember_player_pictures(self, players, now, expires, *, resolved, requested):
        pictures = dict.fromkeys(requested.split(',')) if requested else {}
        for player in players:
            if isinstance(player, dict) and type(player.get('id')) in (str, int):
                pictures[str(player['id'])] = payloads.player_picture(player)
        for player_id, picture in pictures.items():
            picture_key = ('player-picture', player_id)
            cached = self._cache.get(picture_key)
            if picture or (resolved and (not cached or cached[0] <= now)):
                self._remember(picture_key, expires, picture)

    def search_players(self, key, tag, *, check=False):
        payload = self.get(key, 'players/search', {'q': tag, 'limit': 1 if check else 10},
                           'players', list, refresh=check)
        return payloads.normalize(payload['players'], [payloads.PLAYER])

    def player(self, key, player_id):
        data = self.get(key, 'players/resolve', {'id': player_id, 'source': 'luckystats'}, 'player', dict)
        return payloads.normalize(data['player'], payloads.PLAYER)

    def batch_players(self, key, ids, source):
        self.use_key(key)
        if not self.can_batch():
            raise LuckyStatsError(403, 'Batch player lookup requires Lucky Stats Premium or Power User.')
        data = self.get(key, 'players/resolve', {'ids': ','.join(ids), 'source': source, 'id_type': 'id'},
                        'players', list)
        return payloads.normalize(data['players'], [payloads.PLAYER])

    def player_pictures(self, key, ids):
        self.use_key(key)
        pictures, missing = {}, []
        now = time.time()
        for player_id in ids:
            cache_key = ('player-picture', player_id)
            cached = self._cache.get(cache_key)
            if cached and cached[0] > now:
                self._cache.move_to_end(cache_key)
                if cached[1]:
                    pictures[player_id] = cached[1]
            else:
                missing.append(player_id)
        if not missing or not self.can_batch():
            return pictures, []
        batch = missing[:PLAYER_BATCH_SIZE]
        try:
            players = self.batch_players(key, batch, 'luckystats')
        except LuckyStatsError:
            return pictures, []
        for player in players:
            player_id = str(player.get('id'))
            if player_id in batch and (picture := payloads.player_picture(player)):
                pictures[player_id] = picture
        return pictures, missing[PLAYER_BATCH_SIZE:]

    def matchup(self, key, own_id, other_id, include_online=False):
        params = {'ids': f'{own_id},{other_id}', 'source': 'luckystats'}
        if include_online:
            params['include_online'] = 'true'
        payload = self.get(key, 'stream/players', params, 'players', list)
        matchup = payload.get('matchup')
        if not isinstance(matchup, dict) or matchup.get('ok') is not True:
            matchup = None
        players = payloads.normalize(payload['players'], [payloads.PLAYER])
        return {'matchup': matchup, 'players': [player for player in players
                                                if str(player.get('id')) in (own_id, other_id)]}

    def search_regions(self, key, name):
        data = self.get(key, 'regions/search', {'q': name, 'limit': 10}, 'regions', list, REGION_TTL)
        return payloads.normalize(data['regions'], [payloads.REGION])

    def region(self, key, selector):
        data = self.get(key, 'regions/resolve', selector, 'region', dict, REGION_TTL, cache_missing=True)
        if data is None:
            raise LuckyStatsError(404)
        return _standings(payloads.normalize(data['region'], payloads.REGION), 'rankings')

    def search_events(self, key, name):
        data = self.get(key, 'events/search', {'q': name, 'limit': 10}, 'events', list, EVENT_TTL)
        return payloads.normalize(data['events'], [payloads.EVENT])

    def event(self, key, selector):
        data = self.get(key, 'events/resolve', {**selector, 'standings_limit': 32}, 'event', dict, EVENT_TTL)
        return _standings(payloads.normalize(data['event'], payloads.EVENT), 'standings')

    def contests(self, key, status):
        params = {'status': status} if status else {}
        data = self.get(key, 'fantasy/contests', params, 'contests', list, FANTASY_TTL)
        return payloads.normalize(data['contests'], [payloads.CONTEST])

    def contest(self, key, contest_id):
        params = {'id': contest_id} if contest_id else {}
        data = self.get(key, 'fantasy/contests/resolve', params, 'contest', dict, FANTASY_TTL)
        return {'contest': payloads.normalize(data['contest'], payloads.CONTEST),
                'myDraft': payloads.normalize(data.get('myDraft'), payloads.DRAFT)}

    def leaderboard(self, key, selector):
        data = self.get(key, 'fantasy/leaderboard', selector, None, dict, FANTASY_TTL)
        return payloads.normalize_leaderboard(data)
