"""
client_feed.py - the publisher's half of the Nucleus game client feed (Play installs from it:
app/backend/play/client_feed.py, docs/dev/PLAY_CLIENT_FEED.md).

Given the client ZIP and its sidecar manifest from the client's windows-build/client_release.py,
this writes the UNSIGNED feed JSON and prints the exact commands that sign and publish it with the
existing release tooling (tools/build/release_to_r2.py --client-zip ...). It signs nothing, reads
no credentials and uploads nothing.

    python tools/build/client_feed.py --zip <dir>/NucleusClient-0.1.0-win64.zip \
        --manifest <dir>/NucleusClient-0.1.0-win64.manifest.json --min-app-version 0.10.0

Before writing it checks what the app will check after the download: the sidecar is a format 1
``nucleus-client`` manifest for one version, named NucleusClient-<version>-win64 like the files, its
print_info says a release build (public_build and game_public_build true), the ZIP is the size and
SHA-256 the sidecar records, and (unless --no-unpack-check) the ZIP unpacks with the app's own
unpacker (play/client_feed.py extract) into a temporary folder, every file matching the sidecar's
list, nothing missing or extra.

Linux has its own feed, folder and package (app/backend/play/platforms.py): pass ``--platform linux``
with the ZIP and sidecar the client's tools/package_linux_release.py writes,

    python tools/build/client_feed.py --platform linux --zip <dir>/NucleusClient-0.1.1-linux-x86_64.zip \
        --manifest <dir>/NucleusClient-0.1.1-linux-x86_64.manifest.json --min-app-version 0.10.1

and the unsigned feed goes to app/releases/client/linux/. The Linux program cannot read its own game
library, so its print_info says ``"game_public_build": null``; this then reads the unpacked
melee_game.so itself, as the app does, and refuses one that does not export ``mu_public_build``.
For the Apple silicon bundle and sidecar from the client's tools/build_mac_release.sh,
pass ``--platform mac``. The unsigned feed goes to app/releases/client/mac/.
The default platform is Windows.
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / 'app' / 'backend'
OUT_DIR = REPO / 'app' / 'releases' / 'client' / 'windows'
BASE_URL = 'https://releases.ssbmnucleus.net/client/windows'
FEED_NAME = 'latest.json'
UNSIGNED_NAME = 'latest.unsigned.json'
#: OUT_DIR and BASE_URL above are the Windows platform's; platform_out_dir() and platform_base_url() answer for any.
DEFAULT_PLATFORM = 'windows'


def _backend_feed():
    """The app's own feed module (its schema, checks and unpacker), from this checkout."""
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
    from play import client_feed
    return client_feed


def client_platform(name=None):
    """The app's client platform record (default: Windows)."""
    _backend_feed()
    from play import platforms
    platform = platforms.by_key(name or DEFAULT_PLATFORM)
    if platform is None:
        raise SystemExit(f'--platform must be one of {", ".join(p.feed_dir for p in platforms.ALL)}, not {name!r}')
    return platform


def platform_out_dir(platform) -> Path:
    return OUT_DIR.parent / platform.feed_dir


def platform_base_url(platform) -> str:
    return f'https://releases.ssbmnucleus.net/client/{platform.feed_dir}'


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def canonical_manifest_bytes(manifest) -> bytes:
    """What the signature covers: the same as release_to_r2.canonical_manifest_bytes."""
    return json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def require_its_app(min_app_version: str, app_version: str = None) -> None:
    """A new Nucleus Unlocked needs the SSBM Nucleus it ships with (owner's rule, 2026-11-30), so a
    change on the app side never reaches a player through an older app. The feed's minAppVersion must
    be the app version this checkout releases (app/package.json). Raises SystemExit with the reason."""
    feed_mod = _backend_feed()
    if app_version is None:
        app_version = json.loads((REPO / 'app' / 'package.json').read_text(encoding='utf-8'))['version']
    need, app = feed_mod.parse_version(min_app_version), feed_mod.app_version_tuple(app_version)
    if app is None:
        raise SystemExit(f'app/package.json has no X.Y.Z version: {app_version!r}')
    if need != app:
        plain = '.'.join(map(str, app))
        raise SystemExit(f'--min-app-version is {min_app_version!r}, but this checkout releases SSBM Nucleus '
                         f'{plain}. A new Nucleus Unlocked needs the app it ships with: --min-app-version {plain}.')


def build_feed(zip_path: Path, manifest_path: Path, *, min_app_version: str, notes: str = '',
               base_url: str = None, pub_date: str = None, unpack_check: bool = True, platform=None,
               allow_adhoc: bool = False) -> dict:
    """The unsigned feed for one client release of `platform` (Windows, Linux or macOS).
    Raises SystemExit with the reason when the ZIP and sidecar do not belong together or the app would
    refuse them."""
    feed_mod = _backend_feed()
    platform = client_platform(platform) if platform is None or isinstance(platform, str) else platform
    real_base = platform_base_url(platform)
    base_url = base_url or real_base
    if allow_adhoc:
        from urllib.parse import urlsplit
        local = urlsplit(base_url)
        if platform.feed_dir != 'mac' or (local.scheme, local.hostname) != ('http', feed_mod.LOOPBACK):
            raise SystemExit('--allow-adhoc requires a Mac feed on http://127.0.0.1.')
    if platform.feed_dir == 'mac' and not unpack_check:
        raise SystemExit('Mac bundles require the unpack check. Run without --no-unpack-check.')
    zip_path, manifest_path = Path(zip_path), Path(manifest_path)
    if feed_mod.parse_version(min_app_version) is None:
        raise SystemExit(f'--min-app-version must be X.Y.Z, not {min_app_version!r}')
    for path in (zip_path, manifest_path):
        if not path.is_file():
            raise SystemExit(f'not found: {path}')
    raw_manifest = manifest_path.read_bytes()
    sidecar = json.loads(raw_manifest.decode('utf-8'))
    version = sidecar.get('version')
    if feed_mod.parse_version(version) is None:
        raise SystemExit(f'the sidecar names version {version!r}, not X.Y.Z')
    if sidecar.get('kind') != feed_mod.MANIFEST_KIND:
        raise SystemExit(f'the sidecar is kind {sidecar.get("kind")!r}, not {feed_mod.MANIFEST_KIND!r}: '
                         'package the client again with the current client_release.py')
    name = platform.package_name(version)
    if (zip_path.name, manifest_path.name) != (f'{name}.zip', f'{name}.manifest.json'):
        raise SystemExit(f'the files must be named {name}.zip and {name}.manifest.json '
                         f'(not {zip_path.name} and {manifest_path.name})')
    info = sidecar.get('print_info') if isinstance(sidecar.get('print_info'), dict) else {}
    # Linux clients that cannot read their library report null. Verify the unpacked ELF below.
    library_unread = platform.feed_dir == 'linux' and info.get('public_build') is True and info.get('game_public_build') is None
    if not library_unread and not all(info.get(field) is True for field in ('public_build', 'game_public_build')):
        raise SystemExit('the sidecar\'s print_info does not say public_build and game_public_build are true: '
                         'this is not a release build, and the app refuses to install it')
    if library_unread and not unpack_check:
        raise SystemExit('the sidecar\'s print_info does not say whether the game library is a release build, '
                         'and --no-unpack-check keeps this from reading it: run without --no-unpack-check')
    zip_size, zip_sha = zip_path.stat().st_size, sha256_of(zip_path)
    recorded = sidecar.get('zip') or {}
    if recorded.get('size') != zip_size or recorded.get('sha256') != zip_sha:
        raise SystemExit(f'{zip_path.name} is not the ZIP {manifest_path.name} describes '
                         f'(sidecar: {recorded.get("size")} bytes {recorded.get("sha256")}; '
                         f'file: {zip_size} bytes {zip_sha})')
    if recorded.get('name') != zip_path.name:
        raise SystemExit(f'the sidecar names {recorded.get("name")!r}, the ZIP is {zip_path.name!r}')
    if sidecar.get('git_dirty'):
        raise SystemExit('the sidecar says the client was built from uncommitted changes (git_dirty): '
                         'publish only a clean build')
    base = base_url.rstrip('/')
    feed = {
        'schema': feed_mod.FEED_SCHEMA,
        'format': feed_mod.FEED_FORMAT,
        'version': version,
        'minAppVersion': min_app_version,
        'notes': notes or f'Nucleus {version}',
        'pub_date': pub_date or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z'),
        'platforms': {
            platform.key: {
                'url': f'{base}/{zip_path.name}',
                'size': zip_size,
                'sha256': zip_sha,
                'manifest': {
                    'url': f'{base}/{manifest_path.name}',
                    'size': len(raw_manifest),
                    'sha256': hashlib.sha256(raw_manifest).hexdigest(),
                },
            },
        },
    }
    if isinstance(sidecar.get('git_commit'), str):
        feed['commit'] = sidecar['git_commit']
    # What the app does with it, minus the signature and the network: the schema, the file list.
    # A base URL other than the real one (a local stand-in) is checked against its own origin.
    src = feed_mod.production_source(platform) if base == real_base else _stand_in_source(feed_mod, base, platform)
    work = Path(tempfile.mkdtemp(prefix='client-feed-check-'))
    try:
        offer = feed_mod.parse_feed(feed, src)
        files = feed_mod.read_manifest(raw_manifest, offer)
        if unpack_check:
            feed_mod.extract(zip_path, work / 'unpacked', files)
        if platform.feed_dir == 'mac' and not allow_adhoc:
            bundle = work / 'unpacked' / Path(platform.source_exe).parents[2]
            _verify_mac_release(bundle)
        if library_unread:
            from play import client
            if client.library_exports(work / 'unpacked' / platform.game_library, client.PUBLIC_BUILD_SYMBOL) is not True:
                raise SystemExit(f'{platform.game_library} in the ZIP does not export {client.PUBLIC_BUILD_SYMBOL}: '
                                 'the game library is not a release build, and the app refuses to install it')
    except feed_mod.FeedError as e:
        raise SystemExit(f'the app would refuse this release: {e}')
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return feed


def _verify_mac_release(bundle: Path):
    if sys.platform != 'darwin':
        raise SystemExit('Verify the Developer ID signature and notarization for a Mac feed on macOS.')
    developer_id = ('anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists '
                    'and certificate leaf[field.1.2.840.113635.100.6.1.13] exists')
    try:
        subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', '--all-architectures',
                        f'-R={developer_id}', str(bundle)],
                       capture_output=True, text=True, check=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        raise SystemExit('The Mac bundle needs a valid Developer ID Application signature.') from error
    try:
        result = subprocess.run(['/usr/sbin/spctl', '--assess', '--type', 'execute', '--verbose=4', str(bundle)],
                                capture_output=True, text=True, check=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        raise SystemExit('Gatekeeper could not verify notarization for the Mac bundle.') from error
    if 'source=Notarized Developer ID' not in result.stderr.splitlines():
        raise SystemExit('The Mac bundle needs verified Developer ID notarization.')


def _stand_in_source(feed_mod, base: str, platform=None):
    """The trust rules for a feed served somewhere other than the real site (only a local test
    stand-in can be one; the app itself refuses anything else)."""
    from dataclasses import replace
    from urllib.parse import urlsplit
    parts = urlsplit(base + '/')
    prod = feed_mod.production_source(platform or client_platform())
    return replace(prod, feed_url=base + '/' + FEED_NAME, scheme=parts.scheme, host=parts.hostname,
                   port=parts.port, path_prefix=parts.path, test=True)


def release_command(zip_path: Path, manifest_path: Path, min_app_version: str, notes: str, dry_run: bool,
                    platform=None) -> str:
    args = ['python', 'tools/build/release_to_r2.py', '--client-zip', f'"{zip_path}"',
            '--client-manifest', f'"{manifest_path}"', '--client-min-app-version', min_app_version]
    if platform is not None and platform.feed_dir != DEFAULT_PLATFORM:
        args += ['--client-platform', platform.feed_dir]
    if notes:
        args += ['--notes', json.dumps(notes)]
    args.append('--dry-run' if dry_run else '--require-upload')
    return ' '.join(args)


def main(argv=None):
    _backend_feed()
    from play import platforms

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--zip', type=Path, required=True,
                    help='NucleusClient-<version>-<win64|linux-x86_64|mac-arm64>.zip')
    ap.add_argument('--manifest', type=Path, required=True,
                    help='the ZIP’s matching .manifest.json sidecar')
    ap.add_argument('--platform', default=DEFAULT_PLATFORM, choices=tuple(p.feed_dir for p in platforms.ALL),
                    help='whose client this is: its feed, folder and package names (default: windows)')
    ap.add_argument('--min-app-version', required=True,
                    help='the oldest SSBM Nucleus that may install it (X.Y.Z): the app version this checkout '
                         'releases, since a new client needs the app it ships with')
    ap.add_argument('--notes', default='')
    ap.add_argument('--out', type=Path, default=None,
                    help=f'where {UNSIGNED_NAME} is written (default: app/releases/client/<platform>)')
    ap.add_argument('--base-url', default=None,
                    help='default: https://releases.ssbmnucleus.net/client/<platform>')
    ap.add_argument('--no-unpack-check', action='store_true', help='skip unpacking the ZIP with the app\'s unpacker')
    ap.add_argument('--allow-adhoc', action='store_true',
                    help='allow an ad-hoc Mac bundle for a loopback test feed')
    args = ap.parse_args(argv)
    platform = client_platform(args.platform)
    args.out = args.out or platform_out_dir(platform)
    require_its_app(args.min_app_version)
    feed = build_feed(args.zip, args.manifest, min_app_version=args.min_app_version, notes=args.notes,
                      base_url=args.base_url, unpack_check=not args.no_unpack_check, platform=platform,
                      allow_adhoc=args.allow_adhoc)
    args.out.mkdir(parents=True, exist_ok=True)
    unsigned = args.out / UNSIGNED_NAME
    unsigned.write_text(json.dumps(feed, indent=2) + '\n', encoding='utf-8')
    print(f'unsigned feed: {unsigned}')
    print(f'  version {feed["version"]}, needs SSBM Nucleus {feed["minAppVersion"]}+, '
          f'{platform.label} ZIP {feed["platforms"][platform.key]["size"] / 1e6:.1f} MB')
    if args.allow_adhoc:
        return 0
    print()
    print('Sign and stage it (no upload; prints the aws-cli commands in order):')
    print('  ' + release_command(args.zip, args.manifest, args.min_app_version, args.notes, True, platform))
    print('Then publish it (uploads the ZIP and its file list first, the signed latest.json last):')
    print('  ' + release_command(args.zip, args.manifest, args.min_app_version, args.notes, False, platform))
    return 0


if __name__ == '__main__':
    sys.exit(main())
