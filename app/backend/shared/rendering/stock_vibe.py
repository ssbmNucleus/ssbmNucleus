"""stock_vibe.py -- a skin's stock icon in Melee's own style: the vanilla pixel art,
with the costume's main colour on the part of the icon that Melee's alts recolour.

Melee's alt icons do not copy the costume's colours pixel for pixel. Red Falco's
head is unchanged in game, yet his icon has red feathers; Fox's alts only change
his collar; Peach's alts change her hair to the dress colour. Each icon has an
ACCENT region that carries the costume's colour, and everything else (face,
beak, eyes, fur, skin) stays exactly as drawn. So a skin's icon is:

  accent region  the regions of the Nr icon that move across Melee's own alt
                 icons for that character (measured from the shipped icons, so
                 no hand-made masks)
  main colour    the largest visible colour family that CHANGED between our
                 render of the vanilla Nr costume and our render of the skin
                 (same pose, same camera, pixel-aligned); shadow pixels only win
                 when the costume really is mostly dark. For a few characters
                 whose icons follow a smaller part (Mario's cap, Roy's hair) the
                 colour is read at a learned spot instead (SOURCES).
  tint           accent pixels take the main hue; their saturation and value
                 keep their ratio to the region's mean, which moves toward the
                 target, so the art's shading ramp survives a black or neon pick

This only makes sense while the skin is still the vanilla shape. `is_reshaped`
compares the head silhouettes: a skin that no longer fills the vanilla head (no
cap, a model import) gets the rendered-head icon instead. An added piece (a hat,
a bow) leaves the head whole and keeps the vanilla art.

Checked against all 94 vanilla alts of 25 characters (rebuild each alt as a skin
on the Nr slot, score against Melee's own icon): closer than the previous
generator on 65, mean error 58.9 -> 46.6; 73 community skins from the
site judged by eye (scratch stock-modded). Known gaps: icons that show an
accessory (Pikachu's hats, Jigglypuff's bows) or that Melee tints whole (Dr.
Mario, Zelda's hair).
"""
from __future__ import annotations

import colorsys
import io
import logging
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)

# A region of the Nr icon is accent when its pixels move this far, on the
# median over the character's alts (weighted-HSV distance, see color_move).
ACCENT_MOVE = 0.35
# Jigglypuff's alts recolour her body in only two of four (Bu/Re keep it pink and
# add an accessory the Nr icon does not show), so the median under-reads it.
ACCENT_MOVE_BY_CHARACTER = {'Jigglypuff': 0.22}

# Silhouette of the skin's render vs the vanilla Nr render, over the top
# HEAD_SHARE of the vanilla figure -- the part a stock icon shows. The whole body
# is the wrong place to look: Fox rendered without his blaster (no reference
# bank) is 0.93 IoU overall but 1.00 here. Measured on every vanilla alt: the
# skin covers >= 0.997 of the vanilla head (hats and bows included, IoU down to
# 0.70). Community skins: a capless Luigi 0.76, a pumpkin-head Ness 0.80; a
# Peach without her crown 0.93 is still Peach.
HEAD_SHARE = 0.35
SAME_SHAPE_COVER = 0.90
SAME_SHAPE_MIN_IOU = 0.6
SAME_SHAPE_IOU = 0.95    # kept for callers of same_shape()

# The main colour: the dark family (shadows) only wins over the best lit family
# when it has this many times more pixels.
DARK_BIAS = 3.0
# Below this share of changed pixels the skin is the vanilla look (or only an
# accessory changed): there is no colour to carry.
MIN_CHANGED = 0.10

# Tint: icons are drawn brighter than a shaded render (K); the region's mean
# saturation/value move this far toward the target; value never drops below
# V_FLOOR, or a black pick erases the shading ramp.
K_BRIGHT = 1.35
S_MIX = 0.85
V_MIX = 0.6
V_FLOOR = 0.22
GREY_BASE = 0.12       # region mean saturation below which the base counts as grey

DARK, MID, LIGHT = 100, 101, 102


def rgb_to_hsv(rgb):
    """rgb 0-255 (...,3) -> h (0-360), s (0-1), v (0-1)."""
    rgb = np.asarray(rgb, dtype=np.float64) / 255.0
    mx, mn = rgb.max(-1), rgb.min(-1)
    diff = mx - mn
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    h = np.zeros_like(mx)
    mask = diff > 0
    rmax = mask & (mx == r)
    gmax = mask & (mx == g) & ~rmax
    bmax = mask & ~rmax & ~gmax
    with np.errstate(divide='ignore', invalid='ignore'):
        h[rmax] = ((g - b)[rmax] / diff[rmax]) % 6
        h[gmax] = ((b - r)[gmax] / diff[gmax]) + 2
        h[bmax] = ((r - g)[bmax] / diff[bmax]) + 4
    s = np.where(mx > 0, diff / np.where(mx > 0, mx, 1), 0)
    return h * 60.0, s, mx


def color_move(a, b):
    """Per-pixel colour distance (...,3 rgb each): hue counts by how saturated
    both colours are, so greys don't get a hue distance."""
    ah, as_, av = rgb_to_hsv(a)
    bh, bs, bv = rgb_to_hsv(b)
    dh = np.abs(ah - bh)
    dh = np.minimum(dh, 360.0 - dh) / 360.0
    return np.sqrt((dh * np.minimum(as_, bs) * 4) ** 2 + ((as_ - bs) * 2) ** 2 + (av - bv) ** 2)


def color_family(rgb):
    """Coarse colour family: 12 hue bins of 30 degrees, or dark / mid / light grey."""
    h, s, v = rgb_to_hsv(rgb)
    fam = np.where(s < 0.2, np.where(v < 0.3, DARK, np.where(v < 0.7, MID, LIGHT)),
                   np.round(h / 30.0).astype(int) % 12)
    return np.where(v < 0.15, DARK, fam)


def _icon_family(rgb):
    """The icon's own regions: two greys (dark / light), hue bins otherwise."""
    h, s, v = rgb_to_hsv(rgb)
    fam = np.where(s < 0.2, np.where(v < 0.35, DARK, LIGHT), np.round(h / 30.0).astype(int) % 12)
    return np.where(v < 0.18, DARK, fam)


def icon_regions(rgba):
    """Label the icon's opaque pixels into 4-connected same-family regions."""
    op = rgba[..., 3] > 0
    fam = _icon_family(rgba[..., :3])
    lab = -np.ones(op.shape, int)
    n = 0
    H, W = op.shape
    for y in range(H):
        for x in range(W):
            if not op[y, x] or lab[y, x] >= 0:
                continue
            stack = [(y, x)]
            lab[y, x] = n
            while stack:
                cy, cx = stack.pop()
                for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                    if 0 <= ny < H and 0 <= nx < W and op[ny, nx] and lab[ny, nx] < 0 \
                            and fam[ny, nx] == fam[cy, cx]:
                        lab[ny, nx] = n
                        stack.append((ny, nx))
            n += 1
    return lab, n


def load_rgba(source):
    if isinstance(source, np.ndarray):
        return source.astype(np.float64)
    if isinstance(source, (bytes, bytearray)):
        img = Image.open(io.BytesIO(source))
    else:
        img = Image.open(source)
    return np.asarray(img.convert('RGBA'), dtype=np.float64)


def accent_mask_from_icons(base, alts, threshold=ACCENT_MOVE):
    """Accent mask over `base` (the Nr icon) from Melee's alt icons of the same
    character: whole regions whose pixels move, on the median over the alts."""
    if not alts:
        return None
    op = base[..., 3] > 0
    moved = np.median(np.stack([color_move(base[..., :3], a[..., :3]) for a in alts]), 0)
    lab, n = icon_regions(base)
    mask = np.zeros_like(op)
    for r in range(n):
        sel = lab == r
        if moved[sel].mean() > threshold:
            mask |= sel
    return mask if mask.any() else None


@lru_cache(maxsize=64)
def _accent_mask_cached(character_dir: str, threshold: float):
    d = Path(character_dir)
    nr = next((p for p in d.iterdir() if p.is_dir() and p.name.endswith('Nr')), None)
    if nr is None or not (nr / 'stock.png').exists():
        return None, None
    base = load_rgba(nr / 'stock.png')
    alts = []
    for p in sorted(d.iterdir()):
        icon = p / 'stock.png'
        if p.is_dir() and p != nr and icon.exists():
            a = load_rgba(icon)
            if a.shape == base.shape:
                alts.append(a)
    return base, accent_mask_from_icons(base, alts, threshold)


def accent_mask(character_dir, character=None):
    """(Nr icon, accent mask) for a vanilla character folder; mask None when the
    character has no alt icons to learn from."""
    threshold = ACCENT_MOVE_BY_CHARACTER.get(character or Path(character_dir).name, ACCENT_MOVE)
    return _accent_mask_cached(str(character_dir), threshold)


def head_overlap(ref_rgba, csp_rgba):
    """(cover, iou) of two renders' silhouettes over the head area (the top
    HEAD_SHARE of the vanilla figure), the reference resized to the skin's size.
    cover: share of the vanilla head the skin still fills."""
    ref = _match_size(ref_rgba, csp_rgba)
    a, b = ref[..., 3] > 128, csp_rgba[..., 3] > 128
    rows = np.where(a.any(1))[0]
    if len(rows):
        top = int(rows.min())
        end = top + max(1, int((rows.max() - top) * HEAD_SHARE))
        a, b = a[top:end], b[top:end]
    inter, union, na = (a & b).sum(), (a | b).sum(), a.sum()
    return (float(inter / na) if na else 0.0), (float(inter / union) if union else 0.0)


def same_shape(ref_rgba, csp_rgba):
    """Silhouette IoU over the head area (see head_overlap)."""
    return head_overlap(ref_rgba, csp_rgba)[1]


def is_reshaped(ref_rgba, csp_rgba):
    """Is the skin's head a different shape from vanilla? Added pieces (a hat, a
    bow: Melee's own Pikachu and Jigglypuff alts) leave the vanilla head whole
    and are not a reshape; a missing piece (Luigi without his cap: cover 0.76)
    or a much bigger figure (IoU under SAME_SHAPE_MIN_IOU) is; a lost crown is not. -> (bool, cover, iou)"""
    cover, iou = head_overlap(ref_rgba, csp_rgba)
    return (cover < SAME_SHAPE_COVER or iou < SAME_SHAPE_MIN_IOU), cover, iou


def _match_size(ref_rgba, csp_rgba):
    if ref_rgba.shape == csp_rgba.shape:
        return ref_rgba
    h, w = csp_rgba.shape[:2]
    img = Image.fromarray(np.clip(ref_rgba, 0, 255).astype(np.uint8)).resize((w, h), Image.LANCZOS)
    return np.asarray(img, dtype=np.float64)


def _median_color(rgb):
    h, s, v = rgb_to_hsv(rgb)
    hr = np.deg2rad(h)
    mh = np.degrees(np.arctan2(np.median(np.sin(hr)), np.median(np.cos(hr)))) % 360
    r, g, b = colorsys.hsv_to_rgb(mh / 360.0, float(np.median(s)), float(np.median(v)))
    return np.array([r, g, b]) * 255.0


def main_color(ref_rgba, csp_rgba):
    """The costume's main colour: (rgb, changed share) or (None, share).

    Pixels opaque in both renders that changed colour, grouped by family; the
    biggest family wins, except that the dark family (mostly shading, which
    changes whenever the clothes do) must beat the best lit family DARK_BIAS
    times over."""
    ref = _match_size(ref_rgba, csp_rgba)
    op = (ref[..., 3] > 200) & (csp_rgba[..., 3] > 200)
    if op.sum() < 500:
        return None, 0.0
    src, dst = ref[op][:, :3], csp_rgba[op][:, :3]
    changed = color_move(src, dst) > 0.28
    share = float(changed.mean())
    if share < MIN_CHANGED:
        return None, share
    d = dst[changed]
    fam = color_family(d)
    vals, cnt = np.unique(fam, return_counts=True)
    best = vals[np.argmax(cnt)]
    lit = vals != DARK
    if lit.any():
        lit_best = vals[lit][np.argmax(cnt[lit])]
        if cnt[vals == lit_best][0] * DARK_BIAS >= cnt.max():
            best = lit_best
    return _median_color(d[fam == best]), share


def tint(base, mask, target, s_mix=None, v_mix=None, k_bright=None):
    """Repaint `mask` pixels of the icon toward `target` rgb, keeping the ramp."""
    s_mix = S_MIX if s_mix is None else s_mix
    v_mix = V_MIX if v_mix is None else v_mix
    k_bright = K_BRIGHT if k_bright is None else k_bright
    h, s, v = rgb_to_hsv(base[..., :3])
    th, ts, tv = (float(x[0]) for x in rgb_to_hsv(np.asarray(target, float)[None, :]))
    sm = max(float(s[mask].mean()), 1e-3)
    vm = max(float(v[mask].mean()), 1e-3)
    s_to = sm + s_mix * (ts - sm)
    v_to = max(vm + v_mix * (min(tv * k_bright, 1.0) - vm), V_FLOOR)
    # a grey region (Luigi's white cap) has no saturation to scale: paint it flat
    ns = np.full_like(s, s_to) if sm < GREY_BASE else np.clip(s * s_to / sm, 0, 1)
    nv = np.clip(v * v_to / vm, 0, 1)
    out = base.copy()
    for y, x in zip(*np.where(mask)):
        r, g, b = colorsys.hsv_to_rgb(th / 360.0, ns[y, x], nv[y, x])
        out[y, x, :3] = (r * 255.0, g * 255.0, b * 255.0)
    return out


def vibe_icon(character_dir, ref_csp, modded_csp, character=None, require_same_shape=True,
              slot_icon=None, slot_csp=None):
    """The skin's icon in Melee's style. -> (rgba array | None, reason).

    ref_csp is our render of the vanilla Nr costume. slot_icon/slot_csp, when
    given, are the vanilla icon and our render of the slot the skin replaces
    (Pikachu's cap slot, Pichu's goggles): a skin that keeps that slot's shape
    starts from that slot's icon, so its cap or goggles stay. Otherwise the Nr
    icon is the base. The colour is read against Nr either way.

    reason: 'vibe', 'vanilla-look' (nothing changed: the base icon), 'reshaped'
    (silhouette differs: the caller should render a head), or why it could not
    run ('no-alts', 'no-color')."""
    nr_base, mask = accent_mask(character_dir, character)
    if nr_base is None or mask is None:
        return None, 'no-alts'
    csp = load_rgba(modded_csp)
    nr_ref = load_rgba(ref_csp)
    bases = []
    if slot_icon is not None and slot_csp is not None:
        sb = load_rgba(slot_icon)
        if sb.shape == nr_base.shape:
            bases.append((sb, load_rgba(slot_csp)))
    bases.append((nr_base, nr_ref))
    for base, ref in bases:
        reshaped, cover, iou = is_reshaped(ref, csp)
        if not reshaped:
            break
    else:
        if require_same_shape:
            logger.info(f"stock_vibe: head cover {cover:.3f}, IoU {iou:.3f} -> reshaped skin")
            return None, 'reshaped'
    # the colour is always measured against vanilla Nr: against the slot it
    # would be what differs from that alt (an aqua Yoshi on the Aq slot would
    # read as its pink spots), not the costume's colour
    color, share = main_color(nr_ref, csp)
    src = SOURCES.get(character or Path(character_dir).name)
    if color is not None and src is not None:
        picked = source_color({'source': src}, csp)
        if picked is not None:
            color = picked
    if color is None:
        if share < MIN_CHANGED:
            return base.copy(), 'vanilla-look'
        return None, 'no-color'
    logger.info(f"stock_vibe: main colour {tuple(int(c) for c in color)} "
                f"({share:.0%} of the costume changed, IoU {iou:.3f})")
    return tint(base, mask, color), 'vibe'


# --------------------------------------------------------------------------- #
# per-character palette model, learned from Melee's own alts (offline: it     #
# produced SOURCES; the app does not run it)                                  #
# --------------------------------------------------------------------------- #
FOLLOW_MOVE = 0.12       # a region whose icon colour moves less across alts keeps its pixels
SOURCE_SHARE = 0.02      # share of the body the costume colour is read from
SOURCE_MIN_PX = 40
V_WEIGHT_SOURCE = 0.35   # renders are shaded: brightness counts less when matching
SOURCE_ERODE = 2         # px trimmed off the silhouette and every edge
SOURCE_BOX = 2           # half-size of the box the match distance is averaged over


def _box(a, r):
    """Sum over a (2r+1)^2 box, zero outside."""
    p = np.pad(a, r)
    c = p.cumsum(0).cumsum(1)
    c = np.pad(c, ((1, 0), (1, 0)))
    n = 2 * r + 1
    return c[n:, n:] - c[:-n, n:] - c[n:, :-n] + c[:-n, :-n]


def _erode(mask, r):
    return _box(mask.astype(float), r) >= (2 * r + 1) ** 2 - 0.5


def _region_colors(icon, lab, n):
    out = np.zeros((n, 3))
    for r in range(n):
        out[r] = _median_color(icon[lab == r][:, :3])
    return out


def _hsv1(rgb):
    h, s, v = rgb_to_hsv(np.asarray(rgb, float)[None, :])
    return float(h[0]), float(s[0]), float(v[0])


def _source_distance(render_px, color):
    """How well render pixels (N,3) match an icon colour: hue and saturation
    count fully, brightness less (renders are shaded, icons are drawn)."""
    h, s, v = rgb_to_hsv(render_px)
    ch, cs, cv = _hsv1(color)
    dh = np.abs(h - ch)
    dh = np.minimum(dh, 360.0 - dh) / 360.0
    return np.sqrt((dh * np.minimum(s, cs) * 4) ** 2 + ((s - cs) * 2) ** 2
                   + (V_WEIGHT_SOURCE * (v - cv)) ** 2)


def learn_palette_model(costumes, head_share=None):
    """costumes: [(icon_rgba, render_rgba)], Nr first, then alts (same character,
    renders pixel-aligned). -> model dict, or None when there is nothing to learn.
    head_share: only read the source from the top share of the figure."""
    if len(costumes) < 3:
        return None
    base = costumes[0][0]
    lab, n = icon_regions(base)
    Y = np.stack([_region_colors(ic, lab, n) for ic, _ in costumes])      # K,n,3
    size = np.bincount(lab[lab >= 0].ravel(), minlength=n)
    move = np.array([np.mean([float(color_move(Y[k, r][None, :], Y[0, r][None, :])[0])
                              for k in range(1, len(costumes))]) for r in range(n)])
    big = size >= 8
    if not big.any() or move[big].max() < FOLLOW_MOVE:
        return None
    anchor = int(np.argmax(np.where(big, move, -1)))

    renders = [_match_size(r, costumes[0][1]) for _, r in costumes]
    common = np.ones(renders[0].shape[:2], bool)
    for r in renders:
        common &= r[..., 3] > 200
    if head_share:
        rows = np.where(common.any(1))[0]
        if len(rows):
            end = int(rows.min()) + max(1, int((rows.max() - rows.min()) * head_share))
            common[end:] = False
    # only solid pixels: edges and emblem outlines are anti-aliased mixes
    common = _erode(common, SOURCE_ERODE)
    if common.sum() < 500:
        return None
    # distance smoothed over a box, so a solid patch of the part wins over
    # scattered pixels that happen to match
    full = np.zeros(common.shape)
    for k, r in enumerate(renders):
        full += _source_distance(r[..., :3].reshape(-1, 3), Y[k, anchor]).reshape(common.shape)
    full /= len(renders)
    full = _box(np.where(common, full, 0.0), SOURCE_BOX) / np.maximum(_box(common.astype(float), SOURCE_BOX), 1e-6)
    dist = full[common]
    take = max(SOURCE_MIN_PX, int(common.sum() * SOURCE_SHARE))
    order = np.argsort(dist)[:take]
    src = np.zeros_like(common)
    src[tuple(a[order] for a in np.where(common))] = True
    S = np.stack([_median_color(r[src][:, :3]) for r in renders])           # K,3

    follow = {}
    sh, ss, sv = rgb_to_hsv(S)
    for r in range(n):
        if move[r] < FOLLOW_MOVE:
            continue
        yh, ys, yv = rgb_to_hsv(Y[:, r])
        w = np.minimum(ys, ss) + 1e-3
        d = np.deg2rad(yh - sh)
        off = float(np.degrees(np.arctan2((w * np.sin(d)).sum(), (w * np.cos(d)).sum())))
        s_ratio = float(np.median(ys / np.maximum(ss, 0.08)))
        v_ratio = float(np.median(yv / np.maximum(sv, 0.05)))
        follow[r] = (off, s_ratio, v_ratio)
    return {'lab': lab, 'follow': follow, 'source': src, 'anchor': anchor}


def source_color(model, skin_render):
    """The skin's colour at the model's learned source location, or None."""
    src = model['source']
    skin = skin_render
    if skin.shape[:2] != src.shape:
        img = Image.fromarray(np.clip(skin, 0, 255).astype(np.uint8)).resize(src.shape[::-1], Image.LANCZOS)
        skin = np.asarray(img, dtype=np.float64)
    sel = src & (skin[..., 3] > 200)
    if sel.sum() < 10:
        return None
    return _median_color(skin[sel][:, :3])


# --------------------------------------------------------------------------- #
# where to read the skin's colour, per character                               #
# --------------------------------------------------------------------------- #
# Some characters' icons follow a part that is not the costume's biggest colour:
# Mario's icon follows his cap, not the overalls; Roy's his hair and cape, not
# the armour. stock_sources.py holds, for those characters, the render pixels
# whose colour best predicted Melee's own alt icons: learned once from the
# vanilla alts with learn_palette_model, kept only where it beat the main colour
# by 3+ mean error on that character's alts, each alt scored with a source
# learned without it. Characters not listed use main_color.


def _load_sources():
    from shared.rendering.stock_sources import RUNS, SIZE
    h, w = SIZE
    out = {}
    for name, runs in RUNS.items():
        flat = np.zeros(h * w, bool)
        for start, length in runs:
            flat[start:start + length] = True
        out[name] = flat.reshape(h, w)
    return out


SOURCES = _load_sources()
