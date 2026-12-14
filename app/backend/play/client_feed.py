"""
The Nucleus game client's release feed: where Play learns which client to install, and every
check a download passes before anything in it runs.

The feed is one signed JSON file, ``CLIENT_FEED_URL``. It is signed exactly as the app's own
update feed is (electron/updates/updater.js, tools/build/release_to_r2.py): Ed25519 with the
app's update key over the canonical JSON of the feed without its ``signature`` (keys sorted,
no spaces, UTF-8), and the signature is ``{"algorithm": "ed25519", "value": <base64>}``. The
Ed25519 public keys are bundled from the same files as the desktop updater.

The feed (format 1; docs/dev/PLAY_CLIENT_FEED.md has it in prose)::

    {
      "schema": "nucleus-client-feed",
      "format": 1,
      "version": "0.1.0",                   the client's own version (melee_source.exe --print-info)
      "minAppVersion": "0.10.0",             the oldest SSBM Nucleus that may install it
      "commit": "81447d35...",              optional: the client's git commit, shown only
      "notes": "...",                       optional, shown only
      "pub_date": "2026-11-25T08:00:00Z",   optional, shown only
      "platforms": {
        "windows-x86_64": {
          "url": "https://releases.ssbmnucleus.net/client/windows/<name>.zip",
          "size": 123456789,                the ZIP's exact length
          "sha256": "<64 hex>",              the ZIP's SHA-256
          "manifest": {                     the packager's sidecar (<name>.manifest.json)
            "url": "https://releases.ssbmnucleus.net/client/windows/<name>.manifest.json",
            "size": 45678,
            "sha256": "<64 hex>"
          }
        }
      },
      "signature": {"algorithm": "ed25519", "value": "<base64 of 64 bytes>"}
    }

The sidecar is what the client's windows-build/client_release.py writes beside the ZIP: format 1,
kind ``nucleus-client`` (nothing else, the older ``melee-unlocked-source-port-client`` included),
``name`` ``NucleusClient-<version>-win64``, the version, commit and build facts (its ``print_info``
is the packaged program's own --print-info answer), every file's path, size and SHA-256, and
``zip``: the ZIP's own name (``<name>.zip``), size and SHA-256. The feed pins it by length and
hash, so the per-file list is as trusted as the feed. The ZIP holds exactly one folder, ``<name>/``,
with every listed file and ``<name>/release-manifest.json`` (the sidecar without ``zip``).

Linux has a feed of its own beside it, ``https://releases.ssbmnucleus.net/client/linux/latest.json``,
in the same format with the one platform key ``linux-x86_64``. Its package is a ZIP with a sidecar,
``NucleusClient-<version>-linux-x86_64``;
the sidecar says ``"platform": "linux-x86_64"`` and marks the programs ``"executable": true``, and those
files (which must start as an ELF program or a ``#!`` script) are the only ones installed with the
executable bit. macOS uses ``client/mac/latest.json``, ``mac-arm64`` and a ZIP with a ``Nucleus.app``
bundle. Its marked programs must have an arm64 Mach-O header. Neither uses the ZIP's mode bits.

Trust: every URL is HTTPS on releases.ssbmnucleus.net under the platform's own folder
(/client/windows/, /client/linux/ or /client/mac/), redirects included. A development backend can be pointed at a local stand-in with
``NUCLEUS_CLIENT_FEED_URL=http://127.0.0.1:<port>/...``, and only then does it take
``NUCLEUS_CLIENT_FEED_PUBLIC_KEY`` (a PEM file) as the key, and only URLs on that same
address and port (``source``). A packaged build reads neither variable.
"""

import base64
import hashlib
import json
import logging
import os
import queue
import re
import select
import socket
import struct
import sys
import threading
import time
import unicodedata
import zipfile
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import urljoin, urlsplit

from play import ed25519, platforms

logger = logging.getLogger(__name__)

#: The one place the Windows client feed lives (production). These four are the Windows platform's
#: values (platforms.WINDOWS, which a test keeps equal); the Linux ones are platforms.LINUX's.
CLIENT_FEED_URL = 'https://releases.ssbmnucleus.net/client/windows/latest.json'
RELEASES_HOST = 'releases.ssbmnucleus.net'
CLIENT_PATH_PREFIX = '/client/windows/'
PLATFORM_KEY = 'windows-x86_64'

FEED_SCHEMA = 'nucleus-client-feed'
FEED_FORMAT = 1
MANIFEST_FORMAT = 1
MANIFEST_KIND = 'nucleus-client'
#: The Windows packager's folder name, also the stem of the ZIP and its sidecar (client_release.py NAME).
PACKAGE_NAME = 'NucleusClient-{version}-win64'
#: What an installed file gets where file modes exist: a program the sidecar marks, and everything else.
MODE_PROGRAM, MODE_FILE = 0o755, 0o644
#: How a marked Linux file must begin: an ELF program or library, or a script.
PROGRAM_STARTS = (b'\x7fELF', b'#!')
MACHO_64, CPU_ARM64 = 0xFEEDFACF, 0x0100000C
MACHO_HEADER_SIZE = 32
MH_EXECUTE, MH_DYLIB, MH_BUNDLE = 2, 6, 8
FAT_ARCH_FORMATS = {
    b'\xca\xfe\xba\xbe': '>5I',
    b'\xbe\xba\xfe\xca': '<5I',
    b'\xca\xfe\xba\xbf': '>IIQQII',
    b'\xbf\xba\xfe\xca': '<IIQQII',
}
INNER_MANIFEST = 'release-manifest.json'

#: Development only (never read by a frozen build): a local stand-in feed and its throwaway key.
TEST_FEED_ENV = 'NUCLEUS_CLIENT_FEED_URL'
TEST_KEY_ENV = 'NUCLEUS_CLIENT_FEED_PUBLIC_KEY'
LOOPBACK = '127.0.0.1'

MAX_FEED_BYTES = 1024 * 1024
MAX_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_ZIP_BYTES = 4 * 1024 * 1024 * 1024
MAX_FILES = 50_000
MAX_TOTAL_BYTES = 8 * 1024 * 1024 * 1024
MAX_PATH_CHARS = 200
MAX_NOTES = 20_000

_VERSION = re.compile(r'(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})')
_SHA256 = re.compile(r'[0-9a-f]{64}')
_COMMIT = re.compile(r'[0-9a-f]{7,64}')
_BASE64 = re.compile(r'[A-Za-z0-9+/]+={0,2}')
_RESERVED = re.compile(r'(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$)(\..*)?', re.IGNORECASE)
_BAD_CHARS = set('<>:"|?*\\') | {chr(c) for c in range(32)} | {'\x7f'}


class FeedError(Exception):
    """Why a feed, a manifest or a download cannot be used, in plain words."""


# --------------------------------------------------------------------------- versions

def parse_version(text):
    """(major, minor, patch) of a plain X.Y.Z version, or None."""
    if not isinstance(text, str):
        return None
    match = _VERSION.fullmatch(text)
    return tuple(int(part) for part in match.groups()) if match else None


def app_version_tuple(text):
    """(major, minor, patch) of an app version, prerelease tag ignored ('0.9.2-play-preview.1'), or None."""
    if not isinstance(text, str):
        return None
    match = _VERSION.match(text.strip())
    return tuple(int(part) for part in match.groups()) if match else None


# --------------------------------------------------------------------------- where, and whose key

@dataclass(frozen=True)
class Source:
    """Where the feed is read and the public keys trusted for its signature."""
    feed_url: str
    public_keys: tuple[bytes, ...]
    scheme: str
    host: str
    port: int
    path_prefix: str
    test: bool = False
    platform: platforms.ClientPlatform = platforms.WINDOWS    # whose client this feed must offer


def _trusted_public_keys() -> tuple[bytes, ...]:
    root = Path(sys._MEIPASS) if _frozen() else Path(__file__).resolve().parents[2]
    directory = root / 'electron' / 'updates'
    try:
        primary_pem = (directory / 'update-public-key.pem').read_text(encoding='ascii')
        next_pem = None
        try:
            next_pem = (directory / 'update-public-key-next.pem').read_text(encoding='ascii')
        except FileNotFoundError:
            pass
        pems = (primary_pem,) if next_pem is None else (primary_pem, next_pem)
        return tuple(ed25519.public_key_from_pem(pem) for pem in pems)
    except (OSError, ValueError) as error:
        raise FeedError('Nucleus could not read its bundled update verification keys.') from error


def production_source(platform=None) -> Source:
    """The real feed of `platform` (default: this computer's, play/platforms.py)."""
    platform = platform or platforms.host()
    return Source(platform.feed_url, _trusted_public_keys(),
                  'https', RELEASES_HOST, 443, platform.path_prefix, False, platform)


def _frozen() -> bool:
    return bool(getattr(sys, 'frozen', False))


def source(env=None, platform=None) -> Source:
    """The production feed of `platform` (default: this computer's), unless this is a development backend whose TEST_FEED_ENV names a feed on
    127.0.0.1 and whose TEST_KEY_ENV names a readable Ed25519 key: then that stand-in and its key, and
    nothing else. A frozen (packaged) backend never reads either variable."""
    def real():
        # No argument when none was given: production_source() then answers for this computer itself.
        return production_source() if given is None else production_source(given)
    given, platform = platform, platform or platforms.host()
    if _frozen():
        return real()
    env = os.environ if env is None else env
    url = (env.get(TEST_FEED_ENV) or '').strip()
    key_path = (env.get(TEST_KEY_ENV) or '').strip()
    if not url and not key_path:
        return real()
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        parts, port = None, None
    if (parts is None or parts.scheme != 'http' or parts.hostname != LOOPBACK or not port
            or parts.username or parts.password or parts.fragment):
        logger.warning('Play: %s is not a feed on http://%s:<port>; the real client feed is used', TEST_FEED_ENV,
                       LOOPBACK)
        return real()
    try:
        key = ed25519.public_key_from_pem(Path(key_path).read_text(encoding='ascii'))
    except (OSError, ValueError, UnicodeDecodeError):
        logger.warning('Play: %s is not a readable Ed25519 public key; the real client feed is used', TEST_KEY_ENV)
        return real()
    if url not in _warned:
        _warned.add(url)
        logger.warning('Play: the client feed is the local stand-in %s, signed with a test key', url)
    return Source(url, (key,), 'http', LOOPBACK, port, '/', True, platform)


_warned = set()


def checked_url(url, src: Source, *, suffix=None) -> str:
    """`url` when it is on the trusted origin of `src` (HTTPS on releases.ssbmnucleus.net under the
    platform's own folder or the stand-in's own address and port),
    else FeedError."""
    if not isinstance(url, str) or not url or len(url) > 2048:
        raise FeedError('The client feed names a download address Nucleus does not trust.')
    try:
        parts = urlsplit(url)
        port = parts.port or (443 if parts.scheme == 'https' else 80 if parts.scheme == 'http' else None)
    except ValueError:
        raise FeedError('The client feed names a download address Nucleus does not trust.')
    path = parts.path
    trusted = (parts.scheme == src.scheme and (parts.hostname or '').lower() == src.host and port == src.port
               and not parts.username and not parts.password and not parts.fragment
               and path.startswith(src.path_prefix) and '\\' not in path and '%' not in path
               and '..' not in path.split('/'))
    if not trusted:
        raise FeedError('The client feed names a download address Nucleus does not trust.')
    if suffix and not path.lower().endswith(suffix):
        raise FeedError('The client feed names a download of the wrong kind.')
    return url


# --------------------------------------------------------------------------- the signed form

def canonical_bytes(value) -> bytes:
    """The bytes the signature covers: tools/build/release_to_r2.py canonical_manifest_bytes."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def _no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f'duplicate key {key!r}')
        out[key] = value
    return out


def _no_float(text):
    raise ValueError(f'number {text!r} is not a whole number')


def strict_json(data: bytes, *, floats=False):
    """JSON as the signer wrote it: UTF-8, no duplicate keys, no NaN or Infinity, and whole numbers only
    unless `floats` (the sidecar: pinned by the signed feed, and its print_info is whatever the packaged
    program answered, so a fractional number there must not refuse the release)."""
    try:
        return json.loads(data.decode('utf-8'), object_pairs_hook=_no_duplicates,
                          parse_float=None if floats else _no_float, parse_constant=_no_float)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise FeedError('The client feed is not valid JSON.')


def verify_signed(raw, public_keys: tuple[bytes, ...]) -> dict:
    """The feed without its signature, after verification with a trusted public key."""
    if not isinstance(raw, dict):
        raise FeedError('The client feed is not a feed.')
    signature = raw.get('signature')
    if (not isinstance(signature, dict) or signature.get('algorithm') != 'ed25519'
            or not isinstance(signature.get('value'), str) or not _BASE64.fullmatch(signature['value'])):
        raise FeedError('The client feed is not signed.')
    try:
        value = base64.b64decode(signature['value'], validate=True)
    except ValueError:
        raise FeedError('The client feed is not signed.')
    unsigned = {key: item for key, item in raw.items() if key != 'signature'}
    message = canonical_bytes(unsigned)
    if len(value) != ed25519.SIGNATURE_BYTES or not any(
            ed25519.verify(key, message, value) for key in public_keys):
        raise FeedError('The client feed is not signed by Nucleus. Nothing was downloaded.')
    return unsigned


# --------------------------------------------------------------------------- the feed

@dataclass(frozen=True)
class Offer:
    version: str
    min_app_version: str
    url: str
    size: int
    sha256: str
    manifest_url: str
    manifest_size: int
    manifest_sha256: str
    commit: str = None
    notes: str = ''
    pub_date: str = None
    platform: platforms.ClientPlatform = platforms.WINDOWS
    min_glibc: tuple | None = None

    def public(self, app_version=None) -> dict:
        """What the Play page is told about it."""
        have = app_version_tuple(app_version)
        need = parse_version(self.min_app_version)
        return {'version': self.version, 'size': self.size, 'notes': self.notes, 'pubDate': self.pub_date,
                'minAppVersion': self.min_app_version,
                'appTooOld': bool(have and need and have < need)}


def _size(value, limit):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= limit else None


def parse_feed(unsigned: dict, src: Source) -> Offer:
    """The offer in a feed whose signature verify_signed checked. FeedError for anything off-schema."""
    def bad(why):
        return FeedError(f'The client feed cannot be used: {why}.')
    if unsigned.get('schema') != FEED_SCHEMA or unsigned.get('format') != FEED_FORMAT:
        raise bad('it is not a format 1 Nucleus Unlocked feed')
    version = unsigned.get('version')
    if parse_version(version) is None:
        raise bad('its version is not X.Y.Z')
    min_app = unsigned.get('minAppVersion')
    if parse_version(min_app) is None:
        raise bad('its minimum app version is not X.Y.Z')
    wanted = src.platform
    platform = (unsigned.get('platforms') or {}).get(wanted.key) if isinstance(unsigned.get('platforms'), dict) \
        else None
    if not isinstance(platform, dict):
        raise bad(f'it has no {wanted.label} client')
    size = _size(platform.get('size'), MAX_ZIP_BYTES)
    sha = platform.get('sha256')
    manifest = platform.get('manifest')
    if size is None or not isinstance(sha, str) or not _SHA256.fullmatch(sha):
        raise bad('the download has no size or SHA-256')
    if not isinstance(manifest, dict):
        raise bad('it does not name the file list')
    manifest_size = _size(manifest.get('size'), MAX_MANIFEST_BYTES)
    manifest_sha = manifest.get('sha256')
    if manifest_size is None or not isinstance(manifest_sha, str) or not _SHA256.fullmatch(manifest_sha):
        raise bad('the file list has no size or SHA-256')
    url = checked_url(platform.get('url'), src, suffix='.zip')
    manifest_url = checked_url(manifest.get('url'), src, suffix='.json')
    commit = unsigned.get('commit')
    notes = unsigned.get('notes')
    pub_date = unsigned.get('pub_date')
    min_glibc = None
    if wanted == platforms.LINUX and 'minGlibc' in platform:
        min_glibc = platforms.glibc_version(platform['minGlibc'])
        if min_glibc is None:
            raise bad('its minimum glibc version is not major.minor')
    return Offer(version=version, min_app_version=min_app, url=url, size=size, sha256=sha,
                 manifest_url=manifest_url, manifest_size=manifest_size, manifest_sha256=manifest_sha,
                 commit=commit if isinstance(commit, str) and _COMMIT.fullmatch(commit) else None,
                 notes=notes[:MAX_NOTES] if isinstance(notes, str) else '',
                 pub_date=pub_date[:64] if isinstance(pub_date, str) else None, platform=wanted, min_glibc=min_glibc)


def read_feed(data: bytes, src: Source) -> Offer:
    """The offer in the feed bytes `data`: parsed strictly, signature checked, schema checked."""
    if len(data) > MAX_FEED_BYTES:
        raise FeedError('The client feed is too large.')
    return parse_feed(verify_signed(strict_json(data), src.public_keys), src)


# --------------------------------------------------------------------------- the file list

def safe_member_path(path) -> bool:
    """A path a client file may have: relative, forward slashes, every part a plain Windows file name
    (no '.', '..', drive, device name, trailing dot or space, or character Windows refuses)."""
    if not isinstance(path, str) or not path or len(path) > MAX_PATH_CHARS or path != path.strip():
        return False
    if unicodedata.normalize('NFC', path) != path or any(ch in _BAD_CHARS for ch in path):
        return False
    pure = PurePosixPath(path)
    if pure.is_absolute() or path.startswith('/') or path.endswith('/') or '//' in path:
        return False
    for part in path.split('/'):
        if part in ('', '.', '..') or part.endswith(('.', ' ')) or _RESERVED.fullmatch(part):
            return False
    return True


def _basename(url) -> str:
    return urlsplit(url).path.rsplit('/', 1)[-1]


@dataclass(frozen=True)
class FileList:
    name: str                 # the ZIP's top folder
    version: str
    files: dict               # path -> (size, sha256)
    total: int
    commit: str = None
    inner: dict = None        # the sidecar without 'zip': what release-manifest.json in the ZIP must say
    executables: frozenset = frozenset()    # the paths installed with the executable bit (POSIX platforms)
    platform: platforms.ClientPlatform = platforms.WINDOWS
    min_glibc: tuple | None = None

    def folded(self):
        return {path.casefold() for path in self.files}


def read_manifest(data: bytes, offer: Offer) -> FileList:
    """The sidecar's file list, once its bytes are the ones the feed pinned (size and SHA-256 checked by the
    caller) and it describes the offer's version and ZIP. FeedError otherwise."""
    def bad(why):
        return FeedError(f"The client's file list cannot be used: {why}.")
    try:
        raw = strict_json(data, floats=True)
    except FeedError:
        raise bad('it is not valid JSON')
    if not isinstance(raw, dict) or raw.get('format') != MANIFEST_FORMAT or raw.get('kind') != MANIFEST_KIND:
        raise bad(f'it is not a format {MANIFEST_FORMAT} {MANIFEST_KIND} manifest')
    if raw.get('version') != offer.version:
        raise bad(f"it is for version {raw.get('version')!r}, the feed offers {offer.version}")
    platform = offer.platform
    min_glibc = None
    if platform == platforms.LINUX and 'min_glibc' in raw:
        min_glibc = platforms.glibc_version(raw['min_glibc'])
        if min_glibc is None:
            raise bad('its minimum glibc version is not major.minor')
    said = raw.get('platform')
    if said != platform.key and (platform.sidecar_names_platform or said is not None):
        raise bad(f'it is for {str(said)[:40]!r}, not for {platform.key}')
    name = platform.package_name(offer.version)
    if raw.get('name') != name:
        raise bad(f'it names its folder {str(raw.get("name"))[:80]!r}, not {name!r}')
    zip_facts = raw.get('zip')
    if (not isinstance(zip_facts, dict) or zip_facts.get('name') != f'{name}.zip'
            or zip_facts.get('size') != offer.size or zip_facts.get('sha256') != offer.sha256):
        raise bad('it describes a different download')
    if (_basename(offer.url) != f'{name}.zip' or _basename(offer.manifest_url) != f'{name}.manifest.json'):
        raise bad(f'the feed does not name the files {name}.zip and {name}.manifest.json')
    entries = raw.get('files')
    if not isinstance(entries, list) or not entries or len(entries) > MAX_FILES:
        raise bad('it lists no files')
    files, folded, total, executables = {}, set(), 0, set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise bad('a file entry is not one')
        path, size, sha = entry.get('path'), entry.get('size'), entry.get('sha256')
        if not safe_member_path(path) or path == INNER_MANIFEST:
            raise bad(f'it lists a file path Nucleus refuses ({str(path)[:80]!r})')
        if path.casefold() in folded:
            raise bad(f'it lists {path!r} twice')
        if not isinstance(size, int) or isinstance(size, bool) or size < 0 or size > MAX_ZIP_BYTES * 2:
            raise bad(f'{path!r} has no size')
        if not isinstance(sha, str) or not _SHA256.fullmatch(sha):
            raise bad(f'{path!r} has no SHA-256')
        if platform.posix:
            marked = entry.get('executable', False)
            if not isinstance(marked, bool):
                raise bad(f'{path!r} does not say plainly whether it is a program')
            if marked:
                executables.add(path)
        files[path] = (size, sha)
        folded.add(path.casefold())
        total += size
    if total > MAX_TOTAL_BYTES:
        raise bad('the client is larger than Nucleus installs')
    for required in platform.required_files:
        if required not in files:
            raise bad(f'it has no {required}')
    for required in platform.required_executables:
        if required not in executables:
            raise bad(f'it does not mark {required} as a program')
    inner = {key: value for key, value in raw.items() if key != 'zip'}
    commit = raw.get('git_commit')
    return FileList(name=name, version=raw['version'], files=files, total=total, inner=inner,
                    commit=commit if isinstance(commit, str) and _COMMIT.fullmatch(commit) else None,
                    executables=frozenset(executables), platform=platform, min_glibc=min_glibc)


def check_bytes(data: bytes, size: int, sha256: str, what: str):
    if len(data) != size:
        raise FeedError(f'The {what} is not the size the client feed names. Nothing was installed.')
    if hashlib.sha256(data).hexdigest() != sha256:
        raise FeedError(f'The {what} is not the one the client feed names (its SHA-256 differs). '
                        'Nothing was installed.')


# --------------------------------------------------------------------------- unpacking

_CHUNK = 1024 * 1024


def _inside(folder: Path, target: Path) -> bool:
    base = os.path.normcase(os.path.realpath(folder))
    path = os.path.normcase(os.path.realpath(target))
    return os.path.commonpath([base, path]) == base and path != base


def default_set_mode(platform):
    """How an installed file's mode is set: os.chmod for a POSIX platform's client on a POSIX computer,
    None (file modes are left alone) everywhere else."""
    return os.chmod if platform.posix and os.name == 'posix' else None


def ensure_install_directory(path: Path):
    """Create or tighten an install directory before placing any verified files in it."""
    if path.is_symlink():
        raise FeedError(f'The client install folder {path.name!r} is a link.')
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == 'posix':
        path.chmod(0o700)


def _arm64_mach_o(path, size, *, host):
    """Accept a native loadable image or a universal file containing one."""
    allowed_types = (MH_EXECUTE,) if host else (MH_EXECUTE, MH_DYLIB, MH_BUNDLE)

    def valid_slice(header):
        if len(header) < MACHO_HEADER_SIZE:
            return False
        magic, cpu, _, kind = struct.unpack_from('<4I', header)
        return magic == MACHO_64 and cpu == CPU_ARM64 and kind in allowed_types

    with path.open('rb') as program:
        header = program.read(MACHO_HEADER_SIZE)
        if valid_slice(header):
            return True
        fmt = FAT_ARCH_FORMATS.get(header[:4])
        if fmt is None or len(header) < 8:
            return False
        arch_count, = struct.unpack_from(fmt[0] + 'I', header, 4)
        arch_size = struct.calcsize(fmt)
        table_end = 8 + arch_count * arch_size
        if table_end > size:
            return False
        for index in range(arch_count):
            program.seek(8 + index * arch_size)
            cpu, _, start, length, *_ = struct.unpack(fmt, program.read(arch_size))
            if cpu == CPU_ARM64 and table_end <= start and MACHO_HEADER_SIZE <= length <= size - start:
                program.seek(start)
                if valid_slice(program.read(MACHO_HEADER_SIZE)):
                    return True
        return False


_DEFAULT = object()


def extract(zip_path: Path, dest: Path, files: FileList, *, should_stop=lambda: False, progress=None,
            set_mode=_DEFAULT):
    """Unpack the downloaded client into the empty folder `dest`, checking as it goes.

    Every entry must sit in the one folder the file list names, have a path ``safe_member_path``
    allows, be a plain file (not a link, not encrypted) and be listed with exactly its size; it is
    written by streaming, never more bytes than listed, and its SHA-256 is compared as it is written.
    release-manifest.json must be there and say what the sidecar says. A file the list does not name,
    one named twice, or one the list names that the ZIP lacks fails the whole unpack (FeedError). `should_stop`
    is asked between chunks (a Cancel); `progress(done_bytes, total_bytes)` is told as it goes.

    File modes on Linux and macOS come from the sidecar. A file it marks ``"executable": true``
    must begin with a program header for that platform and is given MODE_PROGRAM; every
    other file gets MODE_FILE, through `set_mode(path, mode)` (default_set_mode; tests hand one in)."""
    if set_mode is _DEFAULT:
        set_mode = default_set_mode(files.platform)
    dest = Path(dest)
    ensure_install_directory(dest)
    if any(dest.iterdir()):
        raise FeedError('The folder Nucleus unpacks into is not empty.')
    prefix = files.name + '/'
    seen, written = set(), 0
    directories = {dest}
    try:
        archive = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile):
        raise FeedError('The download is not a ZIP file. Nothing was installed.')
    with archive:
        infos = archive.infolist()
        if len(infos) > 2 * len(files.files) + 1000:
            raise FeedError('The download holds far more entries than the client has. Nothing was installed.')
        for info in infos:
            if should_stop():
                return None
            name = info.filename
            if info.flag_bits & 0x1:
                raise FeedError('The download holds an encrypted file. Nothing was installed.')
            mode = (info.external_attr >> 16) & 0o170000
            if mode not in (0, 0o100000, 0o040000):
                raise FeedError(f'The download holds a link or special file ({name[:80]!r}). Nothing was installed.')
            if name == prefix:
                continue
            if not name.startswith(prefix):
                raise FeedError(f'The download holds {name[:80]!r} outside its folder. Nothing was installed.')
            rel = name[len(prefix):]
            if info.is_dir():
                folder = rel.rstrip('/')
                if not safe_member_path(folder):
                    raise FeedError(f'The download holds a folder path Nucleus refuses ({name[:80]!r}). '
                                    'Nothing was installed.')
                continue
            if not safe_member_path(rel):
                raise FeedError(f'The download holds a file path Nucleus refuses ({name[:80]!r}). '
                                'Nothing was installed.')
            key = rel.casefold()
            if key in seen:
                raise FeedError(f'The download holds {rel!r} twice. Nothing was installed.')
            seen.add(key)
            if rel == INNER_MANIFEST:
                if info.file_size > MAX_MANIFEST_BYTES:
                    raise FeedError('The release manifest inside the download is too large. Nothing was installed.')
                with archive.open(info) as stream:
                    inner = stream.read(MAX_MANIFEST_BYTES + 1)
                try:
                    said = strict_json(inner, floats=True)
                except FeedError:
                    raise FeedError('The release manifest inside the download is not valid. Nothing was installed.')
                if said != files.inner:
                    raise FeedError('The release manifest inside the download differs from the file list. '
                                    'Nothing was installed.')
                target = dest / rel
                with open(target, 'xb') as out:
                    out.write(inner)
                if set_mode is not None:
                    set_mode(target, MODE_FILE)
                continue
            expected = files.files.get(rel)
            if expected is None:
                raise FeedError(f'The download holds {rel!r}, which its file list does not name. '
                                'Nothing was installed.')
            size, sha = expected
            if info.file_size != size:
                raise FeedError(f'{rel!r} in the download is not the size its file list names. Nothing was installed.')
            target = dest / rel
            if not _inside(dest, target.parent / '_') or not _inside(dest, target):
                raise FeedError(f'{rel!r} would be written outside the client folder. Nothing was installed.')
            new_directories = []
            folder = target.parent
            while folder not in directories:
                new_directories.append(folder)
                folder = folder.parent
            for folder in reversed(new_directories):
                ensure_install_directory(folder)
                directories.add(folder)
            program = rel in files.executables
            digest, count = hashlib.sha256(), 0
            with archive.open(info) as stream, open(target, 'xb') as out:
                while True:
                    if should_stop():
                        return None
                    chunk = stream.read(_CHUNK)
                    if not chunk:
                        break
                    if program and count == 0 and files.platform != platforms.MAC and not chunk.startswith(PROGRAM_STARTS):
                        raise FeedError(f'{rel!r} in the download is marked as a program but is not one. '
                                        'Nothing was installed.')
                    count += len(chunk)
                    if count > size:
                        raise FeedError(f'{rel!r} in the download is larger than its file list says. '
                                        'Nothing was installed.')
                    digest.update(chunk)
                    out.write(chunk)
                    written += len(chunk)
                    if progress:
                        progress(written, files.total)
            if count != size or digest.hexdigest() != sha:
                raise FeedError(f'{rel!r} in the download is not the file its file list names. Nothing was installed.')
            if program and count == 0:
                raise FeedError(f'{rel!r} in the download is marked as a program but is empty. '
                                'Nothing was installed.')
            if set_mode is not None:
                set_mode(target, MODE_PROGRAM if program else MODE_FILE)
            if program and files.platform == platforms.MAC and not _arm64_mach_o(
                    target, size, host=rel == files.platform.source_exe):
                raise FeedError(f'{rel!r} in the download is marked as a program but is not one. '
                                'Expected an arm64 Mach-O image. Nothing was installed.')
    if INNER_MANIFEST.casefold() not in seen:
        raise FeedError(f'The download has no {INNER_MANIFEST} in its folder. Nothing was installed.')
    missing = sorted(path for path in files.files if path.casefold() not in seen)
    if missing:
        raise FeedError(f'The download lacks {len(missing)} file(s) its file list names, such as {missing[0]!r}. '
                        'Nothing was installed.')
    if files.platform == platforms.MAC:
        sys_dir = dest / files.platform.resources / 'Sys'
        if not sys_dir.is_dir():
            raise FeedError(f'The Mac bundle has no {sys_dir.relative_to(dest).as_posix()}/. Nothing was installed.')
    return written


# --------------------------------------------------------------------------- the network

_STOP_POLL = 0.25          # seconds between looks at a Cancel while waiting for the server
_AHEAD = 8                 # chunks the reader may hold before the writer takes them
_END = object()
_HEADERS = object()
TIMEOUT_MESSAGE = 'The download server took too long to respond. Try again.'


class _ConnectionLimit:
    """Own the deadline and a handle that can wake a blocked HTTP or TLS read on either OS."""

    def __init__(self, deadline):
        self.deadline = deadline
        self.stopped = threading.Event()
        self.lock = threading.Lock()
        self.socket = None

    def check(self):
        left = self.deadline - time.monotonic()
        if left <= 0 or self.stopped.is_set():
            raise TimeoutError(TIMEOUT_MESSAGE)
        return left

    def connect(self, connection):
        from urllib3.util.connection import allowed_gai_family

        host, port = connection.host, connection.port
        create_socket = socket.socket
        proxy = getattr(connection, '_socks_options', None)
        if proxy:
            from socks import DEFAULT_PORTS, socksocket
            host, port = proxy['proxy_host'], proxy['proxy_port'] or DEFAULT_PORTS[proxy['socks_version']]
            create_socket = socksocket
        # A DNS lookup cannot be interrupted portably. It runs on the reader thread and
        # cannot open a socket after it returns if the deadline or Cancel has intervened.
        self.check()
        addresses = socket.getaddrinfo(host.strip('[]'), port, allowed_gai_family(), socket.SOCK_STREAM)
        connect_until = min(self.deadline, time.monotonic() + connection.timeout)
        last_error = None
        for family, kind, protocol, _, address in addresses:
            self.check()
            sock = create_socket(family, kind, protocol)
            tracked = False
            try:
                for option in connection.socket_options or ():
                    sock.setsockopt(*option)
                if connection.source_address:
                    sock.bind(connection.source_address)
                sock.setblocking(False)
                try:
                    socket.socket.connect(sock, address)
                except BlockingIOError:
                    while True:
                        left = min(self.check(), connect_until - time.monotonic())
                        if left <= 0:
                            raise TimeoutError('Connecting to the download server timed out.')
                        _, writable, failed = select.select([], [sock], [sock], min(left, 0.05))
                        if writable or failed:
                            error = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                            if error:
                                raise OSError(error, os.strerror(error))
                            break
                sock.settimeout(connection.timeout)
                with self.lock:
                    self.check()
                    # TLS takes ownership of the original socket. Shutting down a duplicate
                    # wakes its reads too, without touching the buffered response from here.
                    self.socket = sock.dup()
                    tracked = True
                if proxy:
                    proxy_type = proxy['socks_version']
                    sock.set_proxy(proxy_type, host, port, proxy['rdns'], proxy['username'], proxy['password'])
                    # TCP is already connected. Negotiate now that Cancel can close the socket.
                    sock._proxy_negotiators[proxy_type](sock, connection.host, connection.port)
                return sock
            except OSError as exc:
                if tracked:
                    self.close_socket()
                sock.close()
                last_error = exc
        raise last_error or OSError('No address for the download server.')

    def close_socket(self):
        with self.lock:
            if self.socket is not None:
                try:
                    self.socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass  # already disconnected
                finally:
                    self.socket.close()
                    self.socket = None

    def stop(self):
        self.stopped.set()
        self.close_socket()

    def watch(self, should_stop):
        while not should_stop():
            left = self.deadline - time.monotonic()
            if left <= 0:
                break
            if self.stopped.wait(min(left, _STOP_POLL)):
                return
        self.stop()


def _feed_adapter(limit):
    """Keep requests' certificate and proxy handling, with a socket owned by the read."""
    from requests.adapters import HTTPAdapter

    class FeedAdapter(HTTPAdapter):
        def _limit_connections(self, manager):
            pools = {}
            for scheme, pool in manager.pool_classes_by_scheme.items():
                class Connection(pool.ConnectionCls):
                    def _new_conn(self):
                        return limit.connect(self)

                class Pool(pool):
                    ConnectionCls = Connection

                pools[scheme] = Pool
            manager.pool_classes_by_scheme = pools

        def init_poolmanager(self, *args, **kwargs):
            super().init_poolmanager(*args, **kwargs)
            self._limit_connections(self.poolmanager)

        def proxy_manager_for(self, proxy, **kwargs):
            existing = proxy in self.proxy_manager
            manager = super().proxy_manager_for(proxy, **kwargs)
            if not existing:
                self._limit_connections(manager)
            return manager

    return FeedAdapter(pool_connections=1, pool_maxsize=1)


class _BodyReader(threading.Thread):
    """Read on a helper thread so DNS cannot keep the caller waiting and output stays with the caller."""

    def __init__(self, chunks, limit):
        super().__init__(name='client-download-reader', daemon=True)
        self.chunks = chunks
        self.limit = limit
        self.items = queue.Queue(maxsize=_AHEAD)

    def run(self):
        last = _END
        try:
            with self.chunks() as chunks:
                for chunk in chunks:
                    if not self._hand(chunk):
                        return
        except BaseException as e:  # noqa: BLE001 - handed to the download, which raises it
            last = e
        self._hand(last)

    def _hand(self, item):
        while not self.limit.stopped.is_set():
            try:
                self.items.put(item, timeout=_STOP_POLL)
                return True
            except queue.Full:
                continue
        return False

    def next(self, should_stop):
        while not should_stop():
            left = self.limit.deadline - time.monotonic()
            if left <= 0:
                raise FeedError(TIMEOUT_MESSAGE)
            try:
                item = self.items.get(timeout=min(left, _STOP_POLL))
            except queue.Empty:
                continue
            if time.monotonic() >= self.limit.deadline:
                raise FeedError(TIMEOUT_MESSAGE)
            if should_stop():
                return None
            if isinstance(item, BaseException):
                raise item
            return item
        return None


class Fetcher:
    """HTTP GETs with one deadline through redirects and the entire body, on the trusted origin."""

    TIMEOUT = (15, 30)
    FILE_LIST_TIMEOUT = 30
    DOWNLOAD_TIMEOUT = 60 * 60

    def __init__(self, src: Source, session=None, *, timeout=None):
        self.src = src
        self.timeout = self.TIMEOUT if timeout is None else timeout
        self._test_session = session

    @contextmanager
    def _session(self, limit):
        if self._test_session is not None:
            yield lambda url: self._test_session.get(url, stream=True, allow_redirects=False, timeout=self.timeout,
                                                     headers={'Cache-Control': 'no-cache'})
            return
        from requests import Request, Session

        with Session() as session, closing(_feed_adapter(limit)) as adapter:
            session.trust_env = not self.src.test       # a proxy must not see the loopback stand-in

            def get(url):
                request = session.prepare_request(Request('GET', url, headers={
                    'Cache-Control': 'no-cache', 'Connection': 'close',
                }))
                settings = session.merge_environment_settings(request.url, {}, True, None, None)
                # Session.send reads the body of a redirect even when redirects are disabled.
                return adapter.send(request, timeout=self.timeout, **settings)

            yield get

    @contextmanager
    def _open(self, url, *, suffix, limit):
        target = checked_url(url, self.src, suffix=suffix)
        with self._session(limit) as get:
            for _ in range(4):
                limit.check()
                try:
                    reply = get(target)
                except FeedError:
                    raise
                except Exception as e:  # noqa: BLE001 - requests' errors, said plainly
                    raise FeedError('Nucleus could not reach the download server. Check your internet connection '
                                    f'and try again. ({type(e).__name__})') from e
                try:
                    with closing(reply):
                        if reply.status_code in (301, 302, 303, 307, 308) and reply.headers.get('Location'):
                            target = checked_url(urljoin(target, reply.headers['Location']), self.src, suffix=suffix)
                            continue
                        if reply.status_code != 200:
                            raise FeedError(f'The download server answered HTTP {reply.status_code}. Try again later.')
                        yield reply
                        return
                finally:
                    limit.close_socket()
        raise FeedError('The download server redirected too many times.')

    @staticmethod
    def _chunks(reply, size, limit):
        """The body of `reply` in chunks of `size`. A connection that drops or stalls partway (requests'
        ChunkedEncodingError, ConnectionError, a read timeout) is a FeedError that says to try again."""
        body = reply.iter_content(size)
        while True:
            limit.check()
            try:
                chunk = next(body)
            except StopIteration:
                return
            except Exception as e:  # noqa: BLE001 - requests' errors, said plainly
                raise FeedError('The download was interrupted: the connection to the download server dropped. '
                                f'Try again. ({type(e).__name__})') from e
            yield chunk

    @contextmanager
    def _reader(self, url, size, *, suffix, deadline, should_stop, expected=None):
        if should_stop():
            yield iter((None,))
            return
        limit = _ConnectionLimit(deadline)

        @contextmanager
        def open_body():
            with self._open(url, suffix=suffix, limit=limit) as reply:
                declared = reply.headers.get('Content-Length')
                if expected is not None and declared is not None and declared.isdigit() and int(declared) != expected:
                    raise FeedError('The download is not the size the client feed names. Nothing was installed.')
                def chunks():
                    if expected is not None:
                        yield _HEADERS           # the download can now open the output file
                    yield from self._chunks(reply, size, limit)
                yield chunks()

        reader = _BodyReader(open_body, limit)
        threading.Thread(target=limit.watch, args=(should_stop,), name='client-download-deadline', daemon=True).start()
        reader.start()
        try:
            yield iter(lambda: reader.next(should_stop), _END)
        finally:
            limit.stop()

    def get_bytes(self, url, *, limit, suffix=None, deadline=None, should_stop=lambda: False) -> bytes | None:
        """Read up to `limit` bytes. A cancellable read returns None on Cancel."""
        if deadline is None:
            deadline = time.monotonic() + self.FILE_LIST_TIMEOUT
        with self._reader(url, 64 * 1024, suffix=suffix, deadline=deadline, should_stop=should_stop) as chunks:
            data = bytearray()
            for chunk in chunks:
                if chunk is None:
                    return None
                data += chunk
                if len(data) > limit:
                    raise FeedError('The download server sent more than the client feed allows.')
            return bytes(data)

    def download(self, url, path: Path, *, size, sha256, should_stop=lambda: False, progress=None, suffix=None):
        """Stream `url` into the new file `path`: never more than `size` bytes, its SHA-256 compared at the
        end. Returns False on Cancel, leaving any partial file closed for the caller to remove."""
        deadline = time.monotonic() + self.DOWNLOAD_TIMEOUT
        with self._reader(url, _CHUNK, suffix=suffix, deadline=deadline, should_stop=should_stop,
                          expected=size) as chunks:
            digest, count = hashlib.sha256(), 0
            if next(chunks) is None:
                return False
            with open(path, 'xb') as out:
                for chunk in chunks:
                    if chunk is None:
                        return False
                    count += len(chunk)
                    if count > size:
                        raise FeedError('The download is larger than the client feed says. Nothing was installed.')
                    digest.update(chunk)
                    out.write(chunk)
                    if progress:
                        progress(count, size)
            if count != size:
                raise FeedError(f'The download stopped early ({count} of {size} bytes). Try again.')
            if digest.hexdigest() != sha256:
                raise FeedError('The download is not the one the client feed names (its SHA-256 differs). '
                                'Nothing was installed.')
            return True


def fetch_offer(fetcher: Fetcher, *, deadline=None, should_stop=lambda: False) -> Offer | None:
    """The signed, checked offer of the feed `fetcher` reads."""
    url = fetcher.src.feed_url
    sep = '&' if '?' in url else '?'
    data = fetcher.get_bytes(f'{url}{sep}t={int(time.time())}', limit=MAX_FEED_BYTES, deadline=deadline,
                             should_stop=should_stop)
    return read_feed(data, fetcher.src) if data is not None else None


def fetch_file_list(fetcher: Fetcher, offer: Offer, *, deadline=None, should_stop=lambda: False) -> FileList | None:
    data = fetcher.get_bytes(offer.manifest_url, limit=offer.manifest_size, suffix='.json',
                             deadline=deadline, should_stop=should_stop)
    if data is None:
        return None
    check_bytes(data, offer.manifest_size, offer.manifest_sha256, 'file list')
    return read_manifest(data, offer)
