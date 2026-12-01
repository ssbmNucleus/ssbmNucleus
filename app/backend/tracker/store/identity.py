"""Slippi identity discovery for nucleOME mode.

Reads the Slippi Launcher's own config files to answer two questions:
  - where do the user's replays live? (Settings -> settings.rootSlpPath)
  - who is the user online? (netplay user.json -> displayName/connectCode/uid)

PRIVACY: user.json also contains `playKey`, the user's netplay auth secret.
This module extracts ONLY the identity fields and never returns, stores, or
logs anything else from that file.
"""
import json
import os
import stat
from pathlib import Path

from core import gates
from core.path_safety import NotLocalPath, local_path

from . import unlocked_replay_folder

SAFE_USER_FIELDS = ("displayName", "connectCode", "uid")
LEGACY_REPLAY_ROOT_KEY = "replay_root_override"
REPLAY_FOLDERS_KEY = "replay_folders"
EMPTY_REPLAY_FOLDERS_KEY = "replay_scan_empty"


def _launcher_dir(*parts):
    """The Slippi Launcher's electron config dir for this OS, or None.
    Delegates to shared.ingame.boot.launcher_dir — the single per-OS definition."""
    from shared.ingame.boot import launcher_dir
    return launcher_dir(*parts)


def read_launcher_settings():
    """Slippi Launcher electron-store Settings file (JSON, no extension).
    Delegates to shared.ingame.boot.read_launcher_settings — the single reader."""
    from shared.ingame.boot import read_launcher_settings as read
    return read()


def _documents_dir():
    """The real Documents folder. On Windows this must go through the shell
    API — OneDrive "Known Folder Move" redirects Documents away from
    ~/Documents, and the Slippi Launcher (Electron) follows that redirect
    when it picks its default replay folder."""
    if os.name == "nt":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            # CSIDL_PERSONAL = 5 (Documents), SHGFP_TYPE_CURRENT = 0
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return buf.value
        except OSError:
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def replay_folder_path(value, *, field="Replay folder"):
    """Gate the path before any filesystem lookup. Keep the old scan's path spelling."""
    path = local_path(value, field=field)
    native = Path(path)
    if not native.is_absolute():
        raise NotLocalPath(f"{field} must be a full path on this computer.", "form")
    # Check and walk the same path even when a saved spelling includes '..'.
    return os.path.normpath(path) if ".." in native.parts else path


def replay_path_key(path):
    """Compare Windows replay paths using their spelling on disk."""
    path = os.path.normpath(path)
    if os.name != "nt":
        return path
    try:
        candidate = Path(replay_folder_path(path))
    except NotLocalPath:
        return path

    drive = candidate.drive
    missing = []
    while True:
        try:
            # Keep the local-drive and no-link checks before resolving any path.
            replay_path_stat(candidate)
            real = Path(os.path.realpath(candidate, strict=True))
            return str(real.joinpath(*reversed(missing)))
        except (FileNotFoundError, NotADirectoryError):
            # A deleted file can still be matched to its listed folder.
            if candidate == candidate.parent:
                break
            missing.append(candidate.name)
            candidate = candidate.parent
        except (OSError, ValueError):
            break
    return drive.upper() + path[len(drive):]


def is_replay_link(info):
    # The Windows name-surrogate bit covers junctions, mount points and symlinks.
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_reparse_tag", 0) & 0x20000000)


def replay_path_stat(value):
    """Check an already gated path or its child, without traversing linked ancestors."""
    path = Path(value)
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 4:  # DRIVE_REMOTE
            raise NotLocalPath(f"Replay paths must be on this computer: {path}", "network")
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if is_replay_link(info):
            raise ValueError(f"Skipped linked replay path or junction: {part}")
    return info


def check_replay_folder(path):
    if not stat.S_ISDIR(replay_path_stat(path).st_mode):
        raise NotADirectoryError(f"Replay folder is not a directory: {path}")


def _folder_exists(path):
    try:
        check_replay_folder(replay_folder_path(path))
    except (OSError, ValueError):
        return False
    return True


def _slippi_replay_folders():
    settings = read_launcher_settings().get("settings") or {}
    root = settings.get("rootSlpPath") if isinstance(settings, dict) else None
    try:
        root = replay_folder_path(root)
    except NotLocalPath:
        root = None
    if root and _folder_exists(root):
        return [root]
    fallback = os.path.join(_documents_dir(), "Slippi")
    if not root:
        return [fallback]
    # Keep the offline configured folder visible while still finding the
    # Documents fallback whenever the old single-folder scan would use it.
    return [root, fallback] if _folder_exists(fallback) else [root]


def get_replay_root():
    """The available Slippi replay directory used by the built-in games."""
    return next((path for path in _slippi_replay_folders() if _folder_exists(path)), None)


def replay_root(conn):
    """The built-in games' existing write destination, also exposed to older clients."""
    from . import indexer
    override = indexer.kv_get(conn, LEGACY_REPLAY_ROOT_KEY)
    if override and _folder_exists(override):
        return replay_folder_path(override)
    return get_replay_root()


def added_replay_folders(conn):
    """The saved list, or the single folder an older version recorded."""
    from . import indexer
    saved = indexer.kv_get(conn, REPLAY_FOLDERS_KEY)
    if saved is None:
        legacy = indexer.kv_get(conn, LEGACY_REPLAY_ROOT_KEY)
        saved = [legacy] if legacy else []
    paths = {}
    for value in saved if isinstance(saved, list) else []:
        try:
            path = replay_folder_path(value)
        except NotLocalPath:
            continue
        paths.setdefault(replay_path_key(path), path)
    return paths


def _inside(key, roots):
    """Whether replay path key `key` is one of `roots` or inside one."""
    path = os.path.normcase(key)
    for root in roots:
        root = os.path.normcase(root)
        if path == root or path.startswith(root.rstrip(os.sep) + os.sep):
            return True
    return False


def _chosen_folders(roots):
    """The replay folders saved in the game's settings that are there now, outermost only: one that is a
    listed root or inside one is left out, and so is one inside another chosen folder, whichever file named
    it first. Compared by replay_path_key, so case and a trailing separator do not matter on Windows."""
    found = {}
    for value in unlocked_replay_folder.saved_folders():
        try:
            path = replay_folder_path(value)
        except NotLocalPath:
            continue
        if not _folder_exists(path):
            continue
        key = os.path.normcase(replay_path_key(path))
        if not _inside(key, roots):
            found.setdefault(key, path)
    return [path for key, path in found.items()
            if not _inside(key, [other for other in found if other != key])]


def replay_folders(conn, *, check_availability=True):
    """The scan sources and, for Settings, their current availability."""
    from . import indexer
    added = added_replay_folders(conn)
    folders = {}
    empty = indexer.kv_get(conn, EMPTY_REPLAY_FOLDERS_KEY) if check_availability else None
    empty_keys = {replay_path_key(path) for path in empty if isinstance(path, str)} if isinstance(empty, list) else set()

    def add(value, source, name):
        try:
            path = replay_folder_path(value)
        except NotLocalPath:
            return
        key = replay_path_key(path)
        if key not in folders:
            # Preserve the legacy spelling if it names an automatic folder.
            path = added.get(key, path)
            folder = folders[key] = {"path": path, "source": source, "name": name}
            if check_availability:
                folder["available"] = key not in empty_keys and _folder_exists(path)

    for path in _slippi_replay_folders():
        add(path, "slippi", "Slippi Launcher")
    if gates.enabled("play"):
        from play import shelf
        # Nucleus Unlocked saves to the Slippi folder above (replay_root, play/launch.py); its own
        # folder is used only when there is none, so it is listed then or once it holds replays.
        own = shelf.data_dir({"id": shelf.RETAIL_ID}) / shelf.REPLAY_DIR
        if _folder_exists(own) or replay_root(conn) is None:
            add(own, "unlocked", "Nucleus Unlocked")
    # A folder chosen in the game's own settings (Play's files, or a start outside Nucleus) wins over the
    # launch folder. It is listed while it is there (an unplugged drive drops out quietly and comes back
    # with it), and only when no listed folder or other chosen folder already covers it.
    for path in _chosen_folders([*folders, *added]):
        add(path, "chosen", "Nucleus Unlocked (chosen folder)")
    for path in added.values():
        add(path, "added", "Added folder")
    return list(folders.values())


def get_launcher_accounts():
    """Display names of accounts known to the launcher (no codes stored there)."""
    accounts = read_launcher_settings().get("accounts") or {}
    return [a.get("displayName") for a in accounts.get("list") or [] if a.get("displayName")]


def _netplay_user_json_candidates():
    """Where the netplay Dolphin's user.json can live, most likely first.

    Windows netplay Dolphin is portable (<launcher>/netplay/User/...); off
    Windows the config tree is XDG/Application Support — shared.ingame.boot's
    _dolphin_user_root() already encodes that per-OS layout."""
    out = []
    portable = _launcher_dir("netplay", "User", "Slippi", "user.json")
    if portable:
        out.append(portable)
    if os.name != "nt":
        try:
            from shared.ingame.boot import _dolphin_user_root
            out.append(str(_dolphin_user_root() / "Slippi" / "user.json"))
        except ImportError:
            pass
    return out


def get_netplay_identity():
    """Active netplay identity from user.json — identity fields ONLY."""
    path = next((p for p in _netplay_user_json_candidates()
                 if os.path.exists(p)), None)
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f) or {}
    except (OSError, json.JSONDecodeError):
        return {}
    return {k: data.get(k) for k in SAFE_USER_FIELDS if data.get(k)}


def login_code():
    """The active login's connect code, or None."""
    code = (get_netplay_identity().get("connectCode") or "").strip().upper()
    return code or None


def seen_login_codes(conn):
    """Slippi supports multiple logins but only the ACTIVE account's code is
    on disk (user.json is rewritten on switch). So we accumulate: a code seen
    in user.json is remembered as a login of this user and counts as "you"
    after a switch too. Only the active login is locked. A past login can be
    removed (set_codes), since it may be a friend who signed in once on this
    computer; it is then forgotten until it is the active login again, when
    this call records it afresh. Returns (seen, active)."""
    from . import indexer
    seen = indexer.kv_get(conn, "seen_login_codes") or []
    active = login_code()
    if active and active not in seen:
        seen = seen + [active]
        indexer.kv_set(conn, "seen_login_codes", seen)
    return seen, active


def set_codes(conn, codes, active=None):
    """Make exactly `codes` count as "me", plus the active login, which is
    always kept. A past login missing from `codes` is forgotten; a code that
    is not a login becomes a manual extra. Returns the codes now counted.

    Both lists are written in one transaction: they change together or not at
    all. `active` is the caller's seen_login_codes() answer, so user.json is
    read once per change."""
    from . import indexer
    wanted = []
    for c in codes:
        c = (c or "").strip().upper()
        if c and c not in wanted:
            wanted.append(c)
    seen = [c for c in (indexer.kv_get(conn, "seen_login_codes") or [])
            if c in wanted or c == active]
    if active and active not in seen:
        seen.append(active)
    extras = [c for c in wanted if c not in seen]
    with conn:
        for key, value in (("seen_login_codes", seen), ("user_codes", extras)):
            conn.execute(
                "INSERT INTO kv(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value)))
    return seen + extras


def known_user_codes(conn):
    """The codes already recorded as "me" (logins seen and not removed, plus
    manual extras), read-only: unlike user_codes it never records the active
    login."""
    from . import indexer
    codes = list(indexer.kv_get(conn, "seen_login_codes") or [])
    for c in indexer.kv_get(conn, "user_codes") or []:
        if c and c not in codes:
            codes.append(c)
    return codes


def user_codes(conn):
    """All codes that count as "me": logins seen and not removed (the active
    one always) + manual extras."""
    from . import indexer
    codes, _active = seen_login_codes(conn)
    for c in indexer.kv_get(conn, "user_codes") or []:
        if c and c not in codes:
            codes.append(c)
    return codes
