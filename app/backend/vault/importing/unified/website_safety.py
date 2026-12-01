"""Bounded website downloads and preflight for the exact archive before vault writes.

Every layer of the download -- the outer archive, each nested archive, and the
package converters the importer will later run -- spends ONE cumulative budget
(see core.safe_extract). Before the 2026-09-22 security review this function
counted the outer ZIP's declared expansion and then returned early for anything
that classified as a package, so a nested ZIP carrying a `fighter.yml` made the
outer archive a "package" and bought the payload inside it a complete exemption
from the byte, member and nesting limits. There are no exemptions now: package
archives skip the costume *inspection* (their costumes use a different
importer) but never the resource budget.
"""
import hashlib
import re
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import requests

MAX_DOWNLOAD = 256 * 1024 * 1024
MAX_EXPANDED = 512 * 1024 * 1024
MAX_ENTRIES = 10000
LIMIT_MESSAGE = 'Mod archive exceeds the website import safety limit. Nothing was imported.'


def download_budget():
    """The cumulative budget for one website download, shared by preflight+import."""
    from vault.importing.unified import detection
    from core.safe_extract import new_budget
    return new_budget(max_bytes=MAX_EXPANDED, max_members=MAX_ENTRIES,
                      max_depth=detection.MAX_CONTAINER_DEPTH + 1, max_seconds=180.0,
                      message=LIMIT_MESSAGE)


def inspect_archive(path, cancelled=lambda: False, mod_type=None, budget=None):
    # The importer's own classifier, container rules, costume detector and
    # Slippi check -- the same functions vault/routes/import_unified/routes.py
    # imports -- so this walks the archive exactly as the import will.
    from vault.importing.unified import detection
    from vault.importing import character_detector
    from core.rar_tools import rar_to_temp_zip
    from core.safe_archive import safe_extract_7z
    from core.safe_extract import preflight_zip
    import dat_processor  # on sys.path via core.config (SERVICES_DIR)
    budget = budget or download_budget()
    unsafe, checked, cache = [], 0, {}

    def scan(archive_path, label='', depth=0, validate_only=False, occurrence=''):
        nonlocal checked
        if cancelled():
            raise ValueError('Download cancelled. Nothing was imported.')
        with zipfile.ZipFile(archive_path) as archive:
            # Charges this layer's declared expansion and member count against
            # the whole operation, and refuses hostile member names, BEFORE any
            # member of it is read.
            preflight_zip(archive, budget=budget, occurrence=occurrence)
            # Follow the same package and container boundaries as the importer.
            # The classifier looks inside nested archives too, so it is given
            # the SAME ancestry this scan is using; otherwise the two passes
            # charge the same archive twice.
            kind = detection.detect_content_type(str(archive_path), 'website-mod.zip',
                                                 deep=False, budget=budget,
                                                 occurrence=occurrence)['type']
            package = kind in detection._PACKAGE_TYPES
            # Explicit protocol effects do not enter the costume importer, and a
            # package's costumes are read by the package converter -- but their
            # nested archives still have to be validated, so only the costume
            # inspection below is skipped.
            skip_costumes = validate_only or package or mod_type == 'effect'

            inner_archives = detection._list_inner_archives(str(archive_path))
            if inner_archives and depth >= budget.max_depth:
                # Silently stopping here is how a deeper header-only bomb
                # reached the real importer with nothing having looked at it
                # (2026-09-22 re-review, 1). What cannot be inspected is
                # refused, not waved through.
                raise ValueError(
                    'This download nests archives deeper than Nucleus can check '
                    f'({budget.max_depth} levels), so its contents cannot be verified. '
                    'Nothing was imported. Download it from the website and import the '
                    'files inside it.')
            if inner_archives:
                for member in inner_archives:
                    suffix = Path(member).suffix.lower()
                    with tempfile.TemporaryDirectory(prefix='nucleus-safety-') as temporary:
                        child = Path(temporary) / ('archive' + suffix)
                        child.write_bytes(archive.read(member))
                        bounds = budget.archive_limits()
                        if suffix == '.7z':
                            if not detection.HAS_7Z:
                                raise ValueError('Could not check the nested 7z archive. Nothing was imported.')
                            directory = Path(temporary) / 'unpacked'
                            with detection._py7zr().SevenZipFile(child, 'r') as seven:
                                safe_extract_7z(seven, directory, limits=bounds)
                            child = Path(temporary) / 'archive.zip'
                            with zipfile.ZipFile(child, 'w') as output:
                                for file in directory.rglob('*'):
                                    if file.is_file():
                                        output.write(file, file.relative_to(directory).as_posix())
                        elif suffix == '.rar':
                            # The importer now opens nested RARs, so this check
                            # has to look inside them too or it would wave
                            # through costumes that really do get imported.
                            converted = rar_to_temp_zip(child, limits=bounds)
                            if not converted:
                                raise ValueError('Could not check the nested RAR archive. Nothing was imported.')
                            child = Path(temporary) / 'archive.zip'
                            shutil.move(converted, child)
                        with budget.nested():
                            scan(child, label + member + ' / ', depth + 1,
                                 validate_only=skip_costumes,
                                 occurrence=f'{occurrence}!{member}')

            if skip_costumes:
                return
            for costume in character_detector.detect_character_from_zip(str(archive_path)) or []:
                if cancelled():
                    raise ValueError('Download cancelled. Nothing was imported.')
                raw = archive.read(costume['dat_file'])
                digest = hashlib.sha256(raw).hexdigest()
                if digest not in cache:
                    with tempfile.TemporaryDirectory(prefix='nucleus-safety-') as temporary:
                        dat = Path(temporary) / 'costume.dat'
                        dat.write_bytes(raw)
                        cache[digest] = dat_processor.validate_for_slippi(str(dat), auto_fix=False)
                validation = cache[digest]
                checked += 1
                if not validation.get('slippi_safe'):
                    unsafe.append({'name': (label + costume['dat_file'])[:500],
                                   'character': costume['character'], 'color': costume['color'],
                                   'unverified': bool(validation.get('error'))})

    scan(path)
    return {'unsafe_costumes': unsafe, 'checked_count': checked,
            'archive_hash': hashlib.sha256(Path(path).read_bytes()).hexdigest()}

ALLOWED_DOWNLOAD_HOSTS = ('media.ssbmnucleus.net', 'ssbmnucleus.net')
REDIRECTS = (301, 302, 303, 307, 308)
# The public API's counted download: it records the download for the creator,
# then redirects once to the zip (or, with ?file=, one file) on the media host.
_COUNTED_PATH = re.compile(r'/api/public/v1/mods/[1-9][0-9]{0,9}/download')
_COUNTED_QUERY = re.compile(r'(?:file=[1-9][0-9]{0,9})?')


def _check_download_url(url):
    """HTTPS, one of our two hosts, no credentials, no port, no control bytes.

    `_media` validates the URLs that come out of a post, but `_download` is
    also handed the fixed `/export-nucleus` route and the artwork URLs, so the
    check belongs at the fetch itself: this is the last point before bytes
    arrive.
    """
    if not isinstance(url, str) or not url or any(ord(c) < 32 for c in url):
        raise ValueError('That download link is not a Nucleus website address.')
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or parsed.username or parsed.password
            or parsed.port is not None or parsed.hostname not in ALLOWED_DOWNLOAD_HOSTS):
        raise ValueError('That download link is not a Nucleus website address.')
    return url


def _counted(url):
    """True for the public API's counted download link, the one URL that may redirect."""
    parsed = urlsplit(url)
    return (parsed.hostname == 'ssbmnucleus.net' and not parsed.fragment
            and bool(_COUNTED_PATH.fullmatch(parsed.path))
            and bool(_COUNTED_QUERY.fullmatch(parsed.query)))


def _redirect_target(response):
    """Where a counted download sends us: the media host and nowhere else."""
    location = response.headers.get('Location') or ''
    try:
        _check_download_url(location)
    except ValueError:
        location = ''
    if urlsplit(location).hostname != 'media.ssbmnucleus.net':
        raise ValueError('The website download was redirected elsewhere. Nothing was downloaded.')
    return location


def download_archive(url, destination, *, user_agent, max_bytes=MAX_DOWNLOAD):
    # URLs come exclusively from a public post or a fixed export route, never
    # from the model. Only the counted download link may redirect, exactly
    # once, and only to the media host; every other redirect is refused.
    _check_download_url(url)
    started = time.monotonic()
    headers = {'User-Agent': user_agent}
    try:
        response = requests.get(url, stream=True, timeout=(10, 30), allow_redirects=False,
                                headers=headers)
        if response.status_code in REDIRECTS and _counted(url):
            with response:
                target = _redirect_target(response)
            response = requests.get(target, stream=True, timeout=(10, 30),
                                    allow_redirects=False, headers=headers)
        with response:
            if response.status_code in REDIRECTS:
                # A redirect off the media host (or a second hop) is exactly how
                # an approved link would become a different object after the
                # user said yes.
                raise ValueError('The website download was redirected elsewhere. '
                                 'Nothing was downloaded.')
            if response.status_code != 200:
                raise ValueError(f'The website download failed (HTTP {response.status_code}).')
            if int(response.headers.get('Content-Length', 0)) > max_bytes:
                raise ValueError('This mod exceeds the 256 MB download limit. Download it from the website and import the files inside it.')
            size = 0
            with open(destination, 'wb') as output:
                for chunk in response.iter_content(1024 * 1024):
                    size += len(chunk)
                    if size > max_bytes or time.monotonic() - started > 180:
                        raise ValueError('This download exceeded the size or time limit. Download it from the website and import the files inside it.')
                    output.write(chunk)
    except requests.RequestException as exc:
        raise ValueError('The mod download was interrupted. Nothing was imported.') from exc
