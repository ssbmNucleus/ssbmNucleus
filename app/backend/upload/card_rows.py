"""Website file rows (cards) for the files added from disk on the Upload page.

The website makes a card only from a `files` row, and both Nucleus Unlocked's
Mods menu and the site's search are built from cards. The site's own upload
page (meleeWebsite `frontend/src/services/clientUpload.js`) makes those rows in
the browser: it opens the zip, opens the zips inside it, reads each DAT's root
symbols (`services/datDetect.js`) and pairs portraits and stock icons with the
costumes by name (`classifyImage`, `matchImagesToDats`). This module is a port
of that reading, so a zip or DAT added as a local file gets the rows the upload
page makes for the same files. The DAT reading is the same port as the site's
card repair script (`scripts/card_index_backfill.py`); the detection cases both
must pass are in `tests/backend/card_rows_fixtures/datDetect.cases.json`.

The local files are read together, the way the upload page reads one zip that
holds them: a loose file sits at the top (`PlFxRe.dat`), a zip's entries under
its name (`Pack.zip` entry `PlFxRe.dat` is `Pack/PlFxRe.dat`), and a zip inside
it one level further (`Pack/Inner/PlFxRe.dat`). That is the shape of the
post's own `files.zip`, which holds each local file exactly as it was added.

Stages: `datDetect.js` knows fighter symbols only, so the upload page makes no
stage row by itself. Its **Add Card > Stage** and its Pokemon Stadium rule send
`stage_dat` with no character, color or symbol, and the cover screenshot as
the preview. Here every DAT with a `map_head` root (all stage files have one)
gets that row, except Stadium's transformation forms GrPs1-4, which the site
never cards (they ride along with the base stage's download).
"""

import io
import re
import struct
import zipfile

DAT_EXTS = ('.dat', '.usd')
IMAGE_EXTS = ('.png', '.jpg', '.jpeg', '.webp', '.gif')
# The upload page's limits for one upload's extracted files.
MAX_EXTRACTED_FILES = 5000
MAX_EXTRACTED_BYTES = 2 * 1024 ** 3
# How many rounds of zips are opened: the zips the person added, then the zips
# inside those. Deeper zips stay files inside them, with no rows.
OPEN_ROUNDS = 2

_JUNK = re.compile(r'(^|/)(__MACOSX|\.DS_Store)')
_STADIUM_FORM = re.compile(r'grps[1-4]\.(?:dat|usd)')


def ext_of(name):
    """clientUpload.js ext(): the last extension, lower case, or ''."""
    m = re.search(r'\.[^./\\]+$', name or '')
    return m.group(0).lower() if m else ''


def safe_path(name):
    """clientUpload.js validateUploadName, the presign function's own rule."""
    return (bool(name) and len(name) <= 512 and not name.startswith('/') and '\\' not in name
            and '..' not in name and not any(ord(c) < 32 or ord(c) == 127 for c in name)
            and all(p not in ('', '.') for p in name.split('/')))


# --------------------------------------------------------------------------
# DAT detection: a line-for-line port of datDetect.js (detectDat), the same as
# the site's scripts/card_index_backfill.py.

CHARACTER_MAP = {
    'ftDataCaptain': 'Captain Falcon', 'ftDataDonkey': 'Donkey Kong', 'ftDataFox': 'Fox',
    'ftDataGame': 'Mr. Game & Watch', 'ftDataKirby': 'Kirby', 'ftDataKoopa': 'Bowser',
    'ftDataLink': 'Link', 'ftDataLuigi': 'Luigi', 'ftDataMario': 'Mario',
    'ftDataMars': 'Marth', 'ftDataMewtwo': 'Mewtwo', 'ftDataNess': 'Ness',
    'ftDataPeach': 'Peach', 'ftDataPichu': 'Pichu', 'ftDataPikachu': 'Pikachu',
    'ftDataPurin': 'Jigglypuff', 'ftDataSamus': 'Samus', 'ftDataSeak': 'Sheik',
    'ftDataYoshi': 'Yoshi', 'ftDataZelda': 'Zelda', 'ftDataPopo': 'Ice Climbers',
    'ftDataNana': 'Ice Climbers (Nana)', 'ftDataBoy': 'Young Link',
    'ftDataGirl': 'Young Link (Girl)', 'ftDataGanon': 'Ganondorf', 'ftDataEmblem': 'Roy',
    'ftDataFalco': 'Falco', 'ftDataMarioD': 'Dr. Mario', 'ftDataDrmario': 'Dr. Mario',
    'PlyCaptain': 'Captain Falcon', 'PlyDonkey': 'Donkey Kong', 'PlyFox': 'Fox',
    'PlyGame': 'Mr. Game & Watch', 'PlyKirby': 'Kirby', 'PlyKoopa': 'Bowser',
    'PlyLink': 'Link', 'PlyLuigi': 'Luigi', 'PlyMario': 'Mario', 'PlyMars': 'Marth',
    'PlyMewtwo': 'Mewtwo', 'PlyNess': 'Ness', 'PlyPeach': 'Peach', 'PlyPichu': 'Pichu',
    'PlyPikachu': 'Pikachu', 'PlyPurin': 'Jigglypuff', 'PlySamus': 'Samus',
    'PlySeak': 'Sheik', 'PlyYoshi': 'Yoshi', 'PlyZelda': 'Zelda',
    'PlyPopo': 'Ice Climbers', 'PlyNana': 'Ice Climbers (Nana)', 'PlyBoy': 'Young Link',
    'PlyGanon': 'Ganondorf', 'PlyEmblem': 'Roy', 'PlyFalco': 'Falco',
    'PlyMarioD': 'Dr. Mario', 'PlyClink': 'Young Link', 'PlyDrmario': 'Dr. Mario',
}
COLOR_MAP = {
    'Nr': 'Default', 'Bu': 'Blue', 'Re': 'Red', 'Gr': 'Green', 'Ye': 'Yellow',
    'Bk': 'Black', 'Wh': 'White', 'Pi': 'Pink', 'Or': 'Orange', 'La': 'Lavender',
    'Aq': 'Aqua', 'Gy': 'Grey',
}


def read_root_symbols(data):
    """The DAT header's root-node symbol strings, or None for a non-DAT."""
    if len(data) < 0x20:
        return None
    data_size, reloc_count, root_count, ref_count = struct.unpack_from('>4I', data, 4)
    root_start = 0x20 + data_size + reloc_count * 4
    # The string table follows BOTH the root and the reference node tables.
    string_start = root_start + (root_count + ref_count) * 8
    if root_count > 10000 or string_start > len(data):
        return None
    symbols = []
    for i in range(root_count):
        off = root_start + i * 8
        if off + 8 > len(data):
            break
        addr = string_start + struct.unpack_from('>I', data, off + 4)[0]
        if addr >= len(data):
            continue
        end = data.find(b'\0', addr)
        raw = data[addr:end if end != -1 else len(data)]
        text = ''.join(chr(c) for c in raw if 0x20 <= c < 0x7f)
        if text:
            symbols.append(text)
    return symbols


def _color(symbols, filename):
    for symbol in symbols:
        if symbol.startswith('Pl'):
            m = re.search(r'Ply?([A-Z][a-z])([A-Z][a-z])', symbol)
            if m and m.group(2) in COLOR_MAP:
                return COLOR_MAP[m.group(2)]
            m = re.search(r'Ply[A-Za-z]+5K([A-Z][a-z])', symbol)
            if m and m.group(1) in COLOR_MAP:
                return COLOR_MAP[m.group(1)]
            if re.search(r'Ply[A-Za-z]+5K_Share_joint', symbol):
                return 'Default'
    # file name fallback, e.g. "pichu nr.dat"
    lower = (filename or '').lower()
    for code, color in COLOR_MAP.items():
        c = code.lower()
        if ' ' + c in lower or c + '.' in lower:
            return color
    return None


def _is_costume(symbols):
    for symbol in symbols:
        if not symbol.startswith('Ply'):
            if re.search(r'Pl[A-Z][a-z][A-Z][a-z]', symbol):
                return True
            continue
        if 'ACTION' in symbol or 'Action' in symbol:
            continue
        if re.search(r'Ply[A-Za-z]+5K', symbol) or re.search(r'Pl[A-Z][a-z][A-Z][a-z]', symbol):
            return True
    return False


def detect_dat(data, filename):
    """datDetect.js detectDat: {character, color, symbol, is_costume,
    is_data_mod, is_ice_climbers_nana}, or None when no fighter is found."""
    try:
        symbols = read_root_symbols(data)
    except struct.error:
        return None
    if not symbols:
        return None
    character = symbol = None
    for s in symbols:
        for key, name in CHARACTER_MAP.items():
            if key in s:
                character, symbol = name, s
                break
        if character:
            break
    if not character:
        return None
    is_costume = _is_costume(symbols)
    base = (filename or '').split('/')[-1]
    return {'character': character, 'color': _color(symbols, filename), 'symbol': symbol,
            'is_costume': is_costume, 'is_data_mod': not is_costume,
            'is_ice_climbers_nana': character.startswith('Ice Climbers') and 'PlNn' in base}


def is_stage_file(data, filename):
    """A stage's DAT (a `map_head` root), not one of Stadium's GrPs1-4 forms."""
    if _STADIUM_FORM.fullmatch((filename or '').split('/')[-1].lower()):
        return False
    try:
        symbols = read_root_symbols(data)
    except struct.error:
        return False
    return bool(symbols) and 'map_head' in symbols


# --------------------------------------------------------------------------
# Portraits and stock icons: clientUpload.js classifyImage, parseCharColorFromName
# and matchImagesToDats.

CSP_ASPECT = 136 / 188
COLOR_WORDS = {
    'default': 'Default', 'neutral': 'Default', 'blue': 'Blue', 'red': 'Red',
    'green': 'Green', 'yellow': 'Yellow', 'black': 'Black', 'white': 'White',
    'pink': 'Pink', 'orange': 'Orange', 'lavender': 'Lavender', 'aqua': 'Aqua',
    'grey': 'Grey', 'gray': 'Grey',
}
NAME_CODES = {
    'ca': 'Captain Falcon', 'dk': 'Donkey Kong', 'fx': 'Fox', 'gw': 'Mr. Game & Watch',
    'kb': 'Kirby', 'kp': 'Bowser', 'lk': 'Link', 'lg': 'Luigi', 'mr': 'Mario',
    'ms': 'Marth', 'mt': 'Mewtwo', 'ns': 'Ness', 'pe': 'Peach', 'pc': 'Pichu',
    'pk': 'Pikachu', 'pr': 'Jigglypuff', 'ss': 'Samus', 'sk': 'Sheik', 'ys': 'Yoshi',
    'zd': 'Zelda', 'pp': 'Ice Climbers', 'nn': 'Ice Climbers (Nana)',
    'cl': 'Young Link', 'gn': 'Ganondorf', 'fe': 'Roy', 'fc': 'Falco', 'dr': 'Dr. Mario',
}
NAME_COLOR_CODES = {
    'nr': 'Default', 'bu': 'Blue', 're': 'Red', 'gr': 'Green', 'ye': 'Yellow',
    'bk': 'Black', 'wh': 'White', 'pi': 'Pink', 'or': 'Orange', 'la': 'Lavender',
    'aq': 'Aqua', 'gy': 'Grey',
}
_PICTURE_WORDS = re.compile(r'(^|[_\-. ])(csp|portrait|stock|stc|icon)([_\-. ]|$)')


def _char_color_from_name(name):
    base = name.split('/')[-1].lower().replace(ext_of(name), '', 1)
    m = re.search(r'pl([a-z]{2})([a-z]{2})', base)
    if m and m.group(1) in NAME_CODES and m.group(2) in NAME_COLOR_CODES:
        return NAME_CODES[m.group(1)], NAME_COLOR_CODES[m.group(2)]
    color = None
    for word in re.split(r'[_\-. ]+', base):
        if word in COLOR_WORDS:
            color = COLOR_WORDS[word]
    return None, color


def _image_size(data):
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as image:
            return image.size
    except Exception:  # noqa: BLE001 — undecodable, as a browser that cannot show it
        return None


def classify_image(path, data):
    """{'type': 'csp' | 'stock' | None, 'character', 'color'} for one picture."""
    base = path.split('/')[-1].lower()
    character, color = _char_color_from_name(path)
    kind = None
    if re.search(r'(^|[_\-. ])(csp|portrait)([_\-. ]|\.)', base) or base.startswith('csp'):
        kind = 'csp'
    elif (re.search(r'(^|[_\-. ])(stock|stc|icon)([_\-. ]|\.)', base)
          or base.startswith('stock') or base.startswith('stc')):
        kind = 'stock'
    else:
        size = _image_size(data)
        if size and size[1]:
            ratio = size[0] / size[1]
            if abs(ratio - 1) < 0.05 and size[0] <= 64:
                kind = 'stock'
            elif abs(ratio - CSP_ASPECT) < 0.05:
                kind = 'csp'
    return {'type': kind, 'character': character, 'color': color}


def _stem(name):
    # As the upload page: removes the lower-case extension, so 'CSP.PNG' keeps it.
    return name.split('/')[-1].replace(ext_of(name), '', 1)


def _dir(name):
    i = name.rfind('/')
    return '' if i == -1 else name[:i]


def _norm(stem):
    return re.sub(r'[_\-. ]+', '', _PICTURE_WORDS.sub(r'\1\3', stem.lower()))


def match_images(dats, images):
    """matchImagesToDats: give each DAT entry a 'csp' and 'stock' entry (or None).

    `dats` are entries with a detected fighter (data files too: they take part,
    as on the site), `images` the pictures with their `kind`, both in upload
    order. Ice Climbers' Nana files take no picture."""
    for dat in dats:
        dat.setdefault('csp', None)
        dat.setdefault('stock', None)
    used = set()

    def take(dat, slot, image):
        dat[slot] = image
        used.add(id(image))

    for slot in ('csp', 'stock'):
        pool = [img for img in images if img['kind']['type'] == slot]
        free = lambda: [img for img in pool if id(img) not in used]  # noqa: E731
        eligible = [d for d in dats if not d['detect']['is_ice_climbers_nana']]

        # 1) the picture's stem, less its csp/stock words, is the DAT's stem
        for dat in [d for d in eligible if not d[slot]]:
            want = _norm(_stem(dat['path']))
            hit = next((img for img in free() if _norm(_stem(img['path'])) == want), None)
            if hit:
                take(dat, slot, hit)
        # 2) the picture's name says the DAT's fighter and color
        for dat in [d for d in eligible if not d[slot]]:
            hit = next((img for img in free()
                        if img['kind']['character'] and img['kind']['character'] == dat['detect']['character']
                        and img['kind']['color'] and img['kind']['color'] == dat['detect']['color']), None)
            if hit:
                take(dat, slot, hit)
        # 3) one DAT and one picture of this kind in a folder
        by_dir = {}
        for dat in eligible:
            by_dir.setdefault(_dir(dat['path']), []).append(dat)
        for folder, folder_dats in by_dir.items():
            if len(folder_dats) != 1 or folder_dats[0][slot]:
                continue
            here = [img for img in free() if _dir(img['path']) == folder]
            if len(here) == 1:
                take(folder_dats[0], slot, here[0])
        # 4) one DAT and one picture of this kind in the whole upload
        unslotted = [d for d in eligible if not d[slot]]
        left = free()
        if len(unslotted) == 1 and len(left) == 1:
            take(unslotted[0], slot, left[0])


# --------------------------------------------------------------------------
# Opening the local files

def _entry_name(info):
    """The entry's name as JSZip decodes it: UTF-8 when flagged, else the
    Info-ZIP Unicode Path field, else the raw bytes read as UTF-8."""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        raw = info.filename.encode('cp437')
    except UnicodeEncodeError:
        return info.filename
    extra, i = info.extra or b'', 0
    while i + 4 <= len(extra):
        tag, size = struct.unpack_from('<HH', extra, i)
        if tag == 0x7075 and size >= 5 and extra[i + 4] == 1:
            if struct.unpack_from('<I', extra, i + 5)[0] == zipfile.crc32(raw) & 0xFFFFFFFF:
                return extra[i + 9:i + 4 + size].decode('utf-8', 'replace')
        i += 4 + size
    return raw.decode('utf-8', 'replace')


def _extract(data, budget):
    """[(name, bytes)] of a zip's files as the upload page extracts them, or None
    when the zip can't be read the way it reads zips or would pass its limits."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        infos = [i for i in archive.infolist() if not i.is_dir()]
        if any(i.flag_bits & 0x1 for i in infos):
            return None  # encrypted: the upload page refuses these
        out = []
        files, size = budget['files'], budget['bytes']
        for info in infos:
            name = _entry_name(info).replace('\\', '/')
            if _JUNK.search(name):
                continue
            files += 1
            size += info.file_size
            if files > MAX_EXTRACTED_FILES or size > MAX_EXTRACTED_BYTES:
                return None
            out.append((name, archive.read(info)))
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError, EOFError,
            ValueError, struct.error):
        return None
    budget['files'], budget['bytes'] = files, size
    return out


def read_local_files(files):
    """Read the local files the way the upload page reads one zip holding them.

    `files` is [(name, bytes)] in the Upload page's order; each name is the
    one the file has in the post's files.zip. Returns (entries, archives):

      entries   [{path, data, owner}] in the upload page's order, `owner` the
                index of the local file the entry comes from;
      archives  {owner: [zip_structure records]} for each local zip that
                opened, its own record first, then the zips inside it.
    """
    budget = {'files': 0, 'bytes': 0}
    entries = [{'path': name, 'data': data, 'owner': i, 'top': True}
               for i, (name, data) in enumerate(files)]
    archives = {}
    tried = set()
    for _ in range(OPEN_ROUNDS):
        to_open = [e for e in entries if ext_of(e['path']) == '.zip' and id(e) not in tried]
        if not to_open:
            break
        for archive in to_open:
            tried.add(id(archive))
            extracted = _extract(archive['data'], budget)
            if extracted is None:
                continue  # stays a file, as it is today
            stem = archive['path'][:-4]
            entries.remove(archive)
            names = []
            for name, body in extracted:
                entries.append({'path': f'{stem}/{name}', 'data': body, 'owner': archive['owner'], 'top': False})
                names.append(name)
            archives.setdefault(archive['owner'], []).append({
                'archive_name': archive['path'].split('/')[-1],
                'archive_path': archive['path'],
                'prefix': stem,
                'files': names,
            })

    # .lat/.rat are stored as .dat; a loose one keeps its name (files.zip
    # holds the person's files as they added them), so it gets no row.
    seen, kept = set(), []
    for e in entries:
        if not e['top'] and re.search(r'\.(lat|rat)$', e['path'], re.IGNORECASE):
            e['path'] = e['path'][:-4] + '.dat'
        # Unreadable or unsafe paths stay inside the zip only; the first of two
        # entries at one path wins (the site refuses such zips outright).
        if not safe_path(e['path']) or e['path'] in seen:
            continue
        seen.add(e['path'])
        kept.append(e)
    return kept, archives


def card_rows(entries):
    """The rows the upload page makes for these entries, in upload order.

    Each row is {filename, file_type, character, color, symbol, slippi_safe,
    csp, stock} where csp/stock are the matched picture entries (or None);
    the caller turns those into URLs."""
    dats, images = [], []
    for e in entries:
        ext = ext_of(e['path'])
        if ext in DAT_EXTS:
            e['detect'] = detect_dat(e['data'], e['path'])
            if e['detect']:
                dats.append(e)
        elif ext in IMAGE_EXTS:
            e['kind'] = classify_image(e['path'], e['data'])
            images.append(e)
    match_images(dats, images)

    rows = []
    for e in entries:
        if ext_of(e['path']) not in DAT_EXTS:
            continue
        found = e.get('detect')
        if found and not found['is_data_mod']:
            rows.append({'filename': e['path'], 'file_type': 'character_dat',
                         'character': found['character'], 'color': found['color'],
                         'symbol': found['symbol'], 'slippi_safe': None,
                         'csp': e.get('csp'), 'stock': e.get('stock')})
        elif not found and is_stage_file(e['data'], e['path']):
            rows.append({'filename': e['path'], 'file_type': 'stage_dat',
                         'character': None, 'color': None, 'symbol': None, 'slippi_safe': None,
                         'csp': None, 'stock': None})
    return rows
