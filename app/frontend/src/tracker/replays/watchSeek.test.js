import { test } from 'node:test'
import assert from 'node:assert/strict'

import { KEY_STEP_FRAMES, canSeek, clock, frameAt, keyFrame, seekView } from './watchSeek.js'

// a 3:00 replay: frames -123..10677
const replay = (fields = {}) => ({ first: -123, last: 10677, frame: null, seeking: false, live: true, ...fields })

test('times read like a video player', () => {
  assert.equal(clock(0), '0:00')
  assert.equal(clock(59), '0:00')
  assert.equal(clock(60 * 75), '1:15')
  assert.equal(clock(60 * 3725), '1:02:05')
  assert.equal(clock(-30), '0:00')
})

test('the bar shows where Dolphin is, from the replay start', () => {
  const view = seekView(replay({ frame: -123 + 60 * 90 }))
  assert.equal(view.ready, true)
  assert.equal(view.fraction, 0.5)
  assert.equal(view.elapsed, '1:30')
  assert.equal(view.total, '3:00')
})

test('a held thumb wins over the reported frame, inside the replay', () => {
  assert.equal(seekView(replay({ frame: 0 }), 10677).fraction, 1)
  assert.equal(seekView(replay({ frame: 0 }), 99999).elapsed, '3:00')
  assert.equal(seekView(replay({ frame: 5000 }), -999).fraction, 0)
})

test('before Dolphin reports a frame the length still shows', () => {
  const view = seekView(replay())
  assert.equal(view.ready, true)
  assert.equal(view.frame, null)
  assert.equal(view.elapsed, '–:––')
  assert.equal(view.total, '3:00')
})

test('with no known length there is nothing to seek in', () => {
  for (const position of [null, replay({ last: null }), replay({ last: -123 })]) {
    assert.equal(canSeek(position), false)
    assert.equal(seekView(position).ready, false)
  }
  assert.equal(seekView(replay({ last: null, seeking: true })).seeking, true)
})

test('a click lands on the frame under it', () => {
  assert.equal(frameAt(replay(), 0), -123)
  assert.equal(frameAt(replay(), 0.5), -123 + 5400)
  assert.equal(frameAt(replay(), 1), 10677)
  assert.equal(frameAt(replay(), 1.7), 10677)
  assert.equal(frameAt(replay(), -0.2), -123)
})

test('arrow keys step five seconds; Home and End go to the ends', () => {
  const p = replay()
  assert.equal(keyFrame(p, 1000, 'ArrowRight'), 1000 + KEY_STEP_FRAMES)
  assert.equal(keyFrame(p, 1000, 'ArrowLeft'), 1000 - KEY_STEP_FRAMES)
  assert.equal(keyFrame(p, -100, 'ArrowLeft'), -123)
  assert.equal(keyFrame(p, 10600, 'ArrowUp'), 10677)
  assert.equal(keyFrame(p, null, 'ArrowRight'), -123 + KEY_STEP_FRAMES)
  assert.equal(keyFrame(p, 500, 'Home'), -123)
  assert.equal(keyFrame(p, 500, 'End'), 10677)
  assert.equal(keyFrame(p, 500, 'Enter'), null)
})
