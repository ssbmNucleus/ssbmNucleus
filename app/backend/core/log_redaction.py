"""
Log redaction for anything that leaves the machine.

Text logs get this pass before they go out (the user-facing logs zip, the
in-app bug report and Randall's "Report this chat" bundle): the OS username
in absolute paths, and anything token-shaped. Path *structure* survives so
logs stay debuggable. No Flask and no IO, except what a ``private_folders`` source reads.

Secrets in a URL's query string are blanked earlier, as every log line is
written (``SecretQueryFilter`` on app.py's handlers): the 0.9.0 smoke test
found the session token (``?_nucleus_token=``, which media URLs carry) in
every request line of mex_api_<date>.log.
"""
import logging
import re
from pathlib import Path

# Any Windows/mac/Linux home path — not just this machine's — gets its username
# component masked, so paths copied into logs from elsewhere are covered too.
# Backslash runs of any depth count as one separator: JSON-encoded paths carry
# \\, and JSON-in-JSON (electron stdout echoes of log lines) carries \\\\.
# Case-insensitive: Windows paths keep whatever case they were typed in
# (c:\users\...), and /HOME or /users are the same leak.
_PROFILE_PREFIX = r'(?:[A-Za-z]:[\\/]+Users[\\/]+|/home/|/Users/)'
_PATH_SEGMENT = r'[^\\/\r\n"\'<>|:*?]+'
_PROFILE_HOME = rf'{_PROFILE_PREFIX}{_PATH_SEGMENT}'
_HOME_DIR_RE = re.compile(rf'({_PROFILE_PREFIX}){_PATH_SEGMENT}', re.IGNORECASE)


def _literal_home(home=None):
    home = str(home if home is not None else Path.home())
    if len(home) <= 3:
        return ''
    # Match backslash runs in JSON escapes as well as plain and forward-slash paths.
    pattern = r'[\\/]+'.join(re.escape(part) for part in home.split('\\'))
    # A literal home inside a standard profile tree can be a prefix of another
    # person's username. Let the full profile matcher handle that ambiguous case.
    if _HOME_DIR_RE.match(home):
        return rf'{pattern}(?=[\\/]|[ \t]*(?:$|[\r\n"\'<>|]))'
    return rf'{pattern}(?=$|[\\/\s"\'<>|,;)\]}}])'


def redact_home_paths(text: str, home=None, *, own='~', other=None) -> str:
    """Mask home prefixes while preserving the path below them."""
    literal = _literal_home(home)
    if literal:
        text = re.sub(literal, lambda _: own, text, flags=re.IGNORECASE)
    return _HOME_DIR_RE.sub(lambda m: other if other is not None else m[1] + '<user>', text)


_GENERIC_ACCOUNT_NAMES = frozenset({
    'user', 'users', 'admin', 'administrator', 'owner', 'guest', 'default',
    'public', 'home', 'windows', 'pc', 'player', 'gamer', 'test',
})
# A query-string parameter whose name says it is a secret: the app's own
# _nucleus_token, and any name ending in token, key, secret, password, sig,
# signature, auth, jwt or credential(s) (access_token, api_key, apikey,
# X-Amz-Signature, ...), plus an OAuth code. Its value is blanked up to the
# next separator; the name stays, so the line still says what was sent.
_SECRET_QUERY_RE = re.compile(
    r'([?&;](?:[A-Za-z0-9_.\-]*(?:token|key|secret|password|passwd|sig|signature|auth|jwt|credential)s?|code)=)'
    r'[^&;\s"\'#<>]+', re.IGNORECASE)
LUCKY_STATS_KEY = re.compile(r'l7_[A-Za-z0-9._~+/-]{1,500}={0,2}')
# Request logs can contain the URL-encoded form of a key pasted into a search.
_LUCKY_STATS_RE = re.compile(r'(l7_)(?:[A-Za-z0-9._~+/-]|%[0-9a-fA-F]{2})+(?:=|%3[dD]){0,2}')
_TOKEN_RES = (
    _LUCKY_STATS_RE,
    re.compile(r'(token=)[^&\s"\']+', re.IGNORECASE),
    _SECRET_QUERY_RE,
    re.compile(r'(Bearer\s+)[A-Za-z0-9._+/=-]{8,}'),
    re.compile(r'((?:X-Nucleus-Portrait-(?:Token|Proof)|NUCLEUS_PORTRAIT_TOKEN)["\']?\s*[:=]\s*["\']?)'
               r'[^\s"\',;}\]]+', re.IGNORECASE),
    re.compile(r'("(?:access_token|refresh_token|device_token|token|api_key|apikey)"\s*:\s*")[^"]+',
               re.IGNORECASE),
    # Vault pairing tokens: the pair URL's #t= fragment (charset as the phone
    # parses it) and the bare nvt_ device-token shape wherever else it lands.
    re.compile(r'([#&]t=)[A-Za-z0-9_-]{16,}'),
    re.compile(r'(nvt_)[A-Za-z0-9_-]{16,}'),
    # Provider keys that can surface in text without a label: OpenRouter's
    # per-user keys (sk-or-v1-<64 hex>) and other sk- style API keys.
    re.compile(r'(sk-or-v\d+-)[A-Za-z0-9]{16,}'),
    re.compile(r'(sk-(?:ant-|proj-)?)[A-Za-z0-9_-]{20,}'),
    # Bare JWTs (Supabase/Patreon session tokens): keep the header, blank the rest.
    re.compile(r'(eyJ[A-Za-z0-9_-]{8,}\.)[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}'),
)


#: Functions that return folders whose location is private (play/shelf.py: the projects behind the
#: Unlocked games). redact_log_text writes PRIVATE_FOLDER in their place and keeps the path below them.
private_folders = []
PRIVATE_FOLDER = '<project folder>'


def _mask_private_folders(text):
    folders = {folder for source in private_folders for folder in source()}
    for folder in sorted(folders, key=len, reverse=True):     # one inside another goes first
        parts = re.split(r'[\\/]+', folder.rstrip('\\/'))
        if len(parts) > 1:      # never a whole drive
            # Tool output in the log is JSON, which may write any of these characters as \uXXXX.
            pattern = r'[\\/]+'.join(''.join(
                c if c.isascii() and c.isalnum() else rf'(?:{re.escape(c)}|\\+u{ord(c):04x})' for c in part) for part in parts)
            text = re.sub(rf'{pattern}(?=$|[\\/\s"\'<>|,;)\]}}])', lambda _: PRIVATE_FOLDER, text, flags=re.IGNORECASE)
    return text


def redact_log_values(value):
    """redact_log_text on every string of a JSON-shaped value."""
    if isinstance(value, str):
        return redact_log_text(value)
    if isinstance(value, list):
        return [redact_log_values(item) for item in value]
    if isinstance(value, dict):
        return {key: redact_log_values(item) for key, item in value.items()}
    return value


def redact_log_text(text: str) -> str:
    """Mask the OS username in absolute paths and blank token-shaped values.
    Path *structure* survives (`C:/Users/<user>/...`) so logs stay debuggable."""
    text = _mask_private_folders(text)
    home = Path.home()
    text = redact_home_paths(text, home)
    # The username also leaks outside home paths (pytest-of-<user>, tool temp
    # dirs, ...). Scrub standalone occurrences of the literal local username;
    # short names are skipped so a user called e.g. "log" can't mangle logs.
    # Generic account names ("user", "admin", ...) identify nobody and are
    # ordinary words: masking them everywhere rewrote chat roles and report
    # keys ("user" -> "<user>") and crashed a tester's chat report. Their home
    # paths are still masked above.
    username = home.name
    if len(username) >= 3 and username.lower() not in _GENERIC_ACCOUNT_NAMES:
        # Lookarounds instead of \b so `_` counts as a separator too
        # (tool temp dirs like torchinductor_<user> / hsperfdata_<user>).
        text = re.sub(rf'(?<![A-Za-z0-9]){re.escape(username)}(?![A-Za-z0-9])',
                      '<user>', text, flags=re.IGNORECASE)
    return redact_tokens(text)


def redact_tokens(text: str) -> str:
    """Blank log token patterns without changing names in user-authored text."""
    for pattern in _TOKEN_RES:
        text = pattern.sub(lambda m: m.group(1) + '***', text)
    return text


def redact_report_note(text: str) -> str:
    """Remove personal file paths and tokens while preserving names and codes written in the note."""
    prefix = '|'.join(filter(None, (_literal_home(), _PROFILE_HOME)))
    for quote in ('"', "'"):
        text = re.sub(rf'{quote}(?:{prefix})[^{quote}\r\n]*{quote}', '<file path>',
                      text, flags=re.IGNORECASE)
    # An extension can mark the end of a bare filename in prose. For a bare
    # folder with spaces, scrub through the next quote, punctuation or line end.
    directories = rf'(?:[\\/]+{_PATH_SEGMENT})*'
    filename = rf'{_PATH_SEGMENT}?\.[A-Za-z0-9_-]{{1,12}}(?=$|[\s,;)\]}}])'
    folder = r'[^\\/\r\n"\'<>|:*?,;)\]}]*[^\\/\s"\'<>|:*?,;)\]}]'
    path = rf'(?:{prefix})(?:{directories}[\\/]+(?:{filename}|{folder}))?[\\/]*'
    text = re.sub(path, '<file path>', text, flags=re.IGNORECASE)
    return redact_tokens(text)


def redact_query_secrets(text: str) -> str:
    """``text`` with the values of secret query-string parameters blanked
    (``?preview=1&_nucleus_token=***``); everything else as it was."""
    return _SECRET_QUERY_RE.sub(lambda m: m.group(1) + '***', text)


class SecretQueryFilter(logging.Filter):
    """A handler filter that blanks secrets in query strings and bare Lucky Stats keys in every record
    it writes (werkzeug's request lines among them). Installed on each of
    app.py's root handlers: a logger's own filters skip the records its
    children propagate."""

    def filter(self, record):
        try:
            message = record.getMessage()
        except Exception:       # a record that cannot be formatted is the handler's to report
            return True
        cleaned = redact_query_secrets(message)
        cleaned = _LUCKY_STATS_RE.sub(r'\1***', cleaned)
        if cleaned != message:
            record.msg, record.args = cleaned, None
        return True
