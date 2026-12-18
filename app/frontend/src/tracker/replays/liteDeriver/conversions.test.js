import test from 'node:test'
import assert from 'node:assert/strict'
import { deriveFromSlp, windowBundle } from './index.js'

// Emit complete post-frame events, including any repeated frame IDs. The
// two-player case uses physical ports 1 and 3 to exercise compact indices.
function replay(rows, ports = [1, 3]) {
  const bytes = new Uint8Array(15 + 8 + 0x141 + rows.length * ports.length * 0x55)
  const v = new DataView(bytes.buffer)
  bytes.set([123, 85, 3, 114, 97, 119, 91, 36, 85, 35, 108])
  v.setInt32(11, bytes.length - 15)
  bytes.set([0x35, 7, 0x36, 1, 0x40, 0x38, 0, 0x54], 15)
  const start = 23
  bytes.set([0x36, 3, 18, 0], start)
  v.setUint16(start + 0x13, 31)
  for (let p = 0; p < 4; p++) bytes[start + 0x66 + p * 0x24] = ports.includes(p) ? 0 : 3
  let at = start + 0x141
  for (const [frame, ...players] of rows) {
    for (const [i, port] of ports.entries()) {
      const { state = 14, pct = 0, move = 0, stocks = 4, x = 0, y = 0 } = players[i] ?? {}
      bytes[at] = 0x38
      v.setInt32(at + 1, frame)
      bytes[at + 5] = port
      v.setUint16(at + 8, state)
      v.setFloat32(at + 10, x)
      v.setFloat32(at + 14, y)
      v.setFloat32(at + 22, pct)
      bytes[at + 30] = move
      bytes[at + 33] = stocks
      at += 0x55
    }
  }
  return bytes
}

const hit = (frame, pct, move = 2) => [frame, { move }, { state: 75, pct }]
const detect = rows => deriveFromSlp(replay(rows)).conversions

test('two hits produce a complete v2 interaction in true frames, skipping countdown damage', () => {
  const rows = [[-2], hit(-1, 2), hit(0, 7), hit(15, 16, 14)]
  assert.deepEqual(detect(rows), { 0: [{
    id: 'conversion-p0-0', kind: 'conversion', ir_version: 1,
    detector: { name: 'conversions', version: 2 },
    roles: { actor_port: 0, target_port: 1 },
    start: { slippi_frame: 0, elapsed: 0, elapsed_str: '0:00.0' },
    end: { slippi_frame: 15, elapsed: 0.2, elapsed_str: '0:00.2' },
    start_frame: 0, end_frame: 15,
    evidence: {
      damage: 14, hits: 2, killed: false, opener: 'hit', termination: 'game_end', position: 'onstage',
      moves: [{ move: 'jab', dmg: 5, frame: 0 }, { move: 'fair', dmg: 9, frame: 15 }],
      move_chain: 'jab → fair', quality_flags: ['truncated'],
    },
    certainty: 'detected',
  }], 1: [] })
})

test('rollback replaces a hit and its move instead of counting both emissions', () => {
  const rows = [[0], hit(1, 18, 10), [0], hit(1, 6)]
  const [c] = detect(rows)[0]
  assert.equal(c.evidence.hits, 1)
  assert.equal(c.evidence.damage, 6)
  assert.equal(c.evidence.move_chain, 'jab')
  assert.deepEqual(c.evidence.quality_flags, ['truncated', 'single_hit'])
})

test('a reversal splits two openings before timeout and credits the other actor', () => {
  const out = detect([[0], hit(1, 8), [2, { state: 75, pct: 4 }, { pct: 8, move: 13 }],
    [3, { pct: 4, move: 2 }, { state: 75, pct: 11 }]])
  assert.deepEqual(out[0].map(c => [c.start_frame, c.end_frame, c.evidence.termination, c.certainty]),
    [[1, 1, 'reversal', 'inferred'], [3, 3, 'game_end', 'detected']])
  assert.equal(out[1][0].id, 'conversion-p1-2')
  assert.equal(out[1][0].evidence.move_chain, 'nair')
  assert.equal(out[1][0].evidence.termination, 'reversal')
  const grabbed = detect([[0], hit(1, 8), [2, { state: 223 }, { pct: 8 }]])
  assert.equal(grabbed[0][0].evidence.termination, 'reversal')
})

test('45 free frames are grace, the 46th closes at the last captured frame', () => {
  const rows = [[0], hit(1, 8), [2, {}, { state: 38, pct: 8 }], [3, {}, { pct: 8 }]]
  assert.equal(detect([...rows, hit(48, 12)])[0].length, 1)
  const [first, second] = detect([...rows, hit(49, 12)])[0]
  assert.equal(first.end_frame, 2)
  assert.equal(first.evidence.termination, 'timeout')
  assert.equal(second.start_frame, 49)
})

test('stock drop ends on death and uses the last contact move even after it resets', () => {
  const [c] = detect([[0], hit(1, 8), [2, { move: 11 }, { state: 38, pct: 8 }],
    [3, {}, { pct: 8 }], [4, {}, { stocks: 3 }]])[0]
  assert.equal(c.end_frame, 4)
  assert.equal(c.evidence.termination, 'stock_drop')
  assert.equal(c.evidence.killed, true)
  assert.equal(c.evidence.kill_move, 'usmash')
  assert.deepEqual(c.evidence.quality_flags, [])
})

test('hazard and self damage never credit an actor with zero lastAttack', () => {
  assert.deepEqual(detect([[0], hit(1, 8, 0), hit(2, 10, 0), [3, {}, { stocks: 3 }]]), { 0: [], 1: [] })
})

test('same-move hits round incrementally, total rounds once, and time carries into minutes', () => {
  const [c] = detect([[3595], hit(3596, 2.25), hit(3597, 2.5), hit(3598, 2.75)])[0]
  assert.equal(c.start.elapsed_str, '0:59.9')
  assert.equal(c.end.elapsed_str, '1:00.0')
  assert.equal(c.evidence.hits, 3)
  assert.equal(c.evidence.damage, 2.8)
  // 2.25 -> 2.2, then 2.45 (just above halfway) -> 2.5, then 2.75 -> 2.8.
  assert.deepEqual(c.evidence.moves, [{ move: 'jab', dmg: 2.8, frame: 3596 }])
  const [other] = detect([[0], hit(9, 1.25), hit(10, 1.5)])[0]
  assert.equal(other.start.elapsed, 0.1) // 9/60 is just below 0.15
  assert.equal(other.evidence.moves[0].dmg, 1.4)
  assert.equal(other.evidence.damage, 1.5)
})

test('trade, throw and knockdown openers retain position and inference flags', () => {
  const opener = state => detect([[0], [1, { move: 55, pct: 2 }, { state, pct: 6, x: 72 }]])[0][0]
  assert.equal(opener(75).evidence.opener, 'trade')
  assert.equal(opener(75).certainty, 'inferred')
  assert.equal(opener(239).evidence.opener, 'grab')
  assert.equal(opener(239).evidence.position, 'offstage')
  assert.equal(opener(183).evidence.opener, 'knockdown_followup')
  assert.deepEqual(opener(183).evidence.quality_flags, ['truncated', 'opener_inferred', 'single_hit'])
})

test('direct and repeated clip windows retain complete overlapping rows and exclude others', () => {
  const bytes = replay([[0], hit(1, 2), hit(5, 6, 14), [6, {}, { pct: 6 }], hit(60, 10)])
  const full = deriveFromSlp(bytes)
  assert.equal(full.conversions[0].length, 2)
  for (const frame of [1, 3, 5, 6, 60]) {
    const clip = deriveFromSlp(bytes, { start: frame, end: frame, pad: 0 })
    assert.deepEqual(clip, windowBundle(full, frame, frame, 0))
    const expected = frame === 6 ? [] : [full.conversions[0][frame === 60 ? 1 : 0]]
    assert.deepEqual(clip.conversions, { 0: expected, 1: [] })
  }
  assert.deepEqual(deriveFromSlp(bytes, { includeConversions: false }).conversions, {})
})

test('games with other player counts have no actor keys', () => {
  for (const ports of [[0], [0, 1, 2], [0, 1, 2, 3]]) {
    assert.deepEqual(deriveFromSlp(replay([[0], hit(1, 8)], ports)).conversions, {})
  }
})
