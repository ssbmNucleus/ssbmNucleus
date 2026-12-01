"""
The portrait a vault costume should INSTALL with.

A skin's `alternate_csps` list + `active_csp_id` decide which portrait the
vault SHOWS, but the costume ZIP's `csp.png` is only ever the ORIGINAL (or
missing). MexCLI's import-costume reads csp.png straight out of the zip, so
without this step every install shipped the original portrait -- or, when the
zip had no csp.png at all, no portrait (see `install_csp_bytes`) -- no matter
what the user picked in Portraits ("Manage CSPs").

`prepare_install_zip` returns a TEMP copy of the zip with the right csp.png
(caller unlinks it after install), or None when the vault zip is fine as-is.
The vault zip itself is never touched (same contract as falcon_neutralize).

A costume with no portrait at all never installs without one (issue 71): MexCLI
would save it as `csp: null`, and the m-ex export then points its slot at image
0, Mario's first portrait. `install_portrait` is that one rule -- a render of the
costume, else the slot's own portrait -- and every install path reaches it:
Add, batch Add (`prepare_install_zips`, on the CSP render pool), Replace and
Randall's delivery through `prepare_install_zip`, custom-character skins
directly. A render is filed on the Vault costume (`keep_rendered_portrait`).

Custom-character skins have their own bake-in path (projects/routes/custom_characters.py
`_zip_bytes_with_active_csp`); `active_alt_csp_path` is shared with it.

`next_alt_csp_number` numbers every NEW alternate portrait file (pose renders,
CSP-manager uploads, HD regens, retakes) so none lands on a surviving one.

`resolve_active_portrait` reads which alternate (and pose) is active, for the
portrait retakes and Randall's portrait preview.

`put_pose_portrait` files a render of a pose (one portrait per pose), and
`show_pose_portrait` makes it the one the skin shows: the pose menu and a
retake that names a pose both end with the pose's picture on screen.
"""
import logging
import os
import re
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

from core.config import VANILLA_ASSETS_DIR
from core.constants import CHAR_PREFIXES, VANILLA_CSS_COLOR_ORDER

logger = logging.getLogger(__name__)

_CSP_MEMBER_NAMES = ('csp.png', 'csp')

# <skin>_csp_alt_<N>[_hd].<ext>
_ALT_CSP_NUMBER = re.compile(r'_csp_alt_(\d+)(?:_hd)?\.[^.]+$')


def next_alt_csp_number(alt_csps):
    """N for a new `<skin>_csp_alt_<N>[_hd]` file: one past the highest N in use.

    Not len(alt_csps)+1 -- once an alternate is removed in the CSP manager that
    count lands on a surviving alternate's number and the new file overwrites
    its portrait."""
    used = [0]
    for alt in alt_csps or []:
        match = _ALT_CSP_NUMBER.search(alt.get('filename') or '')
        if match:
            used.append(int(match.group(1)))
    return max(used) + 1


def put_pose_portrait(skin, skin_id, pose_name, is_hd, write):
    """Record a render of `pose_name` on the skin and return its alternate entry.

    A skin holds ONE portrait per pose and size. Portraits, the swap and the
    vault card all take the first entry carrying a pose's name, so a second
    pair for the same pose is a picture nobody is ever shown: rendering a pose
    again replaces its picture in the same file.

    `write(filename)` puts the picture into the skin's folder. The entry is
    recorded only after it returns, so a failed write leaves no entry behind.
    A new SD and HD of one pose share their number.
    """
    alts = skin.setdefault('alternate_csps', [])
    is_hd = bool(is_hd)
    held = next((a for a in alts if a.get('pose_name') == pose_name
                 and bool(a.get('is_hd')) == is_hd), None)
    if held is not None:
        write(held['filename'])
        held['timestamp'] = datetime.now().isoformat()
        return held

    suffix = '_hd' if is_hd else ''
    sibling = next((a for a in alts if a.get('pose_name') == pose_name), None)
    match = _ALT_CSP_NUMBER.search((sibling or {}).get('filename') or '')
    number = int(match.group(1)) if match else next_alt_csp_number(alts)
    if any(a.get('filename') == f"{skin_id}_csp_alt_{number}{suffix}.png" for a in alts):
        number = next_alt_csp_number(alts)
    filename = f"{skin_id}_csp_alt_{number}{suffix}.png"
    write(filename)
    entry = {
        'id': f"alt_{int(time.time())}_{number}{suffix}",
        'filename': filename,
        'pose_name': pose_name,
        'is_hd': is_hd,
        'timestamp': datetime.now().isoformat(),
    }
    alts.append(entry)
    return entry


def show_pose_portrait(skin, pose_name):
    """Make the skin's portrait of `pose_name` the one it shows; returns the
    entry now active (None when the skin has no portrait of that pose). The SD
    member is the pointer, as the Portraits swap stores it."""
    alts = skin.get('alternate_csps') or []
    of_pose = [a for a in alts if a.get('pose_name') == pose_name]
    shown = next((a for a in of_pose if not a.get('is_hd')), None) or next(iter(of_pose), None)
    if shown is not None:
        skin['active_csp_id'] = shown.get('id')
    return shown


def resolve_active_portrait(skin_meta):
    """Resolve the costume's currently active portrait from metadata.

    Returns (active_alt, pose_name): the active alternate dict (None when the
    original/default CSP is active) and its pose name (None = default pose). A
    swap stores active_csp_id pointing at the SD member of a pose group, but we
    fold an HD pointer back to its SD sibling just in case.
    """
    skin_meta = skin_meta or {}
    alt_csps = skin_meta.get('alternate_csps', [])
    active_csp_id = skin_meta.get('active_csp_id')
    if not active_csp_id:
        return None, None
    active_alt = next((a for a in alt_csps if a.get('id') == active_csp_id), None)
    if active_alt and active_alt.get('is_hd'):
        active_alt = next((a for a in alt_csps
                           if a.get('pose_name') == active_alt.get('pose_name')
                           and not a.get('is_hd')), active_alt)
    pose_name = active_alt.get('pose_name') if active_alt else None
    return active_alt, pose_name


def active_alt_csp_path(skin_dir, skin):
    """Path of the skin's active SD alternate portrait, or None (original active).

    `active_csp_id` may (legacy) point at the HD member of a pose group; the game
    slot wants the SD render, so fold it to the SD sibling with the same pose."""
    if not skin:
        return None
    active_id = skin.get('active_csp_id')
    if not active_id:
        return None
    alts = skin.get('alternate_csps') or []
    active = next((a for a in alts if a.get('id') == active_id), None)
    if not active:
        return None
    if active.get('is_hd'):
        pose_name = active.get('pose_name')
        sd = next((a for a in alts
                   if a.get('pose_name') == pose_name and not a.get('is_hd')), None)
        if sd is None:
            return None
        active = sd
    filename = active.get('filename')
    if not filename:
        return None
    path = Path(skin_dir) / filename
    return path if path.exists() else None


def _csp_member(zf):
    return next((i for i in zf.infolist() if not i.is_dir()
                 and Path(i.filename).name.lower() in _CSP_MEMBER_NAMES), None)


def _zip_has_csp(zip_path):
    with zipfile.ZipFile(zip_path, 'r') as zf:
        return _csp_member(zf) is not None


def zip_csp(zip_path):
    """The csp.png bytes a costume ZIP carries, or None."""
    with zipfile.ZipFile(zip_path, 'r') as zf:
        member = _csp_member(zf)
        return zf.read(member) if member is not None else None


def install_csp_bytes(zip_path, skin):
    """csp.png bytes the install should carry, or None to install the zip as-is.

    1. an active alternate -> its SD file (the user's pick in Portraits)
    2. the zip has no csp.png but the standalone <id>_csp.png exists -> that
       (otherwise the costume has no portrait at all: see install_portrait)
    3. None -> the zip's own csp.png (the original) is right."""
    zip_path = Path(zip_path)
    alt = active_alt_csp_path(zip_path.parent, skin)
    if alt is not None:
        return alt.read_bytes()
    if skin and not _zip_has_csp(zip_path):
        standalone = zip_path.parent / (skin.get('csp_filename') or f"{zip_path.stem}_csp.png")
        if standalone.exists():
            return standalone.read_bytes()
    return None


def zip_with_csp(zip_path, csp_bytes, temp_dir=None):
    """Write a temp copy of `zip_path` whose csp.png is `csp_bytes`; return its path."""
    zip_path = Path(zip_path)
    fd, tmp_name = tempfile.mkstemp(prefix=f'{zip_path.stem}_portrait_', suffix='.zip', dir=temp_dir)
    import os
    os.close(fd)
    tmp = Path(tmp_name)
    with zipfile.ZipFile(zip_path, 'r') as src, \
            zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            if not item.is_dir() and Path(item.filename).name.lower() in _CSP_MEMBER_NAMES:
                continue
            dst.writestr(item, src.read(item.filename))
        dst.writestr('csp.png', csp_bytes)
    return tmp


def find_vault_skin(metadata, zip_path):
    """The metadata skin entry for a vault costume zip (storage/<Character>/<id>.zip)."""
    if not metadata:
        return None
    zip_path = Path(zip_path)
    char_data = (metadata.get('characters') or {}).get(zip_path.parent.name)
    if not char_data:
        return None
    return next((s for s in char_data.get('skins', [])
                 if s.get('id') == zip_path.stem and s.get('type') != 'folder'), None)


def prepare_install_zip(vault_zip, metadata, source_zip=None, temp_dir=None, *,
                        character=None, color=None, popo_csp=None, paired_dat=None, keep=None):
    """Temp zip carrying the portrait the costume installs with, or None to install as-is.

    `vault_zip` locates the skin (storage/<Character>/<id>.zip) and its portrait
    files; `source_zip` is the archive to copy everything else from -- pass the
    Falcon-neutralized temp when there is one, else it defaults to `vault_zip`.

    With `character` (the fighter it installs as), a costume that has no portrait
    at all gets one by `costume_portrait`: a render of itself, else the vanilla
    portrait of `color` (the slot a Replace fills; an Add takes the costume's own
    colour). `popo_csp` / `paired_dat` are the Ice Climbers pair's (Nana copies
    Popo; Popo renders with his Nana, found from the skin's `paired_nana_id` when
    not given). A render is appended to `keep` as (vault_zip, png): the caller
    files it on the Vault costume with `keep_rendered_portraits` once installed."""
    vault_zip = Path(vault_zip)
    source_zip = Path(source_zip) if source_zip else vault_zip
    try:
        skin = find_vault_skin(metadata, vault_zip)
        csp = install_csp_bytes(vault_zip, skin)
        if character and _renders(vault_zip, csp):
            if character == 'Ice Climbers' and paired_dat is None:
                paired_dat = _paired_nana_dat(metadata, skin)
            csp, rendered = costume_portrait(character, vault_zip, color=color,
                                             popo_csp=popo_csp, paired_dat=paired_dat)
            if rendered and keep is not None and character != 'Nana':
                keep.append((vault_zip, csp))
        if csp is None:
            return None
        tmp = zip_with_csp(source_zip, csp, temp_dir=temp_dir)
        logger.info(f"Install portrait: {vault_zip.name} -> portrait baked into {tmp.name}")
        return tmp
    except Exception as e:  # noqa: BLE001 - fail open: install the vault zip as-is
        logger.warning(f"Install portrait: could not prepare {vault_zip.name}: {e}")
        return None


def prepare_install_zips(jobs, metadata, *, keep=None):
    """`prepare_install_zip` for many costumes at once (batch Add, Randall's delivery).

    jobs: [(vault_zip, source_zip, character)] -> [temp zip | None], in order.
    When two or more need a render they run side by side on the CSP render pool
    (the one already running, else one sized as the ISO scan sizes its own),
    each under its own render deadline; the others are only a file copy."""
    def one(job):
        vault_zip, source_zip, character = job
        return prepare_install_zip(vault_zip, metadata, source_zip=source_zip,
                                   character=character, keep=keep)

    renders = sum(1 for vault_zip, _, character in jobs
                  if character and needs_portrait(vault_zip, metadata))
    if renders < 2:
        return [one(job) for job in jobs]
    import contextlib
    from concurrent.futures import ThreadPoolExecutor
    import generate_csp
    from shared.rendering.csp_concurrency import csp_workers
    from shared.rendering.csp_pool import active_pool
    running = generate_csp.get_active_pool()
    workers = running.size if running is not None else min(renders, csp_workers(default_limit=4))
    pool = contextlib.nullcontext(running) if running is not None else active_pool(workers=workers)
    with pool, ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(one, jobs))


def _renders(vault_zip, csp):
    """THE check for whether an install renders a portrait: `csp` (what
    install_csp_bytes found: an active alternate or the standalone file) is None
    and the zip has no csp.png either."""
    return csp is None and not _zip_has_csp(vault_zip)


def needs_portrait(vault_zip, metadata):
    """Whether installing this vault costume renders a portrait first: it has none in
    its zip, as a standalone file or as an active alternate. The install itself
    (prepare_install_zip), batch Add and Replace's "Making a portrait" bar
    (GET /api/mex/install-portrait) all ask this one check."""
    try:
        vault_zip = Path(vault_zip)
        return _renders(vault_zip, install_csp_bytes(vault_zip, find_vault_skin(metadata, vault_zip)))
    except (OSError, zipfile.BadZipFile):
        return False


# ---- a costume with no portrait (issue 71) ---------------------------------------

RENDER_LIMIT_S = 60.0      # one render; a renderer still running then is killed
_GW_NAMES = ('Mr. Game & Watch', 'G&W')
_COSTUME_SUFFIXES = ('.dat', '.usd')


def install_portrait(render, fallback, *, label='costume', limit=None):
    """THE rule for a costume that has no portrait: a render of the costume, else
    the slot's own portrait. -> (png | None, rendered).

    MexCLI saves a costume with no csp.png as `csp: null`, and the m-ex export
    then points its slot at image 0, Mario's first portrait. `render()` and
    `fallback()` each return PNG bytes or None, and each runs under a `limit`
    second render deadline (generate_csp.render_deadline): a renderer still
    running then is killed. An exception or a timeout is a failed render, which
    falls back; it never fails the install. Every install path reaches this:
    vault costumes through `costume_portrait`, custom-character skins with the
    character's default skin portrait as their fallback."""
    limit = RENDER_LIMIT_S if limit is None else limit
    png = _attempt(render, limit, f'render of {label}')
    if png:
        logger.info(f"Install portrait: rendered {label}")
        return png, True
    png = _attempt(fallback, limit, f'fallback portrait for {label}')
    if png:
        logger.info(f"Install portrait: {label} keeps the slot's own portrait")
    else:
        logger.warning(f"Install portrait: no render and no fallback portrait for {label}")
    return png, False


def _attempt(step, limit, what):
    import generate_csp
    try:
        with generate_csp.render_deadline(limit):
            return step() or None
    except generate_csp.RenderTimeout as exc:
        # The one line a timeout logs: the renderers below re-raise it unlogged.
        logger.warning(f"Install portrait: {what} stopped at the {limit:g} s limit ({exc})")
        return None
    except Exception as exc:  # noqa: BLE001 - a failed render falls back
        logger.warning(f"Install portrait: {what} failed: {exc}")
        return None


def costume_portrait(character, zip_path, *, color=None, popo_csp=None, paired_dat=None):
    """`install_portrait` for a vanilla fighter's costume ZIP. -> (png | None, rendered).

    The render is the Vault's own (build_csp_and_stock: Popo with his Nana, Nana
    copies Popo). The fallback is the vanilla portrait of `color`, the slot a
    Replace fills; a new slot (Add) takes the colour the costume was made for.
    Mr. Game & Watch plays in his costume's gaw.json colours, or black without
    one (MexCLI writes the slot's GawColors row from that file), so his render
    and his fallback are both made in them."""
    dat_name, dat = _costume_dat(zip_path)
    gw_colors = None
    if character in _GW_NAMES:
        from shared.rendering.costume_preview import gw_colors_from_zip
        gw_colors = gw_colors_from_zip(zip_path)
    code = _colour_code(dat_name)

    def render():
        if dat is None:
            return None
        from shared.rendering.costume_assets import build_csp_and_stock
        assets = build_csp_and_stock(
            character, f"Pl{CHAR_PREFIXES.get(character, '')}{code}", dat,
            paired_dat_data=paired_dat, is_nana=character == 'Nana', popo_csp=popo_csp,
            allow_stock_gen=False, gw_colors=gw_colors, log=logger)
        return assets.get('csp')

    return install_portrait(render, lambda: slot_portrait(character, color or code, gw_colors),
                            label=f"{character} {dat_name or Path(zip_path).name}")


def slot_portrait(character, color, gw_colors=None):
    """A slot's vanilla portrait: `character`'s `color`, else the fighter's default.

    Nana has none of her own; her slots show Popo's at the same position. Mr.
    Game & Watch's four slots share one model, so his is made in the slot's
    colours (`gw_slot_portrait`)."""
    if character in _GW_NAMES:
        return gw_slot_portrait(gw_colors)
    if character == 'Nana':
        nana, popo = VANILLA_CSS_COLOR_ORDER['Nana'], VANILLA_CSS_COLOR_ORDER['Ice Climbers']
        return (_vanilla_csp('Nana', color)
                or _vanilla_csp('Ice Climbers', popo[nana.index(color)] if color in nana else 'Nr'))
    return _vanilla_csp(character, color) or _vanilla_csp(character, 'Nr')


def gw_slot_portrait(gw_colors=None):
    """Mr. Game & Watch's vanilla portrait in a slot's colours, made the way Restore
    Vanilla makes his: the vanilla model rendered in them. Black (no colours) is
    the extracted vanilla portrait itself, which is also the answer when that
    render fails."""
    folder = VANILLA_ASSETS_DIR / 'Mr. Game & Watch' / 'PlGwNr'
    dat = folder / 'PlGwNr.dat'
    if gw_colors and dat.is_file():
        def render():
            from shared.rendering.costume_assets import build_csp_and_stock
            return build_csp_and_stock('Mr. Game & Watch', 'PlGwNr', dat.read_bytes(),
                                       allow_stock_gen=False, gw_colors=gw_colors,
                                       log=logger).get('csp')
        png = _attempt(render, RENDER_LIMIT_S, 'vanilla Mr. Game & Watch in the slot colours')
        if png:
            return png
    return _vanilla_csp('Mr. Game & Watch', 'Nr')


def _vanilla_csp(character, color):
    prefix = CHAR_PREFIXES.get(character)
    path = VANILLA_ASSETS_DIR / character / f'Pl{prefix}{color}' / 'csp.png'
    return path.read_bytes() if prefix and path.is_file() else None


def _costume_dat(zip_path):
    """(DAT name, bytes) of a costume ZIP's one DAT; bytes are None unless it has exactly one."""
    with zipfile.ZipFile(zip_path, 'r') as zf:
        dats = [i for i in zf.infolist() if not i.is_dir()
                and Path(i.filename).suffix.lower() in _COSTUME_SUFFIXES]
        name = Path(dats[0].filename).name if dats else None
        return name, (zf.read(dats[0]) if len(dats) == 1 else None)


def _colour_code(dat_name):
    """The vanilla colour a costume was made for: PlFxGrMod.dat -> 'Gr'."""
    stem = Path(dat_name or '').stem
    return stem[4:6].capitalize() if len(stem) >= 6 else 'Nr'


def _paired_nana_dat(metadata, skin):
    """Nana's DAT for an Ice Climbers Popo skin's two-climber render, or None."""
    if not (skin or {}).get('paired_nana_id'):
        return None
    try:
        from shared.rendering.costume_preview import paired_nana_zip
        path = paired_nana_zip(metadata, skin)
        return _costume_dat(path)[1] if path else None
    except (OSError, zipfile.BadZipFile):
        return None


class _Unchanged(Exception):
    """Leave the metadata as it was (metadata_transaction saves only on a clean exit)."""


def keep_rendered_portrait(vault_zip, png):
    """File a render on the Vault costume it was made for, so its card stops being
    blank and its next install does not render again. -> whether it was filed.

    Only a costume that still has no portrait: an active alternate, a csp.png in
    its zip or a standalone <id>_csp.png means it has one, and it is never
    changed. Writes the standalone file (whole: a temp file, then os.replace) and
    the skin's has_csp/csp_source/csp_filename in one metadata_lock hold; the
    vault zip itself is never touched."""
    from core.metadata import metadata_transaction
    vault_zip = Path(vault_zip)
    try:
        with metadata_transaction() as metadata:
            skin = find_vault_skin(metadata, vault_zip)
            if not png or skin is None or not vault_zip.is_file() or _zip_has_csp(vault_zip) \
                    or active_alt_csp_path(vault_zip.parent, skin) is not None:
                raise _Unchanged
            name = f"{vault_zip.stem}_csp.png"
            target = vault_zip.parent / name
            held = vault_zip.parent / (skin.get('csp_filename') or name)
            if target.exists() or held.exists():
                raise _Unchanged
            _write_whole(target, png)
            skin['has_csp'] = True
            skin['csp_source'] = 'generated'
            skin['csp_filename'] = name
    except _Unchanged:
        return False
    except Exception as exc:  # noqa: BLE001 - the install already has its portrait
        logger.warning(f"Install portrait: could not file the render on {vault_zip.name}: {exc}")
        return False
    logger.info(f"Install portrait: render filed on the Vault costume {vault_zip.name}")
    return True


def _write_whole(target, data):
    """Write `target` so it is never seen half-written: a temp file in the same
    folder, then os.replace. A failure leaves no target and no temp behind."""
    fd, tmp = tempfile.mkstemp(prefix=f'.{target.name}.', suffix='.tmp', dir=target.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def keep_rendered_portraits(kept):
    """`keep_rendered_portrait` for each (vault_zip, png) a prepare_install_zip kept."""
    for vault_zip, png in kept or ():
        keep_rendered_portrait(vault_zip, png)
