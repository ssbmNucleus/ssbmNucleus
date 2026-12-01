"""upload/card_rows.py is a port of the website upload page's file reading
(meleeWebsite frontend/src/services/datDetect.js and clientUpload.js). These
check the port against the site's own detection cases and its portrait
matcher's rules. Synthetic DAT headers only."""
import base64
import io
import json
import struct
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from upload import card_rows

CASES = json.loads((Path(__file__).parent / 'card_rows_fixtures' / 'datDetect.cases.json')
                   .read_text(encoding='utf-8'))['cases']


def dat(*symbols, refs=0):
    """A synthetic DAT: header, a small data block, roots named `symbols`."""
    data_block = b'\0' * 16
    strings, offsets = b'', []
    for s in symbols:
        offsets.append(len(strings))
        strings += s.encode('ascii') + b'\0'
    roots = b''.join(struct.pack('>II', 0, off) for off in offsets)
    body = data_block + roots + b'\0' * (8 * refs) + strings
    header = struct.pack('>5I', 0x20 + len(body), len(data_block), 0, len(symbols), refs) + b'\0' * 12
    return header + body


def png(width, height):
    buf = io.BytesIO()
    Image.new('RGBA', (width, height), (200, 40, 40, 255)).save(buf, 'PNG')
    return buf.getvalue()


@pytest.mark.parametrize('case', CASES, ids=[c['name'] for c in CASES])
def test_detection_matches_the_sites_cases(case):
    found = card_rows.detect_dat(base64.b64decode(case['base64']), case['filename'])
    expected = case['expected']
    if expected is None:
        assert found is None
    else:
        assert {k: found[k] for k in expected} == expected
        assert found['is_data_mod'] is (not expected['is_costume'])


def test_a_stage_is_a_dat_with_a_map_head_root_but_not_a_stadium_form():
    stage = dat('map_head', 'grGroundParam')
    assert card_rows.is_stage_file(stage, 'Pack/GrNBa.dat')
    assert card_rows.is_stage_file(stage, 'Minecraft.dat')
    assert not card_rows.is_stage_file(stage, 'Minecraft/GrPs3.dat')
    assert not card_rows.is_stage_file(dat('PlyFox5KRe_Share_joint'), 'PlFxRe.dat')
    assert not card_rows.is_stage_file(b'not a dat', 'x.dat')


def test_pictures_are_classified_by_name_then_by_shape():
    kind = lambda path, data=b'': card_rows.classify_image(path, data)['type']  # noqa: E731
    assert kind('Pack/csp.png') == 'csp'
    assert kind('Pack/Fox_Red_portrait.png') == 'csp'
    assert kind('Pack/stc.png') == 'stock'
    assert kind('Pack/icon_red.png') == 'stock'
    assert kind('Pack/a.png', png(136, 188)) == 'csp'
    assert kind('Pack/b.png', png(24, 24)) == 'stock'
    assert kind('Pack/shot.png', png(640, 480)) is None
    assert card_rows.classify_image('csp_PlFxGr.png', b'') == {'type': 'csp', 'character': 'Fox', 'color': 'Green'}


def _entries(**files):
    return [{'path': path, 'data': data, 'owner': 0} for path, data in files.items()]


def test_matching_follows_the_upload_pages_four_rules():
    fox, falco = dat('PlyFox5KRe_Share_joint'), dat('PlyFalco5KBu_Share_joint')
    entries = [
        {'path': 'A/PlFxRe.dat', 'data': fox, 'owner': 0},
        {'path': 'A/PlFxRe_csp.png', 'data': b'', 'owner': 0},        # 1) same stem
        {'path': 'B/PlFcBu.dat', 'data': falco, 'owner': 0},
        {'path': 'B/csp.png', 'data': b'', 'owner': 0},               # 3) the one in its folder
        {'path': 'A/stock_PlFxRe.png', 'data': b'', 'owner': 0},      # 1) same stem
        {'path': 'C/stc.png', 'data': b'', 'owner': 0},               # 4) last DAT, last stock
    ]
    rows = {r['filename']: r for r in card_rows.card_rows(entries)}
    assert rows['A/PlFxRe.dat']['csp']['path'] == 'A/PlFxRe_csp.png'
    assert rows['A/PlFxRe.dat']['stock']['path'] == 'A/stock_PlFxRe.png'
    assert rows['B/PlFcBu.dat']['csp']['path'] == 'B/csp.png'
    assert rows['B/PlFcBu.dat']['stock']['path'] == 'C/stc.png'


def test_nana_takes_no_picture_and_popo_gets_the_only_one():
    entries = [
        {'path': 'IC/PlPpWh.dat', 'data': dat('PlyPopo5KWh_Share_joint'), 'owner': 0},
        {'path': 'IC/PlNnWh.dat', 'data': dat('PlyNana5KWh_Share_joint'), 'owner': 0},
        {'path': 'IC/csp.png', 'data': b'', 'owner': 0},
    ]
    rows = card_rows.card_rows(entries)
    assert [(r['character'], r['color'], bool(r['csp'])) for r in rows] == [
        ('Ice Climbers', 'White', True), ('Ice Climbers (Nana)', 'White', False)]


@pytest.mark.parametrize('picture, paired', [('A/Fox_csp.png', True), ('A/Fox_CSP.PNG', False)])
def test_an_upper_case_extension_stays_in_the_stem_as_on_the_site(picture, paired):
    # clientUpload.js stemOf removes the lower-case extension only, so the stem
    # of Fox_CSP.PNG keeps ".PNG" and does not match Fox.dat's.
    entries = [
        {'path': 'A/Fox.dat', 'data': dat('PlyFox5KRe_Share_joint'), 'owner': 0},
        {'path': 'A/Other.dat', 'data': dat('PlyFox5KGr_Share_joint'), 'owner': 0},
        {'path': picture, 'data': b'', 'owner': 0},
    ]
    rows = card_rows.card_rows(entries)
    assert bool(rows[0]['csp']) is paired and rows[1]['csp'] is None


def test_data_files_take_part_in_matching_but_get_no_row():
    entries = [
        {'path': 'PlFx.dat', 'data': dat('ftDataFox'), 'owner': 0},
        {'path': 'csp.png', 'data': b'', 'owner': 0},
    ]
    assert card_rows.card_rows(entries) == []


def _zip(**files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_reading_opens_the_local_zip_and_the_zips_in_it_and_no_deeper():
    deep = _zip(**{'PlFxGr.dat': dat('PlyFox5KGr_Share_joint')})
    inner = _zip(**{'PlFxBu.dat': dat('PlyFox5KBu_Share_joint'), 'Deep.zip': deep})
    outer = _zip(**{'PlFxRe.dat': dat('PlyFox5KRe_Share_joint'), 'Inner.zip': inner,
                    '__MACOSX/._PlFxRe.dat': b'junk', 'Old.lat': dat('PlyFox5KYe_Share_joint')})
    entries, archives = card_rows.read_local_files([('Outer.zip', outer), ('PlFxWh.lat', b'loose')])
    assert [e['path'] for e in entries] == [
        'PlFxWh.lat', 'Outer/PlFxRe.dat', 'Outer/Old.dat', 'Outer/Inner/PlFxBu.dat', 'Outer/Inner/Deep.zip']
    assert [(a['archive_path'], a['prefix']) for a in archives[0]] == [
        ('Outer.zip', 'Outer'), ('Outer/Inner.zip', 'Outer/Inner')]
    assert archives[0][1]['files'] == ['PlFxBu.dat', 'Deep.zip']
    assert [r['filename'] for r in card_rows.card_rows(entries)] == [
        'Outer/PlFxRe.dat', 'Outer/Old.dat', 'Outer/Inner/PlFxBu.dat']


def test_an_unreadable_zip_stays_a_file():
    entries, archives = card_rows.read_local_files([('Broken.zip', b'PK\x03\x04 not really')])
    assert [e['path'] for e in entries] == ['Broken.zip'] and archives == {}
