// Watch Lite's damage HUD, laid out and coloured the way Melee draws it. Pure
// helpers shared by the viewer and the GIF export (litePaint.paintMeleeHud);
// no DOM, no network.
//
// Everything here was measured on the game itself: IfAll.usd (the HUD's
// models, read from the user's own disc by the backend, tracker/video/
// sprites.py) and real Dolphin frames of the same replay moments
// (app/scratch/batch1/hud/, tools/combo_video/cine).

// The HUD camera (IfAll ScInfDmg_scene_data): eye at z 64, vertical fov
// 41.539 degrees, aspect 1.217, on a 640x480 screen. One HUD unit is HUD_KX
// pixels across and HUD_KY pixels down there; the screen shows 4:3, so a
// glyph is a little squatter than its texture.
const HALF_H = 64 * Math.tan((41.539 / 2) * Math.PI / 180)
export const HUD_KX = 320 / (HALF_H * 1.217)
export const HUD_KY = 240 / HALF_H

// The four player slots sit by controller port, never re-centred: P1 at -21
// units, then 14 apart. A 1v1 between ports 1 and 2 fills the left half.
export const slotX = (port) => -21 + 14 * port

// Where each piece's centre sits: x in HUD units from the slot, y in units
// below the screen's middle (the slots are 21 down); sizes are the quads'
// own vertices. Stocks and emblem are the models' joints (IfAll Stc_scemdls,
// DmgMrk); the digits' height was measured on the reference frames.
export const HUD_LAYOUT = {
  digitX: [-4.68, -1.53, 1.62],      // hundreds, tens, units: the number keeps right
  digitY: 18.74,
  digit: [3.42, 4.0],
  signX: 5.041,
  signY: 19.33,                      // the percent sign sits a little lower
  sign: [3.42, 2.8],
  emblemX: 0,
  emblemY: 21 - 3.0,
  emblem: [9.44, 7.55],
  stockX: -5.0,                      // the first icon; the row runs right
  stockY: 21 - 7.5,
  stock: [2.4, 2.4],
  stockGap: 2.4,
}

// The damage colour: one straight blend from white at 0% to a dark red
// (80, 0, 0) at 300%, then it stays. Fitted on the digits' fill in the
// reference frames, 0% to 193% (every sample within 2 levels; liteHud.test.js).
const PCT_WHITE = [255, 255, 255], PCT_RED = [80, 0, 0], PCT_FULL = 300

export function pctRgb(pct) {
  const t = Math.min(PCT_FULL, Math.max(0, Number(pct) || 0)) / PCT_FULL
  return PCT_WHITE.map((w, c) => Math.round(w + (PCT_RED[c] - w) * t))
}

export function pctColor(pct) {
  const [r, g, b] = pctRgb(pct)
  return `rgb(${r},${g},${b})`
}

// The game shows whole percents (the fraction from stale moves is hidden).
export const hudPct = (pct) => Math.max(0, Math.floor(Number(pct) || 0))

// The digits shown, right-aligned in the three digit places: 7 -> [null,
// null, 7], 123 -> [1, 2, 3]. Past 999 the game shows 999.
export function hudDigits(pct) {
  const s = String(Math.min(999, hudPct(pct))).padStart(3, ' ')
  return [...s].map((c) => (c === ' ' ? null : Number(c)))
}

// The game packs a 1 tighter: a 1 is half a unit narrower on each side. The
// units digit keeps its place, the digits left of it close in (rightward),
// and the percent sign closes in (leftward) after a units 1. Measured on
// every number in the reference frames: 16, 21, 111, 117, 104... Returns
// each digit place's x shift and the sign's, in HUD units.
export function hudShifts(digits) {
  const one = digits.map((d) => d === 1)
  const shift = [0, 0, 0]
  for (let k = 0; k < 2; k++) {
    if (digits[k] == null) continue
    shift[k] = 0.5 * one[2] + 0.5 * one[k]
    for (let j = k + 1; j < 2; j++) shift[k] += one[j] ? 1 : 0
  }
  return { digits: shift, sign: one[2] ? -0.5 : 0 }
}

// The GX colour stage the game runs on a damage glyph: the texel's intensity
// blends from black (its rim) to the damage colour (its fill); alpha is the
// texel's own, times `alpha`. src/out are RGBA bytes (grey = intensity).
// When the damage goes up the game scatters every glyph of the readout (each
// digit and the sign on its own) for 9 frames, then they snap back. Measured
// on a 9% hit: up to about two units across and one and a half up or down,
// a new place every frame. Returns [dx, dy] per glyph (3 digit places, then
// the sign) in HUD units, or null when the readout is still. The offsets are
// a hash of the frame, so seeking paints what playing does.
export const SHAKE_FRAMES = 9
export function hudShake(pcts, idx) {
  for (let j = idx; j > idx - SHAKE_FRAMES && j > 0; j--) {
    const rise = hudPct(pcts[j]) - hudPct(pcts[j - 1])
    if (rise > 0) {
      const ax = Math.min(2.5, Math.max(0.6, rise * 0.25)), ay = ax * 0.7
      return [0, 1, 2, 3].map((g) => [ax * (2 * hash(idx, g, 0) - 1), ay * (2 * hash(idx, g, 1) - 1)])
    }
  }
  return null
}
function hash(a, b, c) {
  const s = Math.sin(a * 12.9898 + b * 78.233 + c * 37.719) * 43758.5453
  return s - Math.floor(s)
}

// `rim` is the colour at intensity 0 (black for the digits).
export function tintTexels(src, rgb, alpha = 1, out = new Uint8ClampedArray(src.length), rim = [0, 0, 0]) {
  const [r, g, b] = rgb, [r0, g0, b0] = rim
  for (let p = 0; p < src.length; p += 4) {
    const t = src[p] / 255
    out[p] = r0 + (r - r0) * t; out[p + 1] = g0 + (g - g0) * t; out[p + 2] = b0 + (b - b0) * t
    out[p + 3] = src[p + 3] * alpha
  }
  return out
}

// The series emblem behind a player's percent: a flat colour by port (teams:
// the team's), at the material's alpha 0.699 times the texel's intensity.
// P1 and P2 were fitted on the reference frames (each emblem texel against
// the background just outside it, and read straight off where it covers the
// black sky); P3's yellow and P4's green are guessed to match them.
export const PORT_RGB = [[152, 24, 24], [50, 50, 125], [150, 140, 24], [30, 120, 40]]
export const TEAM_RGB = [PORT_RGB[0], PORT_RGB[1], PORT_RGB[3]]
export const EMBLEM_ALPHA = 0.699

// The series emblem behind the percent (IfAll DmgMrk frames 0-15), by
// external character id.
const EMBLEM = {
  0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 12, 7: 5, 8: 5, 9: 6, 10: 7, 11: 8, 12: 5,
  13: 7, 14: 9, 15: 7, 16: 10, 17: 11, 18: 12, 19: 12, 20: 2, 21: 12, 22: 5, 23: 6,
  24: 7, 25: 12, 26: 14, 27: 13, 28: 13, 29: 5, 30: 15, 31: 13, 32: 9,
}
export const emblemFor = (extChar) => EMBLEM[extChar] ?? 13

// The character on screen this frame: Zelda/Sheik follow their transform
// track (external ids 18 = Zelda, 19 = Sheik).
export function liveCharAt(bundle, i, idx) {
  const form = bundle.frames.form && bundle.frames.form[i]
  if (form) { const c = form[idx]; if (c === 'S') return 19; if (c === 'Z') return 18 }
  return bundle.meta.players[i].char
}

// The controller port (0-3) a player's HUD slot belongs to. Bundles made
// before physical_port was recorded fall back to the player's order.
export function hudPort(bundle, i) {
  const p = bundle.meta.players[i]
  const port = p && p.physical_port
  return Number.isInteger(port) && port >= 0 && port < 4 ? port : Math.min(3, i)
}
