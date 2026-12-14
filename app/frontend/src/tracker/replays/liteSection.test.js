import test from 'node:test'
import assert from 'node:assert/strict'
import {
  NO_SECTION, setSectionEdge, sectionFromDrag, sectionRange, advance, gifStride,
  rowClock, sectionLabel, gifFileName,
} from './liteSection.js'

test('Start and End set one edge each; an edge past the other clears it', () => {
  let sel = setSectionEdge(NO_SECTION, 'a', 100)
  assert.deepEqual(sel, { a: 100, b: null })
  sel = setSectionEdge(sel, 'b', 400)
  assert.deepEqual(sel, { a: 100, b: 400 })
  assert.deepEqual(setSectionEdge(sel, 'a', 500), { a: 500, b: null })
  assert.deepEqual(setSectionEdge(sel, 'b', 50), { a: null, b: 50 })
  assert.deepEqual(setSectionEdge(sel, 'a', 200), { a: 200, b: 400 })
  assert.deepEqual(setSectionEdge(undefined, 'b', 7), { a: null, b: 7 })
})

test('a drag picks a section in either direction', () => {
  assert.deepEqual(sectionFromDrag(300, 120), { a: 120, b: 300 })
  assert.deepEqual(sectionFromDrag(120, 300), { a: 120, b: 300 })
})

test('only a whole section of two or more frames, clamped to the clip, is usable', () => {
  assert.equal(sectionRange(NO_SECTION, 1000), null)
  assert.equal(sectionRange({ a: 5, b: null }, 1000), null)
  assert.equal(sectionRange({ a: 5, b: 5 }, 1000), null)
  assert.deepEqual(sectionRange({ a: 5, b: 6 }, 1000), { a: 5, b: 6 })
  assert.deepEqual(sectionRange({ a: 900, b: 1200 }, 1000), { a: 900, b: 999 })
  assert.deepEqual(sectionRange({ a: 40, b: 10 }, 1000), { a: 10, b: 40 })
  assert.equal(sectionRange({ a: 1, b: 2 }, 1), null)
})

test('playback loops inside a section and wraps the clip outside it', () => {
  const r = { a: 100, b: 200 }
  assert.equal(advance(150, 1, 1000, r), 151)
  assert.equal(advance(200.5, 1, 1000, r), 100)          // ran off the end: back to the start
  assert.equal(advance(300, 1, 1000, r), 301)            // outside it plays on
  assert.equal(advance(50, 1, 1000, r), 51)
  assert.equal(advance(999.5, 1, 1000, null), 0.5)       // no section: the clip loops
  assert.equal(advance(999.5, 1, 1000, r), 0.5)
})

test('GIF stride keeps ~30 fps and bounds long stretches to ~900 frames', () => {
  assert.equal(gifStride(120), 2)
  assert.equal(gifStride(900), 2)
  assert.equal(gifStride(901), 3)
  assert.equal(gifStride(8000), 9)
  assert.ok(Math.ceil(8000 / gifStride(8000)) <= 900)
})

test('labels and file names use game time from GO', () => {
  // rows start at Slippi frame -123, so row 123 is GO
  assert.equal(rowClock(123, -123), '0:00.0')
  assert.equal(rowClock(0, -123), '0:00.0')
  assert.equal(rowClock(123 + 60 * 65 + 30, -123), '1:05.5')
  assert.equal(sectionLabel({ a: 123, b: 123 + 179 }, -123), '0:00.0 – 0:02.9 · 3.0 s')
  assert.equal(gifFileName('Fox vs Marth', { a: 123 + 60 * 52, b: 123 + 60 * 60 }, -123), 'Fox_vs_Marth_0m52s-1m00s.gif')
  assert.equal(gifFileName('Fox vs Marth', null, -123), 'Fox_vs_Marth.gif')
  assert.equal(gifFileName('', null, 0), 'clip.gif')
})
