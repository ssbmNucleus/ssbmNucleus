"""
Tests for shared/rendering/stock_vibe.py -- Melee-style stock icons: the Nr pixel
art with the costume's main colour on the accent region Melee's own alts recolour.

Synthetic cases pin each step; the vanilla cases rebuild Melee's own alts from
the Nr icon and the alts' CSPs (Sheik's icons and CSPs are tracked, so those run
everywhere; the other characters need a full vanilla extraction).
"""
import io
import sys

import numpy as np
import pytest
from PIL import Image

from tests.paths import BACKEND

sys.path.insert(0, str(BACKEND))

from shared.rendering import stock_vibe as SV  # noqa: E402
from shared.rendering.stock_gen import (STYLE_RECOLOR, STYLE_RENDER,  # noqa: E402
                                        generate_stock)

VANILLA = BACKEND.parent / 'utility' / 'assets' / 'vanilla'
SHEIK = VANILLA / 'Sheik'
needs_sheik = pytest.mark.skipif(
    not all((SHEIK / c / f).exists() for c in ('PlSkNr', 'PlSkGr', 'PlSkRe')
            for f in ('stock.png', 'csp.png')),
    reason='vanilla Sheik icons/CSPs not present')


def _png(arr):
    buf = io.BytesIO()
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).save(buf, 'PNG')
    return buf.getvalue()


def _figure(h=120, w=80, top=10, extra_top=False, extra_bottom=False, color=(200, 120, 60)):
    """A render-like RGBA: a body rectangle, optionally a bump on the head or a
    prop down at the hands."""
    a = np.zeros((h, w, 4), np.float64)
    a[top:h - 5, 20:60] = (*color, 255)
    if extra_top:
        a[top:top + 25, 5:20] = (*color, 255)          # a hat brim / accessory
    if extra_bottom:
        a[h - 40:h - 20, 60:78] = (*color, 255)        # a gun at the hands
    return a


class TestAccentMask:
    def _icons(self):
        base = np.zeros((6, 6, 4), np.float64)
        base[:3, :, :] = (40, 80, 220, 255)       # top: blue "hair"
        base[3:, :, :] = (240, 200, 150, 255)     # bottom: skin
        alts = []
        for col in ((220, 40, 40), (40, 200, 60), (200, 40, 200)):
            a = base.copy()
            a[:3, :, :3] = col                    # alts recolour the hair only
            alts.append(a)
        return base, alts

    def test_moving_region_is_accent_fixed_region_is_not(self):
        base, alts = self._icons()
        mask = SV.accent_mask_from_icons(base, alts)
        assert mask[:3].all()
        assert not mask[3:].any()

    def test_no_alts_no_mask(self):
        base, _ = self._icons()
        assert SV.accent_mask_from_icons(base, []) is None


class TestTint:
    def test_only_masked_pixels_change_and_alpha_is_kept(self):
        base = np.zeros((4, 4, 4), np.float64)
        base[..., :3] = (40, 80, 220)
        base[..., 3] = 255
        base[0, 0, 3] = 0
        mask = np.zeros((4, 4), bool)
        mask[:2] = True
        out = SV.tint(base, mask, (30, 160, 40))
        assert np.array_equal(out[..., 3], base[..., 3])
        assert np.array_equal(out[2:], base[2:])
        h, s, v = SV.rgb_to_hsv(out[1, 1, :3][None, :])
        assert 90 <= h[0] <= 150                      # green now

    def test_shading_ramp_survives_a_black_target(self):
        base = np.zeros((1, 3, 4), np.float64)
        base[0, :, :3] = [(40, 80, 120), (80, 140, 200), (140, 190, 240)]
        base[..., 3] = 255
        out = SV.tint(base, np.ones((1, 3), bool), (5, 5, 5))
        vals = SV.rgb_to_hsv(out[0, :, :3])[2]
        assert vals[0] < vals[1] < vals[2]            # still a ramp, not one flat black


    def test_grey_region_takes_the_colour(self):
        """Luigi's white-slot cap under a Waluigi skin: grey has no saturation
        to scale, the region must still come out purple."""
        base = np.zeros((1, 3, 4), np.float64)
        base[0, :, :3] = [(200, 200, 205), (230, 230, 232), (250, 250, 250)]
        base[..., 3] = 255
        out = SV.tint(base, np.ones((1, 3), bool), (110, 40, 160))
        h, s, v = SV.rgb_to_hsv(out[0, :, :3])
        assert (s > 0.4).all() and ((h > 250) & (h < 300)).all()


class TestMainColor:
    def test_changed_family_wins(self):
        ref = _figure(color=(200, 200, 200))
        skin = ref.copy()
        skin[40:100, 20:60, :3] = (30, 160, 40)       # the outfit went green
        col, share = SV.main_color(ref, skin)
        h, s, v = SV.rgb_to_hsv(col[None, :])
        assert 90 <= h[0] <= 150 and share > 0.5

    def test_shadows_need_a_big_majority_to_win(self):
        ref = _figure(color=(200, 200, 200))
        skin = ref.copy()
        skin[40:80, 20:60, :3] = (10, 10, 12)         # dark: 40 rows
        skin[80:100, 20:60, :3] = (30, 160, 40)       # green: 20 rows, > 1/3 of dark
        col, _ = SV.main_color(ref, skin)
        assert SV.rgb_to_hsv(col[None, :])[1][0] > 0.4   # the green, not the black

    def test_unchanged_costume_has_no_colour(self):
        ref = _figure()
        col, share = SV.main_color(ref, ref.copy())
        assert col is None and share < SV.MIN_CHANGED


class TestSameShape:
    def test_identical(self):
        assert SV.same_shape(_figure(), _figure()) == pytest.approx(1.0)
        assert not SV.is_reshaped(_figure(), _figure())[0]

    def test_an_added_piece_is_not_a_reshape(self):
        """A hat or bow on the vanilla head (Melee's own Pikachu and Jigglypuff
        alts) leaves the head whole: keep the vanilla art."""
        reshaped, cover, _ = SV.is_reshaped(_figure(), _figure(extra_top=True))
        assert cover == pytest.approx(1.0) and not reshaped

    def test_a_missing_piece_is_a_reshape(self):
        """Luigi without his cap: the vanilla head is no longer filled."""
        skin = _figure()
        skin[10:30, 20:60, 3] = 0
        reshaped, cover, _ = SV.is_reshaped(_figure(), skin)
        assert reshaped and cover < SV.SAME_SHAPE_COVER

    def test_a_much_bigger_figure_is_a_reshape(self):
        skin = np.zeros((120, 80, 4))
        skin[5:115, 2:78] = (200, 120, 60, 255)
        assert SV.is_reshaped(_figure(), skin)[0]

    def test_a_prop_at_the_hands_is_not_the_head(self):
        """A gun missing from one render must not read as a reshaped skin."""
        assert SV.same_shape(_figure(), _figure(extra_bottom=True)) >= SV.SAME_SHAPE_IOU
        assert not SV.is_reshaped(_figure(), _figure(extra_bottom=True))[0]

    def test_sizes_are_matched(self):
        big = np.asarray(Image.fromarray(_figure().astype(np.uint8)).resize((160, 240), Image.NEAREST),
                         dtype=np.float64)
        assert SV.same_shape(big, _figure()) > 0.95


class TestSources:
    def test_sources_load_at_render_size(self):
        assert {'Mario', 'Roy'} <= set(SV.SOURCES)
        for name, src in SV.SOURCES.items():
            assert src.shape == (188, 136) and 40 <= src.sum() < 2000, name

    def test_box_and_erode(self):
        m = np.zeros((7, 7), bool)
        m[1:6, 1:6] = True
        assert SV._box(m.astype(float), 1)[3, 3] == 9
        assert SV._erode(m, 1).sum() == 9            # 5x5 -> 3x3

    def test_source_is_a_solid_patch_of_the_part_that_moves(self):
        """Learned from synthetic alts whose icon follows the top block: the
        source lands inside that block, off its edges."""
        def render(top_col):
            r = np.zeros((60, 40, 4))
            r[5:55, 5:35] = (200, 200, 200, 255)
            r[5:25, 5:35, :3] = top_col              # the part the icon follows
            r[35:55, 5:35, :3] = (top_col[2], top_col[0], top_col[1])  # a decoy
            return r

        def icon(col):
            ic = np.zeros((6, 6, 4))
            ic[...] = (240, 200, 150, 255)
            ic[:3, :, :3] = col
            return ic
        cols = [(200, 30, 30), (30, 60, 200), (30, 180, 40), (200, 190, 30)]
        model = SV.learn_palette_model([(icon(c), render(c)) for c in cols])
        ys, xs = np.where(model['source'])
        assert ys.min() >= 7 and ys.max() <= 22 and xs.min() >= 7 and xs.max() <= 32


@needs_sheik
class TestSheikAlts:
    """Rebuild Melee's own Sheik alts from Nr: the wrap must move toward the real
    alt icon, and the hair and eyes must not move at all."""

    # Not Bu: Melee's Bu wrap is barely off Nr's grey-blue, so the Nr icon is
    # already closer than any recolour and the comparison says nothing.
    @pytest.mark.parametrize('code', ['PlSkGr', 'PlSkRe'])
    def test_wrap_moves_toward_the_real_icon(self, code):
        base, mask = SV.accent_mask(SHEIK)
        icon, reason = SV.vibe_icon(SHEIK, SHEIK / 'PlSkNr' / 'csp.png', SHEIK / code / 'csp.png',
                                    require_same_shape=False)
        assert reason == 'vibe'
        official = SV.load_rgba(SHEIK / code / 'stock.png')
        err_vibe = np.abs(icon[mask][:, :3] - official[mask][:, :3]).mean()
        err_nr = np.abs(base[mask][:, :3] - official[mask][:, :3]).mean()
        assert err_vibe < err_nr
        assert np.array_equal(icon[~mask], base[~mask])      # identity pixels untouched

    def test_unchanged_skin_on_an_alt_slot_keeps_that_slots_icon(self):
        """The slot's own icon is the base (Pikachu's caps, Pichu's goggles):
        the vanilla Gr costume on the Gr slot comes back as Melee's Gr icon."""
        icon, reason = SV.vibe_icon(SHEIK, SHEIK / 'PlSkNr' / 'csp.png', SHEIK / 'PlSkNr' / 'csp.png',
                                    slot_icon=SHEIK / 'PlSkGr' / 'stock.png',
                                    slot_csp=SHEIK / 'PlSkGr' / 'csp.png')
        assert reason == 'vanilla-look'
        assert np.array_equal(icon, SV.load_rgba(SHEIK / 'PlSkGr' / 'stock.png'))

    def test_mask_is_the_wrap_not_the_hair(self):
        base, mask = SV.accent_mask(SHEIK)
        h, s, v = SV.rgb_to_hsv(base[..., :3])
        hair = (base[..., 3] > 0) & (h > 35) & (h < 60) & (s > 0.5) & (v > 0.6)   # golden hair
        assert hair.sum() > 30
        assert (mask & hair).sum() < 0.05 * hair.sum()


@needs_sheik
class TestGenerateStockRouting:
    def _ref(self):
        return lambda nr_dir: (nr_dir / 'csp.png').read_bytes()

    def _head(self, calls):
        csp = (SHEIK / 'PlSkNr' / 'csp.png').read_bytes()

        def provider():
            calls.append(1)
            return csp, {'x': 68.0, 'y': 40.0}
        return provider

    def test_same_shape_recolour_gets_the_vibe_icon(self):
        calls = []
        out = generate_stock(VANILLA, 'Sheik', 'PlSkNr',
                             modded_csp=(SHEIK / 'PlSkGr' / 'csp.png').read_bytes(),
                             head_shot_provider=self._head(calls),
                             reference_csp_provider=self._ref())
        assert out is not None and out[1] == 'vibe'
        assert calls == []                                   # no head render paid for
        assert Image.open(io.BytesIO(out[0])).size == (24, 24)

    def _reshaped(self):
        csp = SV.load_rgba(SHEIK / 'PlSkGr' / 'csp.png').copy()
        rows = np.where((csp[..., 3] > 128).any(1))[0]
        top = int(rows.min())
        csp[top:top + 30, :, 3] = 0                          # the vanilla head is gone
        return _png(csp)

    def test_reshaped_skin_gets_the_head_render(self):
        calls = []
        out = generate_stock(VANILLA, 'Sheik', 'PlSkNr', modded_csp=self._reshaped(),
                             head_shot_provider=self._head(calls),
                             reference_csp_provider=self._ref())
        assert out is not None and out[1] == 'csp-crop'
        assert calls == [1]

    def test_forced_recolour_keeps_pixel_art_even_when_reshaped(self):
        out = generate_stock(VANILLA, 'Sheik', 'PlSkNr', modded_csp=self._reshaped(),
                             reference_csp_provider=self._ref(), style=STYLE_RECOLOR)
        assert out is not None and out[1] == 'vibe'

    def test_forced_render_never_makes_the_vibe_icon(self):
        calls = []
        out = generate_stock(VANILLA, 'Sheik', 'PlSkNr',
                             modded_csp=(SHEIK / 'PlSkGr' / 'csp.png').read_bytes(),
                             head_shot_provider=self._head(calls),
                             reference_csp_provider=self._ref(), style=STYLE_RENDER)
        assert out is not None and out[1] == 'csp-crop'

    def test_alt_slot_is_rendered_and_used_as_the_base(self):
        asked = []

        def ref(d):
            asked.append(d.name)
            return (d / 'csp.png').read_bytes()
        out = generate_stock(VANILLA, 'Sheik', 'PlSkGr',
                             modded_csp=(SHEIK / 'PlSkNr' / 'csp.png').read_bytes(),
                             reference_csp_provider=ref)
        assert out is not None and out[1] == 'vibe'
        assert set(asked) == {'PlSkNr', 'PlSkGr'}
        got = np.asarray(Image.open(io.BytesIO(out[0])).convert('RGBA'), dtype=np.float64)
        assert np.array_equal(got, SV.load_rgba(SHEIK / 'PlSkGr' / 'stock.png'))

    def test_failing_reference_falls_back(self):
        def broken(_nr_dir):
            raise RuntimeError('renderer missing')
        out = generate_stock(VANILLA, 'Sheik', 'PlSkNr',
                             modded_csp=(SHEIK / 'PlSkGr' / 'csp.png').read_bytes(),
                             reference_csp_provider=broken)
        assert out is None or out[1] != 'vibe'
