"""Normalize fields the Tracker renders from Lucky Stats responses."""

from urllib.parse import urljoin, urlsplit


_IMAGE_HOSTS = {'luckystats.gg', 'images.start.gg', 'd2lrv3m6ddtz3p.cloudfront.net'}


def player_picture(row):
    player = row.get('player')
    nested = player.get('profileImageUrl') if isinstance(player, dict) else None
    for url in (row.get('profileImageUrl'), row.get('avatarUrl'), row.get('imageUrl'), nested):
        if not isinstance(url, str) or not url.strip():
            continue
        try:
            parsed = urlsplit(urljoin('https://luckystats.gg/', url.strip()))
            if (parsed.scheme == 'https' and parsed.hostname in _IMAGE_HOSTS and parsed.port in (None, 443)
                    and parsed.username is None and parsed.password is None):
                return url.strip()
        except ValueError:
            continue
    return None


def _id(value):
    return type(value) in (str, int)


def _text_or_number(value):
    return type(value) in (str, int, float)


def normalize(value, rule):
    """Keep valid values and leave fields unused by Tracker as supplied."""
    if value is None:
        return None
    if isinstance(rule, dict):
        if not isinstance(value, dict):
            return None
        return {name: normalize(field, rule[name]) if name in rule else field for name, field in value.items()}
    if isinstance(rule, list):
        if not isinstance(value, list):
            return []
        return [clean for entry in value if (clean := normalize(entry, rule[0])) is not None]
    if isinstance(rule, type):
        return value if type(value) is rule else None
    return value if rule(value) else None


_SUMMARY = {'id': _id, 'name': str, 'url': str}
_REGION = {**_SUMMARY, 'slug': str, 'imageUrl': str, 'bannerUrl': str}
_SEASON = {'id': _id, 'name': str, 'hasPublishedPr': bool}
PLAYER_LABELS = {
    'playerClass': {'name': str, 'key': str, 'svgUrl': str, 'rank': int},
    'primaryRegion': str, 'regions': [{**_REGION, 'isPrimary': bool}],
}
_MAIN_CHARACTER = {'mainCharacter': str, 'mainCharacterColorIndex': int}
_PLAYER_ROW = {
    'playerId': _id, 'gamerTag': str, 'playerUrl': str, 'profileImageUrl': str,
    **PLAYER_LABELS, **_MAIN_CHARACTER,
}
PLAYER = {
    **_SUMMARY, **PLAYER_LABELS, **_MAIN_CHARACTER, 'gamerTag': str, 'aliases': [str], 'bio': str, 'profileImageUrl': str,
    'country': str, 'secondaryCharacter': str, 'eloTierName': str, 'eloTitle': str,
    'characterRatings': [{'characterId': _id, 'character': str}],
    'advancedStats': {}, 'luckyRank': {}, 'socials': {},
    'externalIds': {name: _id for name in ('startggUserId', 'startggPlayerId', 'parryggUserId')},
}
REGION = {
    **_REGION, 'seasons': [_SEASON],
    'rankings': {'season': _SEASON, 'source': str, 'total': int, 'rows': [_PLAYER_ROW]},
}
_STARTGG_EVENT = {'startggEventId': _id, 'startggEventSlug': str}
_EVENT = {
    **_SUMMARY, **_STARTGG_EVENT, 'externalIds': _STARTGG_EVENT,
    'bracketName': str, 'eventName': str, 'slug': str,
}
EVENT = {
    **_EVENT, 'tournamentName': str, 'startAt': _text_or_number, 'isOnline': bool,
    'tournament': {'name': str, 'slug': str, 'source': str, 'startAt': _text_or_number, 'endAt': _text_or_number,
                   'timezone': str, 'city': str, 'state': str, 'country': str},
    'standings': {'total': int, 'rows': [{**_PLAYER_ROW, 'entrantName': str}]}, 'otherEvents': [_EVENT],
}
CONTEST = {
    **_SUMMARY, 'status': str, 'locksAt': _text_or_number, 'championId': _id,
    'pool': [{'id': _id, 'gamerTag': str, **PLAYER_LABELS}],
}
DRAFT = {'teamName': str, 'winnerId': _id, 'playerIds': [_id], 'globalOptIn': bool}
_STANDING = {
    'id': _id, 'userId': _id, 'teamName': str, 'displayName': str, 'username': str, 'name': str,
    'user': {'displayName': str, 'username': str},
}


def _standings(value):
    if isinstance(value, dict):
        return normalize(value, {'rows': [_STANDING], 'entries': [_STANDING]})
    return normalize(value, [_STANDING])


def normalize_leaderboard(data):
    return {name: _standings(value) if name in (
        'standings', 'leagueStandings', 'globalStandings', 'rows', 'leaderboard', 'eventStandings',
    ) and value is not None else value for name, value in data.items()}
