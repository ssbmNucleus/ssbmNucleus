import test from 'node:test'
import assert from 'node:assert/strict'
import { gameEvents, jumpIndex, activeEvent, gameClock, LEAD_IN, DEATH_LEAD_IN } from './liteEvents.js'

// A 1v1 bundle of `n` rows starting at Slippi frame -123, with stock drops at
// the given rows and a percent that is simply the row number / 10.
function bundle(n, { conversions = {}, drops = [[], []], players = 2 } = {}) {
  const stk = [], pct = []
  for (let i = 0; i < players; i++) {
    let s = 4
    stk.push(Array.from({ length: n }, (_, r) => { if ((drops[i] || []).includes(r)) s--; return s }))
    pct.push(Array.from({ length: n }, (_, r) => r / 10))
  }
  return {
    meta: { n, start_frame: -123, players: Array.from({ length: players }, (_, i) => ({ char: i, costume: 0 })) },
    frames: { stk, pct },
    conversions,
  }
}
const conv = (actor, start, end, evidence) => ({
  roles: { actor_port: actor, target_port: 1 - actor }, start_frame: start, end_frame: end,
  evidence: { hits: 3, damage: 30, killed: false, move_chain: 'nair → uair → fair', ...evidence },
})

test('combos and kills come out in play order; lone pokes are left out', () => {
  const b = bundle(1000, {
    conversions: {
      0: [conv(0, 100, 150), conv(0, 400, 470, { killed: true, kill_move: 'fair' })],
      1: [conv(1, 200, 240), conv(1, 300, 300, { hits: 1, damage: 9 })],
    },
    drops: [[], [470 + 123]],
  })
  const ev = gameEvents(b)
  assert.deepEqual(ev.map((e) => [e.kind, e.actor, e.idx]), [
    ['combo', 0, 223], ['combo', 1, 323], ['kill', 0, 523],
  ])
  const kill = ev[2]
  assert.equal(kill.target, 1)
  assert.equal(kill.death, 593)
  assert.equal(kill.killMove, 'fair')
  assert.equal(kill.startPct, 52.2)                 // the victim's percent just before the opening hit
  assert.equal(kill.endPct, 59.2)                   // and just before the stock dropped
  assert.equal(ev[0].moves, 'nair → uair → fair')
})

test('a stock lost with no conversion on it gets its own row', () => {
  const b = bundle(1000, {
    conversions: { 0: [conv(0, 100, 150)], 1: [] },
    drops: [[700], []],
  })
  const ev = gameEvents(b)
  assert.deepEqual(ev.map((e) => e.kind), ['combo', 'death'])
  assert.equal(ev[1].target, 0)
  assert.equal(ev[1].actor, null)
  assert.equal(ev[1].endPct, 69.9)
})

test('a kill far from the stock drop does not swallow it', () => {
  const b = bundle(2000, {
    conversions: { 0: [conv(0, 100, 150, { killed: true })], 1: [] },
    drops: [[], [1500]],
  })
  const ev = gameEvents(b)
  assert.deepEqual(ev.map((e) => e.kind), ['kill', 'death'])
  assert.equal(ev[0].death, undefined)
})

test('doubles and FFA list stock losses only', () => {
  const ev = gameEvents(bundle(600, { players: 4, drops: [[], [300], [], [100, 500]] }))
  assert.deepEqual(ev.map((e) => [e.kind, e.target, e.idx]), [['death', 3, 100], ['death', 1, 300], ['death', 3, 500]])
})

test('a clip window clamps conversions that started before it', () => {
  const b = bundle(300, { conversions: { 0: [conv(0, -200, 50)], 1: [] } })
  const [e] = gameEvents(b)
  assert.equal(e.idx, 0)
  assert.equal(e.endIdx, 173)
})

test('no bundle, no rows', () => {
  assert.deepEqual(gameEvents(null), [])
  assert.deepEqual(gameEvents({ meta: { n: 0, players: [] }, frames: {} }), [])
})

test('a click jumps to a lead-in before the moment; the playing row is found', () => {
  const combo = { kind: 'combo', idx: 500, endIdx: 560 }
  const death = { kind: 'death', idx: 900, endIdx: 900 }
  assert.equal(jumpIndex(combo), 500 - LEAD_IN)
  assert.equal(jumpIndex(death), 900 - DEATH_LEAD_IN)
  assert.equal(jumpIndex({ kind: 'combo', idx: 10, endIdx: 20 }), 0)
  const list = [combo, death]
  assert.equal(activeEvent(list, 100), -1)
  assert.equal(activeEvent(list, 480), 0)
  assert.equal(activeEvent(list, 560), 0)
  assert.equal(activeEvent(list, 561), -1)
  assert.equal(activeEvent(list, 850), 1)
})

test('the game clock counts from GO', () => {
  assert.equal(gameClock(-50), '0:00')
  assert.equal(gameClock(0), '0:00')
  assert.equal(gameClock(60 * 75 + 30), '1:15')
})
