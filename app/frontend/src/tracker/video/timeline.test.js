import test from 'node:test'
import assert from 'node:assert/strict'
import {
  clipEffects, clipFrames, cutAfterHit, duplicateClip, fadeOpacity, layoutTimeline, moveClip, newClip, pieces,
  rateAt, rawFrames, rawLocal, sourceFrame, trimClip, videoLocal, withEffects, withSpeed,
} from './timeline.js'
import { effectAt, impactEvents } from './effects.js'

const clip = (id, start_frame, end_frame, transition = 'cut') => ({
  id, game_id: 1, name: id, start_frame, end_frame, source_end: 180, transition, camera: [],
})

test('reorder and duplicate retain the source frames and give the copy a unique ID', () => {
  const rows = [clip('a', -10, 20), clip('b', 21, 22, 'fade'), clip('c', 40, 44)]
  const moved = moveClip(rows, 'c', 0)
  assert.deepEqual(moved.map((entry) => entry.id), ['c', 'a', 'b'])
  const duplicated = duplicateClip(moved, 'b')
  assert.deepEqual(duplicated[3], { ...rows[1], id: duplicated[3].id })
  assert.notEqual(duplicated[3].id, 'b')
  assert.deepEqual(rows.map((entry) => entry.id), ['a', 'b', 'c'])
  const placed = newClip(rows[1])
  assert.notEqual(placed.id, 'b')
  assert.equal(placed.transition, 'cut')
  assert.deepEqual(placed.camera, [])
})

test('frame trims clamp to the replay and can keep a single inclusive frame', () => {
  const entry = clip('a', -120, 30)
  assert.equal(trimClip(entry, 'start_frame', -999).start_frame, -123)
  assert.equal(trimClip(entry, 'end_frame', 999).end_frame, 180)
  assert.equal(trimClip(entry, 'end_frame', -121).end_frame, -120)
  assert.equal(trimClip(entry, 'start_frame', 31).start_frame, 30)
  assert.equal(trimClip(entry, 'end_frame', 0.3), entry)
  const trimmed = trimClip(entry, 'end_frame', -120)
  assert.equal(layoutTimeline([trimmed]).total, 1)
})

test('fading cuts keep inclusive frames in order and preserve the total duration', () => {
  const rows = [clip('a', 10, 39), clip('b', -23, -18, 'fade'), clip('c', 100, 101)]
  const { entries, total } = layoutTimeline(rows)
  assert.deepEqual(entries.map((entry) => [entry.offset, entry.frames]), [[0, 30], [30, 6], [36, 2]])
  assert.equal(total, 38)
  assert.deepEqual(entries.map((entry) => [entry.fadeIn, entry.fadeOut]), [[0, 12], [2, 0], [0, 0]])
  assert.equal(fadeOpacity(entries[0], 17), 0)
  assert.equal(fadeOpacity(entries[0], 29), 1)
  assert.equal(fadeOpacity(entries[1], 0), 1)
  assert.equal(fadeOpacity(entries[1], 3), 0)
  assert.equal(fadeOpacity(entries[2], 0), 0)
})

test('a freeze on the last hit makes the clip longer and holds the frame the backend found', () => {
  const frozen = { ...clip('a', 100, 199), camera: { mode: 'follow', freeze: true } }
  assert.equal(clipFrames(frozen), 100 + 80)
  const { entries, total } = layoutTimeline([frozen, clip('b', 0, 9)], { a: 150 })
  assert.equal(total, 180 + 10)
  assert.equal(entries[1].offset, 180)
  const at = (local) => sourceFrame(entries[0], local)
  assert.deepEqual([at(0), at(50), at(51), at(130), at(131), at(179)], [100, 150, 150, 150, 151, 199])
  // before the backend answers, the preview holds the clip's last frame
  const waiting = layoutTimeline([frozen]).entries[0]
  assert.deepEqual([sourceFrame(waiting, 99), sourceFrame(waiting, 179)], [199, 199])
  assert.equal(sourceFrame(layoutTimeline([clip('c', 5, 9)]).entries[0], 3), 8)
})

// Speed, cut after the last hit and impact effects: the same numbers as the backend's
// tests/backend/test_combo_video_speed_effects.py, so the editor and the render agree on every frame.
const timed = (start_frame, end_frame, extra = {}) => ({ ...clip('a', start_frame, end_frame), source_end: 900, ...extra })
const FROZEN = { mode: 'follow', freeze: true }

test('speed changes a clip\'s length but never its freeze, as the render does', () => {
  assert.equal(clipFrames(timed(0, 99, { speed: 0.5 })), 200)
  assert.equal(clipFrames(timed(0, 99, { speed: 0.25 })), 400)
  assert.equal(clipFrames(timed(0, 99, { speed: 2 })), 50)
  assert.equal(clipFrames(timed(0, 99, { speed: 0.5, camera: FROZEN })), 280)
  assert.equal(rawFrames(timed(0, 99, { speed: 0.5, camera: FROZEN })), 180)
  assert.equal(clipFrames(timed(0, 99, { speed: 0.5, warp: [[30, 0.9], [60, 1]] })), 207)
})

test('slow motion repeats footage frames evenly, fast skips them, the freeze holds at 1x', () => {
  const slow = timed(0, 9, { speed: 0.5 })
  assert.deepEqual([...Array(20).keys()].map((o) => rawLocal(slow, o)), [...Array(20).keys()].map((o) => o >> 1))
  assert.deepEqual([0, 1, 2, 3, 4].map((o) => rawLocal(timed(0, 9, { speed: 2 }), o)), [0, 2, 4, 6, 8])
  assert.deepEqual([0, 1, 5, 9].map((f) => videoLocal(slow, f)), [0, 2, 10, 18])
  const frozen = { ...timed(0, 99, { speed: 0.5, camera: FROZEN }), freezeAt: 40 }
  assert.deepEqual(pieces(frozen, 40), [[0, 41, 82], [41, 80, 80], [121, 59, 118]])
  assert.equal(sourceFrame(frozen, 81), 40)
  assert.equal(sourceFrame(frozen, 120), 40)
  assert.equal(sourceFrame(frozen, 162), 41)
  assert.equal(videoLocal(frozen, 41), 162)
  assert.equal(rateAt(slow, 3), 0.5)
  assert.equal(videoLocal(timed(0, 99, { speed: 0.5, warp: [[30, 0.9], [60, 1]] }), 60), 127)
})

test('speed, the cut after the last hit and effects are clip edits', () => {
  const entry = timed(0, 400)
  assert.equal(withSpeed(entry, 0.5).speed, 0.5)
  assert.equal('speed' in withSpeed({ ...entry, speed: 0.5 }, 1), false)
  assert.equal(withSpeed(entry, 9).speed, 2)
  const cut = cutAfterHit({ ...entry, warp: [[10, 0.9]] }, 304)
  assert.equal(cut.end_frame, 338)
  assert.equal(cut.cut_after_hit, 34)
  assert.equal('warp' in cut, false)
  assert.equal(cutAfterHit({ ...entry, source_end: 320 }, 304, 40).end_frame, 320)
  assert.equal(cutAfterHit(entry, null), entry)
  assert.equal('cut_after_hit' in trimClip(cut, 'end_frame', 300), false)   // a hand-set Out replaces it
  assert.equal(trimClip(cut, 'start_frame', 5).cut_after_hit, 34)
  assert.equal(withEffects(entry, 'strong').effects, 'strong')
  assert.equal('effects' in withEffects({ ...entry, effects: 'strong' }, null), false)
  assert.equal(clipEffects(entry, 'subtle'), 'subtle')
})

test('impact effects land on their hits at the clip\'s speed, with the render\'s strengths', () => {
  const impacts = [{ frame: 40, strength: 1 }, { frame: 70, strength: 0.6 }]
  const layout = layoutTimeline([timed(0, 99, { speed: 0.5 })], {}, { a: impacts }, 'strong')
  const events = layout.entries[0].impacts
  assert.deepEqual(events.map(([frame, strength]) => [frame, strength]), [[80, 1], [140, 0.6]])
  const subtle = layoutTimeline([timed(0, 99, { speed: 0.5, effects: 'subtle' })], {}, { a: impacts }, 'strong')
  assert.deepEqual(subtle.entries[0].impacts.map(([, s]) => s), [0.5, 0.3])
  assert.deepEqual(layoutTimeline([timed(0, 99)], {}, { a: impacts }, 'off').entries[0].impacts, [])
  const fx = effectAt(events, 80)
  assert.ok(Math.abs(fx.zoom - 1.085) < 1e-9 && Math.abs(fx.flash - 0.55) < 1e-9)
  assert.deepEqual(effectAt(events, 79), { zoom: 1, flash: 0, x: 0, y: 0 })
  const frozen = impactEvents({ ...timed(0, 99, { camera: FROZEN }), freezeAt: 43 }, impacts.slice(0, 1), 'strong')
  assert.deepEqual(frozen.map(([frame, strength]) => [frame, strength]), [[40, 1], [124, 0.6]])
})

test('a replay frame skipped at speed is found where it first shows, as the backend finds it', () => {
  const entry = { ...timed(0, 20, { speed: 2, camera: FROZEN }), freezeAt: 5 }
  assert.deepEqual([0, 1, 2, 3].map((o) => sourceFrame(entry, o)), [0, 2, 4, 5])
  assert.equal(videoLocal(entry, 5), 3)
  assert.equal(videoLocal(entry, 4), 2)
  assert.equal(videoLocal(timed(0, 9, { speed: 2 }), 3), 2)
})
