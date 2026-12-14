import test from 'node:test'
import assert from 'node:assert/strict'
import {
  pctRgb, pctColor, hudPct, hudDigits, hudShifts, hudShake, SHAKE_FRAMES, tintTexels, slotX, HUD_KX, HUD_KY,
  emblemFor, hudPort, liveCharAt,
} from './liteHud.js'

// The digits' fill in real Dolphin frames of one replay (Slippi playback,
// 2x, lossless dump; app/scratch/batch1/hud): [percent, r, g, b].
const MEASURED = [
  [0, 255, 254, 254], [9, 249, 246, 246], [23, 241, 235, 234], [38, 232, 221, 221],
  [51, 225, 211, 211], [72, 213, 193, 193], [93, 200, 175, 175], [111, 190, 159, 160],
  [132, 178, 142, 142], [147, 168, 130, 130],
  // a second replay, for the high end
  [153, 165, 124, 124], [171, 155, 109, 109], [193, 142, 90, 90],
]

test('the damage colour follows the game within a couple of levels', () => {
  for (const [p, r, g, b] of MEASURED) {
    const got = pctRgb(p)
    for (const [c, want] of [[0, r], [1, g], [2, b]]) {
      assert.ok(Math.abs(got[c] - want) <= 3, `${p}%: channel ${c} is ${got[c]}, the game shows ${want}`)
    }
  }
  assert.equal(pctColor(0), 'rgb(255,255,255)')
  assert.deepEqual(pctRgb(-5), pctRgb(0))
  assert.deepEqual(pctRgb(5000), pctRgb(999))
})

test('the HUD shows whole percents, right-aligned in three places', () => {
  assert.equal(hudPct(12.6), 12)
  assert.equal(hudPct(undefined), 0)
  assert.equal(hudPct(-1), 0)
  assert.deepEqual(hudDigits(0), [null, null, 0])
  assert.deepEqual(hudDigits(7.9), [null, null, 7])
  assert.deepEqual(hudDigits(42), [null, 4, 2])
  assert.deepEqual(hudDigits(123), [1, 2, 3])
  assert.deepEqual(hudDigits(1500), [9, 9, 9])
})

test('a 1 is packed tighter, as measured on the game', () => {
  const at = (p) => hudShifts(hudDigits(p))
  assert.deepEqual(at(42), { digits: [0, 0, 0], sign: 0 })
  assert.deepEqual(at(16), { digits: [0, 0.5, 0], sign: 0 })       // the 1 itself closes in
  assert.deepEqual(at(21), { digits: [0, 0.5, 0], sign: -0.5 })    // a units 1 pulls both sides in
  assert.deepEqual(at(104), { digits: [0.5, 0, 0], sign: 0 })
  assert.deepEqual(at(117), { digits: [1.5, 0.5, 0], sign: 0 })
  assert.deepEqual(at(111), { digits: [2, 1, 0], sign: -0.5 })
  assert.deepEqual(at(1), { digits: [0, 0, 0], sign: -0.5 })
})

test('a hit scatters the readout for 9 frames, the same way every time', () => {
  const pcts = [10, 10, 10.4, 19.2, 19.2, 19.2, 19.2, 19.2, 19.2, 19.2, 19.2, 19.2, 19.2, 19.2]
  assert.equal(hudShake(pcts, 2), null, 'a fraction of a percent changes nothing on screen')
  const first = hudShake(pcts, 3)
  assert.equal(first.length, 4)
  assert.ok(first.some(([dx, dy]) => dx !== 0 || dy !== 0))
  assert.ok(first.every(([dx, dy]) => Math.abs(dx) <= 2.5 && Math.abs(dy) <= 2.5))
  assert.deepEqual(hudShake(pcts, 3), first)
  assert.notDeepEqual(hudShake(pcts, 4), first)
  assert.ok(hudShake(pcts, 3 + SHAKE_FRAMES - 1))
  assert.equal(hudShake(pcts, 3 + SHAKE_FRAMES), null)
})

test('a glyph keeps its black rim and takes the colour in its fill', () => {
  const src = new Uint8ClampedArray([255, 255, 255, 255, 0, 0, 0, 255, 136, 136, 136, 68])
  const out = tintTexels(src, [200, 100, 50])
  assert.deepEqual([...out.slice(0, 4)], [200, 100, 50, 255])
  assert.deepEqual([...out.slice(4, 8)], [0, 0, 0, 255])
  assert.deepEqual([...out.slice(8, 12)], [107, 53, 27, 68])
  const faint = tintTexels(src, [10, 20, 30], 0.5, undefined, [10, 20, 30])
  assert.deepEqual([...faint.slice(4, 8)], [10, 20, 30, 128])
})

test('slots sit by port on the HUD camera, P1 at the left', () => {
  // the game's 640x480 picture: P1's slot about 92 px in, 152 px apart
  const px = (port) => 320 + slotX(port) * HUD_KX
  assert.ok(Math.abs(px(0) - 92.5) < 1)
  assert.ok(Math.abs(px(1) - px(0) - 151.7) < 1)
  assert.ok(Math.abs(px(3) - (640 - px(0))) < 1e-9)
  assert.ok(HUD_KY < HUD_KX, 'the 4:3 picture is squatter than the HUD camera')
})

test('a player keeps its controller port slot; old bundles fall back to order', () => {
  const bundle = { meta: { players: [{ physical_port: 0 }, { physical_port: 3 }, {}] } }
  assert.equal(hudPort(bundle, 0), 0)
  assert.equal(hudPort(bundle, 1), 3)
  assert.equal(hudPort(bundle, 2), 2)
})

test('series emblems: Fox and Falco share Star Fox, Zelda and Sheik share Zelda', () => {
  assert.equal(emblemFor(2), emblemFor(20))
  assert.equal(emblemFor(18), emblemFor(19))
  assert.notEqual(emblemFor(8), emblemFor(2))
  assert.equal(emblemFor(999), emblemFor(31))   // unknown (m-ex) characters: the Smash emblem
})

test('the stock icon follows a Zelda/Sheik transform frame by frame', () => {
  const bundle = { meta: { players: [{ char: 18 }, { char: 2 }] }, frames: { form: ['ZZS', null] } }
  assert.equal(liveCharAt(bundle, 0, 0), 18)
  assert.equal(liveCharAt(bundle, 0, 2), 19)
  assert.equal(liveCharAt(bundle, 1, 2), 2)
  assert.equal(liveCharAt({ meta: bundle.meta, frames: {} }, 0, 2), 18)
})
