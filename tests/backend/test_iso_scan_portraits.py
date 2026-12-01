"""Real ISO file tables, synthetic costume and CSS archives, and the import route."""
import struct
import zipfile
from contextlib import nullcontext
from pathlib import Path

import pytest
from PIL import Image

from core import jobs
from vault.importing import iso_known_hashes, iso_scanner, iso_slot_art
from vault.routes import iso_scan


def _dat(symbol, data, root=0, pointers=()):
    reloc = b''.join(struct.pack('>I', offset) for offset in pointers)
    tables = reloc + struct.pack('>II', root, 0) + symbol.encode() + b'\0'
    return struct.pack('>8I', 32 + len(data) + len(tables), len(data), len(pointers), 1, 0, 0, 0, 0) + data + tables


def _css(mex, frames):
    # One CI8 bitmap, several palettes. Costume frames 2 and 42 share the
    # bitmap but have different palettes, like a Color Smash export.
    data = bytearray(0x800)
    pointers = []

    def put(offset, value, pointer=False):
        struct.pack_into('>I', data, offset, value)
        if pointer:
            pointers.append(offset)

    if mex:
        symbol = 'mexSelectChr'
        put(0x0C, 0x100, True)
        put(0x10, 40)
    else:
        symbol = 'MnSelectChrDataTable'
        put(0x98, 0xA0, True)
        for joint in range(6):
            put(0xA0 + joint * 0x0C + 4, 0xA0 + (joint + 1) * 0x0C, True)
        put(0xA0 + 6 * 0x0C + 8, 0x100, True)

    put(0x108, 0x120, True)   # MatAnim -> TexAnim
    put(0x128, 0x140, True)   # TexAnim -> AObj
    put(0x12C, 0x1A0, True)   # Image pointer array
    put(0x130, 0x1A4, True)   # Palette pointer array
    struct.pack_into('>HH', data, 0x134, 1, 2)
    put(0x148, 0x150, True)   # AObj -> image index track
    put(0x150, 0x170, True)   # image index track -> palette index track
    for desc, buf, kind in [(0x150, 0x200, 1), (0x170, 0x240, 10)]:
        keys = [(0, 255 if kind == 1 else 0), *frames]
        track = bytearray([((len(keys) - 1) << 4) | 1])
        for (frame, palette), (next_frame, _) in zip(keys, keys[1:] + [(keys[-1][0] + 1, 0)]):
            track.extend([palette if kind == 10 or frame == 0 else 0, next_frame - frame])
        put(desc + 4, len(track))
        data[desc + 12:desc + 14] = bytes([kind, 0x80])
        put(desc + 16, buf, True)
        data[buf:buf + len(track)] = track

    put(0x1A0, 0x1C0, True)
    put(0x1A4, 0x1D4, True)
    put(0x1A8, 0x1E4, True)
    put(0x1C0, 0x300, True)
    struct.pack_into('>HHI', data, 0x1C4, 32, 32, 9)  # CI8
    for offset, color in [(0x1D4, 0xFC00), (0x1E4, 0x801F)]:
        colors = 0x700 + (offset - 0x1D4)
        put(offset, colors, True)
        put(offset + 4, 2)  # RGB5A3
        struct.pack_into('>H', data, offset + 0x0C, 2)
        struct.pack_into('>HH', data, colors, 0, color)
    data[0x400:0x600] = b'\1' * 0x200  # opaque stripe, transparent margins
    return _dat(symbol, data, pointers=pointers)


def _retail_dol(names):
    data = bytearray(0x3000)
    base = 0x803C0000
    struct.pack_into('>I', data, 0x00, 0x100)
    struct.pack_into('>I', data, 0x48, base)
    struct.pack_into('>I', data, 0x90, len(data) - 0x100)
    data[0x100 + 0x0EC4 + 8] = len(names)  # Fox is internal fighter 1
    struct.pack_into('>I', data, 0x100 + 0x2360 + 4, base + 0x2440)
    for index, name in enumerate(names):
        offset = 0x2500 + index * 32
        struct.pack_into('>I', data, 0x100 + 0x2440 + index * 12, base + offset)
        text = name.encode() + b'\0'
        data[0x100 + offset:0x100 + offset + len(text)] = text
    return data


def _disc(path, files, dol=b''):
    # File entries start at 0x8000. The DOL is read from the system area.
    image = bytearray(0x8000)
    image[:6] = b'GALE01'
    image[0x2800:0x2800 + len(dol)] = dol
    fst = bytearray(struct.pack('>III', 0x01000000, 0, len(files) + 1))
    names = bytearray()
    for name, data in files.items():
        fst.extend(struct.pack('>III', len(names), len(image), len(data)))
        names.extend(name.encode() + b'\0')
        image.extend(data)
    fst.extend(names)
    image[0x6000:0x6000 + len(fst)] = fst
    struct.pack_into('>III', image, 0x420, 0x2800, 0x6000, len(fst))
    path.write_bytes(image)
    return path


def make_disc(directory, mex):
    one = 'PlFxNrMod.dat' if mex else 'PlFxGr.dat'
    two = 'PlFxNrMod_001.dat' if mex else 'PlFxNr.dat'
    orphan = 'PlFxNr.lat'
    files = {
        one: _dat('PlyFox5K_Share_joint', b'first'),
        two: _dat('PlyFox5K_Share_joint', b'second'),
        orphan: _dat('PlyFox5K_Share_joint', b'no portrait'),
        'PlFxNr_002.dat': _dat('PlyFox5K_Share_joint', b'first'),
    }
    table_names = [one, two, 'PlFxOr.dat']
    if mex:
        files.update({'MxDt.dat': b'Synthetic m-ex table', 'mexSelectChr.dat': _css(True, [(2, 0), (42, 1), (82, 0)])})
        dol = b''
    else:
        files['MnSlChr.usd'] = _css(False, [(2, 0), (32, 1), (62, 0)])
        dol = _retail_dol(table_names)
    iso = _disc(directory / ('m-ex.iso' if mex else 'legacy.iso'), files, dol)
    mxdt = {
        # m-ex exports leave every CSS icon's csp_lookup_index at 0.
        'fighter_count': 33, 'icons': [{'external_char_id': 2, 'csp_lookup_index': 0}],
        'fighter_costumes': [{'internal_id': 1, 'costumes': [
            {'costume_id': slot, 'file_name': name} for slot, name in enumerate(table_names)
        ]}],
    }
    return iso, mxdt, {one: (255, 0, 0, 255), two: (0, 0, 255, 255), orphan: None}


@pytest.mark.parametrize('mex', [False, True], ids=['legacy-MnSlChr', 'mex-added-costumes'])
def test_scan_imports_the_same_skins_and_portraits_it_offers(mex, vault, monkeypatch, tmp_path):
    iso, info, expected = make_disc(tmp_path, mex)
    monkeypatch.setattr(iso_slot_art, '_run_mex_css_info', lambda *_: info)

    record = _scan_fixture_disc(monkeypatch, tmp_path, iso)
    assert record['status'] == 'done', record['error']
    result = record['result']
    assert result['total_new'] == 3
    assert result['stats']['dupes'] == 1
    assert result['stats']['preview_failed'] == 1
    assert {skin['source_filename'] for skin in result['characters']['Fox']} == expected.keys()
    for skin in result['characters']['Fox']:
        if expected[skin['source_filename']] is None:
            assert skin['csp_url'] is None
    for candidate in iso_scanner.scan_candidates(record):
        color = expected[candidate.source_filename]
        if color:
            with Image.open(candidate.csp_path) as image:
                assert image.getpixel((16, 16)) == color
        else:
            assert candidate.csp_path is None

    keys = [skin['key'] for skin in result['characters']['Fox']]
    response = vault.client(iso_scan, 'iso_scan_bp').post(
        f"/api/mex/iso-scan/{record['id']}/import", json={'keys': keys})
    assert response.get_json() == {'success': True, 'total_selected': 3, 'imported': 3, 'errors': []}
    saved = vault.read()['characters']['Fox']['skins']
    for candidate in iso_scanner.scan_candidates(record):
        skin = next(skin for skin in saved if skin['dat_hash'] == candidate.dat_hash)
        with zipfile.ZipFile(vault.storage / 'Fox' / skin['filename']) as archive:
            if candidate.csp_path:
                with open(candidate.csp_path, 'rb') as preview:
                    assert archive.read('csp.png') == preview.read()
            else:
                assert 'csp.png' not in archive.namelist()


def test_mex_portraits_sit_in_the_fighters_external_id_column():
    # The tables of an app m-ex export of the 1.02 disc: stride 33, every
    # icon's csp_lookup_index 0. Reading that index as the column gave every
    # costume C. Falcon's portrait.
    info = {'fighter_count': 33,
            'icons': [{'external_char_id': ext, 'csp_lookup_index': 0} for ext in range(26)],
            'fighter_costumes': [
                {'internal_id': 1, 'costumes': [{'costume_id': 4, 'file_name': 'PlFxNrMod.dat'},
                                                {'costume_id': 5, 'file_name': 'PlFxNrMod_001.dat'}]},
                {'internal_id': 18, 'costumes': [{'costume_id': 1, 'file_name': 'PlMsNrMod_001.dat'},
                                                 {'costume_id': 5, 'file_name': 'PlMsNrMod.dat'}]}]}
    assert dict(iso_slot_art._mex_csp_frames(info, 33)) == {
        'PlFxNrMod.dat': 134, 'PlFxNrMod_001.dat': 167, 'PlMsNrMod_001.dat': 42, 'PlMsNrMod.dat': 174}


def test_region_named_costume_uses_its_usd_portrait(vault, monkeypatch, tmp_path):
    # Retail and m-ex name Red Falcon 'PlCaRe.'; the US game loads PlCaRe.usd.
    iso = _disc(tmp_path / 'region.iso', {
        'PlFxGr.usd': _dat('PlyFox5K_Share_joint', b'region costume'),
        'MnSlChr.usd': _css(False, [(2, 0), (32, 1)]),
    }, _retail_dol(['PlFxNr.dat', 'PlFxGr.']))
    record = _scan_fixture_disc(monkeypatch, tmp_path, iso)
    assert record['status'] == 'done', record['error']
    [candidate] = iso_scanner.scan_candidates(record)
    assert candidate.source_filename == 'PlFxGr.usd'
    with Image.open(candidate.csp_path) as image:
        assert image.getpixel((16, 16)) == (0, 0, 255, 255)


def test_vanilla_english_red_falcon_is_not_a_new_skin(monkeypatch, tmp_path):
    # The scan reads PlCaRe.usd; first-run setup keeps only PlCaRe.dat.
    monkeypatch.setattr(iso_known_hashes, 'VANILLA_ASSETS_DIR', tmp_path)
    assert '113cdede0c03337439617be559af817c' in iso_known_hashes._load_vanilla_hashes()


def _scan_fixture_disc(monkeypatch, tmp_path, iso, vanilla_hashes=(), render=None):
    # The Vault hash reader and the importer bind STORAGE_PATH when first
    # imported. Once another test file has loaded them, they read and write
    # the real app/storage. Point both at the vault fixture's storage.
    from core import config
    from vault.importing.unified import characters
    for module in (iso_known_hashes, characters):
        monkeypatch.setattr(module, 'STORAGE_PATH', config.STORAGE_PATH)
    monkeypatch.setattr(jobs, '_root_override', tmp_path / 'jobs')
    monkeypatch.setattr(jobs, '_jobs', {})
    monkeypatch.setattr(iso_scanner, 'SCAN_WORK_ROOT', tmp_path / 'scan')
    monkeypatch.setattr(iso_scanner, '_load_vanilla_hashes', lambda: set(vanilla_hashes))
    monkeypatch.setattr(iso_scanner, '_slippi_fixed_hash', lambda _: None)
    monkeypatch.setattr(iso_scanner, 'active_pool', lambda **_: nullcontext())
    monkeypatch.setattr(iso_scanner, 'staggered_launch', nullcontext)
    monkeypatch.setattr(iso_scanner, 'generate_csp', render or (lambda *_, **__: None))
    return jobs.run_inline(iso_scanner.SCAN_KIND, lambda job: iso_scanner.run_scan(job, [str(iso)]))


RED, BLUE, GREEN = (255, 0, 0, 255), (0, 0, 255, 255), (0, 255, 0, 255)


def _stripe(size, color):
    # The synthetic CSS portrait's shape at any size: a full-width band over
    # the middle half, transparent above and below.
    image = Image.new('RGBA', (size, size))
    image.paste(color, (0, size // 4, size, 3 * size // 4))
    return image


def _render(dat_path, **_):
    # Stands in for HSDRawViewer: a render is a green band.
    path = Path(dat_path).with_suffix('.render.png')
    _stripe(32, GREEN).save(path)
    return str(path)


def _tiles(record):
    tiles = {}
    for candidate in iso_scanner.scan_candidates(record):
        with Image.open(candidate.csp_path) as image:
            tiles[candidate.source_filename] = image.getpixel((16, 16))
    return tiles


def _mex_disc(path, costumes, frames, modded=None):
    # costumes: {internal fighter id: [costume file names in costume-id order]}.
    # Only the modded ones are put on the disc (all of them by default).
    names = modded or [name for files in costumes.values() for name in files]
    iso = _disc(path, {
        **{name: _dat(f'Ply{_SYMBOL[name[2:4]]}5K_Share_joint', name.encode()) for name in names},
        'MxDt.dat': b'Synthetic m-ex table',
        'mexSelectChr.dat': _css(True, frames),
    })
    info = {'fighter_count': 33, 'fighter_costumes': [
        {'internal_id': fighter, 'costumes': [
            {'costume_id': slot, 'file_name': name} for slot, name in enumerate(files)]}
        for fighter, files in costumes.items()]}
    return iso, info


_SYMBOL = {'Fx': 'Fox', 'Mr': 'Mario', 'Ms': 'Mars', 'Sk': 'Seak'}


def _vanilla_portraits(monkeypatch, tmp_path, data=(), bundled=()):
    # The scan's vanilla portraits: the data root's, then the art bundled
    # with the app. Each entry is (character, costume stem, image).
    data_root = tmp_path / 'data-root' / 'vanilla'
    app = tmp_path / 'app'
    for root, portraits in [(data_root, data), (app / 'utility' / 'assets' / 'vanilla', bundled)]:
        for character, stem, image in portraits:
            (root / character / stem).mkdir(parents=True)
            image.save(root / character / stem / 'csp.png')
    monkeypatch.setattr(iso_slot_art, 'VANILLA_ASSETS_DIR', data_root)
    monkeypatch.setattr(iso_slot_art, 'RESOURCES_DIR', app, raising=False)


def test_shrunk_mex_portrait_still_counts_as_vanilla(vault, monkeypatch, tmp_path):
    # An m-ex export can shrink every portrait (0.90x at 136 costumes). Here
    # the disc art is 32 px and the vanilla art 36 px. Fox Orange is modded
    # but kept its vanilla portrait, so it gets a render like on an
    # older-style disc. Fox Green's portrait is a recolor and is kept. Fox's
    # default slot is a full-size vanilla match, as before.
    _vanilla_portraits(monkeypatch, tmp_path, data=[
        ('Fox', stem, _stripe(size, RED)) for stem, size in [('PlFxNr', 32), ('PlFxOr', 36), ('PlFxGr', 36)]])
    # stride 40, Fox's column 2: costumes 0, 1, 2 sit at frames 2, 42, 82
    iso, info = _mex_disc(tmp_path / 'shrunk.iso', {1: ['PlFxNr.dat', 'PlFxOr.dat', 'PlFxGr.dat']},
                          [(2, 0), (42, 0), (82, 1)])
    monkeypatch.setattr(iso_slot_art, '_run_mex_css_info', lambda *_: info)

    record = _scan_fixture_disc(monkeypatch, tmp_path, iso, render=_render)
    assert record['status'] == 'done', record['error']
    assert _tiles(record) == {'PlFxNr.dat': GREEN, 'PlFxOr.dat': GREEN, 'PlFxGr.dat': BLUE}


def test_mex_costume_without_a_portrait_is_rendered(vault, monkeypatch, tmp_path):
    # m-ex keys a costume with no portrait of its own at texture 0, Mario's
    # first portrait. The added Fox costume is rendered; Mario keeps his own.
    _vanilla_portraits(monkeypatch, tmp_path)
    # stride 40: Mario's costume 0 at frame 8, Fox's costume 1 at frame 42
    iso, info = _mex_disc(tmp_path / 'no-portrait.iso',
                          {0: ['PlMrNr.dat'], 1: ['PlFxNr.dat', 'PlFxNrMod.dat']},
                          [(8, 0), (42, 0)], modded=['PlMrNr.dat', 'PlFxNrMod.dat'])
    monkeypatch.setattr(iso_slot_art, '_run_mex_css_info', lambda *_: info)

    record = _scan_fixture_disc(monkeypatch, tmp_path, iso, render=_render)
    assert record['status'] == 'done', record['error']
    assert _tiles(record) == {'PlMrNr.dat': RED, 'PlFxNrMod.dat': GREEN}


def test_replaced_mex_slot_that_kept_its_vanilla_portrait_is_rendered(vault, monkeypatch, tmp_path):
    # The app's Replace renames the file in an m-ex slot. Marth's Red slot
    # holds PlMsNrMod_002.dat, and its art is still the vanilla Red portrait,
    # shrunk as an m-ex export does: it gets a render. Marth's Green slot holds
    # PlMsNrMod_001.dat with new art that matches a vanilla Fox portrait but
    # none of Marth's: it is kept.
    _vanilla_portraits(monkeypatch, tmp_path, data=[
        ('Marth', 'PlMsNr', _stripe(36, (90, 90, 90, 255))),
        ('Marth', 'PlMsRe', _stripe(36, RED)),
        ('Fox', 'PlFxNr', _stripe(36, BLUE)),
    ])
    # stride 40, Marth's column 9: costumes 1 and 2 sit at frames 49 and 89
    iso, info = _mex_disc(tmp_path / 'replaced.iso',
                          {18: ['PlMsNr.dat', 'PlMsNrMod_002.dat', 'PlMsNrMod_001.dat']},
                          [(49, 0), (89, 1)], modded=['PlMsNrMod_002.dat', 'PlMsNrMod_001.dat'])
    monkeypatch.setattr(iso_slot_art, '_run_mex_css_info', lambda *_: info)

    record = _scan_fixture_disc(monkeypatch, tmp_path, iso, render=_render)
    assert record['status'] == 'done', record['error']
    assert _tiles(record) == {'PlMsNrMod_002.dat': GREEN, 'PlMsNrMod_001.dat': BLUE}


def test_vanilla_sheik_portraits_come_from_the_apps_own_art(vault, monkeypatch, tmp_path):
    # The disc has no Sheik portraits. The app ships them, and a fresh data
    # root has none. A modded Sheik whose slot kept the vanilla Red portrait
    # gets a render; the one with new art keeps it.
    _vanilla_portraits(monkeypatch, tmp_path, bundled=[
        ('Sheik', 'PlSkNr', _stripe(32, (90, 90, 90, 255))),
        ('Sheik', 'PlSkRe', _stripe(32, RED)),
    ])
    # stride 40, Sheik's column 19: costumes 1 and 2 sit at frames 59 and 99
    iso, info = _mex_disc(tmp_path / 'sheik.iso', {7: ['PlSkNr.dat', 'PlSkRe.dat', 'PlSkBu.dat']},
                          [(59, 0), (99, 1)], modded=['PlSkRe.dat', 'PlSkBu.dat'])
    monkeypatch.setattr(iso_slot_art, '_run_mex_css_info', lambda *_: info)

    record = _scan_fixture_disc(monkeypatch, tmp_path, iso, render=_render)
    assert record['status'] == 'done', record['error']
    assert _tiles(record) == {'PlSkRe.dat': GREEN, 'PlSkBu.dat': BLUE}


def _nudged(image, pixels, by):
    # The scan sees only the difference between the disc art and a vanilla
    # portrait, so these stand-ins change the vanilla portrait instead of the
    # disc's flat synthetic art: `by` comes off the red of each pixel.
    image = image.copy()
    for xy in pixels:
        red, green, blue, alpha = image.getpixel(xy)
        image.putpixel(xy, (red - by, green, blue, alpha))
    return image


# Inside the 32 px band (rows 8-23). Like the app's stored copy of Marth Red:
# a few pixels off by up to 42.
_STORED_COPY = [(3, 9), (17, 15), (28, 22)]
# Like m-ex's own Sheik art against the app's bundled art: a quarter of the
# pixels off by up to 56, in a fine pattern.
_MEX_SHEIK = [(x, y) for x in range(0, 32, 2) for y in range(8, 24, 2)]
# New art: a strongly recoloured 4x4 patch, 3% of the band.
_PATCH = [(x, y) for x in range(12, 16) for y in range(12, 16)]


@pytest.mark.parametrize('change, by, tile', [(_STORED_COPY, 42, GREEN), (_PATCH, 255, RED)],
                         ids=['stored-copy-is-rendered', 'new-art-keeps-its-art'])
def test_full_size_mex_slot_is_matched_like_a_shrunk_one(change, by, tile, vault, monkeypatch, tmp_path):
    # Below about 136 costumes an m-ex export keeps every portrait full size.
    # Marth's replaced Red slot shows the app's slightly changed copy of the
    # vanilla Red portrait: it gets a render. Art that differs by a recoloured
    # patch is new and is kept.
    _vanilla_portraits(monkeypatch, tmp_path, data=[
        ('Marth', 'PlMsNr', _stripe(32, (90, 90, 90, 255))),
        ('Marth', 'PlMsRe', _nudged(_stripe(32, RED), change, by)),
    ])
    # stride 40, Marth's column 9: costumes 1 and 2 sit at frames 49 and 89
    iso, info = _mex_disc(tmp_path / 'full-size.iso',
                          {18: ['PlMsNr.dat', 'PlMsNrMod_002.dat', 'PlMsNrMod_001.dat']},
                          [(49, 0), (89, 1)], modded=['PlMsNrMod_002.dat', 'PlMsNrMod_001.dat'])
    monkeypatch.setattr(iso_slot_art, '_run_mex_css_info', lambda *_: info)

    record = _scan_fixture_disc(monkeypatch, tmp_path, iso, render=_render)
    assert record['status'] == 'done', record['error']
    assert _tiles(record) == {'PlMsNrMod_002.dat': tile, 'PlMsNrMod_001.dat': BLUE}


def test_full_size_mex_sheik_art_counts_as_vanilla(vault, monkeypatch, tmp_path):
    # m-ex's own vanilla Sheik portraits are not the app's bundled ones. The
    # replaced Red slot that kept m-ex's Red portrait gets a render.
    _vanilla_portraits(monkeypatch, tmp_path, bundled=[
        ('Sheik', 'PlSkNr', _stripe(32, (90, 90, 90, 255))),
        ('Sheik', 'PlSkRe', _nudged(_stripe(32, RED), _MEX_SHEIK, 56)),
    ])
    # stride 40, Sheik's column 19: costumes 1 and 2 sit at frames 59 and 99
    iso, info = _mex_disc(tmp_path / 'sheik-full-size.iso',
                          {7: ['PlSkNr.dat', 'PlSkNrMod_001.dat', 'PlSkBu.dat']},
                          [(59, 0), (99, 1)], modded=['PlSkNrMod_001.dat', 'PlSkBu.dat'])
    monkeypatch.setattr(iso_slot_art, '_run_mex_css_info', lambda *_: info)

    record = _scan_fixture_disc(monkeypatch, tmp_path, iso, render=_render)
    assert record['status'] == 'done', record['error']
    assert _tiles(record) == {'PlSkNrMod_001.dat': GREEN, 'PlSkBu.dat': BLUE}


def test_older_style_disc_keeps_the_exact_portrait_rule(monkeypatch, tmp_path):
    _vanilla_portraits(monkeypatch, tmp_path, data=[
        ('Marth', 'PlMsRe', _nudged(_stripe(32, RED), _STORED_COPY, 42))])
    art = _stripe(32, RED)
    assert iso_slot_art._csp_is_vanilla(art, 'PlMsNrMod_002.dat', 18)
    assert not iso_slot_art._csp_is_vanilla(art, 'PlMsRe.dat')


def test_climbers_share_popos_portrait_slot():
    # Nana has no portrait of her own. A texture she shares with Popo is the
    # climbers' own; one she shares with Mario is borrowed, like the added
    # Fox costume's.
    slots = [(0, 0, 'PlMrNr.dat', 8), (10, 0, 'PlPpNr.dat', 14), (11, 0, 'PlNnNr.dat', 32),
             (11, 1, 'PlNnYe.dat', 65), (1, 4, 'PlFxNrMod.dat', 134)]
    texture_keys = {8: 0, 14: 7, 32: 7, 65: 0, 134: 0}
    assert iso_slot_art._borrowed_csp_frames(slots, texture_keys) == {65, 134}


def test_nana_replacement_uses_its_popo_and_counts_as_one_skin(vault, monkeypatch, tmp_path):
    from hashlib import md5

    popo = _dat('PlyPopo5K_Share_joint', b'vanilla Popo')
    iso = _disc(tmp_path / 'climbers.iso', {
        'PlPpNr.dat': popo,
        'PlNnNr.dat': _dat('PlyNana5K_Share_joint', b'modded Nana'),
        'PlPpRe.lat': _dat('PlyPopo5K_Share_joint', b'unpaired Popo'),
    })
    record = _scan_fixture_disc(monkeypatch, tmp_path, iso, [md5(popo).hexdigest()])
    assert record['status'] == 'done', record['error']
    assert record['result']['total_new'] == 1
    assert record['result']['stats']['unpaired'] == 1
    [candidate] = iso_scanner.scan_candidates(record)
    assert candidate.source_filename == 'PlPpNr.dat'
    assert candidate.paired_costume_code == 'PlNnNr'

    response = vault.client(iso_scan, 'iso_scan_bp').post(
        f"/api/mex/iso-scan/{record['id']}/import", json={'keys': [candidate.key]})
    assert response.get_json() == {'success': True, 'total_selected': 1, 'imported': 1, 'errors': []}
    saved = vault.read()['characters']['Ice Climbers']['skins']
    assert len(saved) == 2
    assert {s.get('paired_popo_id') or s.get('paired_nana_id') for s in saved} == {s['id'] for s in saved}
