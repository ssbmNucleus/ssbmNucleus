import assert from 'node:assert/strict'
import test from 'node:test'
import { buildEventFixture, fixture } from '../../../../../tests/frontend/bracketFixtures.mjs'
import { buildEvent } from './bracketModel.js'
import {
  CARD_H, CARD_W, HEAD_H, PAD, PITCH_X, PITCH_Y, advancesFrom, inferBestOf, layoutElimination, pathEdges,
  visibleItems, wirePath,
} from './bracketLayout.js'

const rowOf = (box) => (box.y - HEAD_H - PAD) / PITCH_Y
const stripPrereqs = (sets) => sets.map((s) => ({ ...s, slots: s.slots.map(({ prereq_id, prereq_type, ...sl }) => sl) }))
const byIdentifier = (lane) => Object.fromEntries(lane.boxes.map((b) => [b.set.identifier, b]))

function local() {
  const f = fixture('local16')
  return { f, layout: layoutElimination(f.sets) }
}

test('a 16-entrant double elimination lays out like start.gg: rounds as columns, winners over losers', () => {
  const { layout } = local()
  const [winners, losers] = layout.lanes
  assert.equal(winners.name, 'winners')
  assert.equal(losers.name, 'losers')
  assert.ok(losers.top >= winners.height, 'losers lane sits below the winners lane')
  assert.deepEqual(winners.columns.map((c) => c.title).slice(0, 5),
    ['Winners Round 1', 'Winners Quarter-Final', 'Winners Semi-Final', 'Winners Final', 'Grand Final'])
  assert.deepEqual(losers.columns.map((c) => c.title), ['Losers Round 1', 'Losers Round 2', 'Losers Round 3',
    'Losers Quarter-Final', 'Losers Semi-Final', 'Losers Final'])
  assert.deepEqual(winners.columns.map((c) => c.x).slice(0, 3), [PAD, PAD + PITCH_X, PAD + 2 * PITCH_X])
  const w = byIdentifier(winners)
  // round 1 evenly spaced, each later set centred between its two feeders
  assert.deepEqual(['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'].map((id) => rowOf(w[id])), [0, 1, 2, 3, 4, 5, 6, 7])
  assert.deepEqual(['I', 'J', 'K', 'L'].map((id) => rowOf(w[id])), [0.5, 2.5, 4.5, 6.5])
  assert.deepEqual(['M', 'N', 'O'].map((id) => rowOf(w[id])), [1.5, 5.5, 3.5])
  assert.equal(rowOf(w.P), rowOf(w.O), 'grand final level with the winners final')
})

test('losers bracket ordering: round 1 leaves, drop-in rounds level, pairing rounds centred', () => {
  const { layout } = local()
  const l = byIdentifier(layout.lanes[1])
  assert.deepEqual(['Q', 'R', 'S', 'T'].map((id) => rowOf(l[id])), [0, 1, 2, 3])
  assert.deepEqual(['U', 'V', 'W', 'X'].map((id) => rowOf(l[id])), [0, 1, 2, 3])
  assert.deepEqual(['Y', 'Z'].map((id) => rowOf(l[id])), [0.5, 2.5])
  assert.deepEqual(['AA', 'AB'].map((id) => rowOf(l[id])), [0.5, 2.5])
  assert.equal(rowOf(l.AC), 1.5)
  assert.equal(rowOf(l.AD), 1.5)
})

test('connectors run from a feeder\'s right edge to the next set, one per same-lane feeder', () => {
  const { layout } = local()
  const [winners, losers] = layout.lanes
  // a tree: every set but the last feeds exactly one set in its lane
  // (winners 8 + 4 + 2 + 1 into the grand final [+1 into a reset]; losers 4 + 4 + 2 + 2 + 1)
  assert.equal(winners.edges.length, winners.boxes.length - 1)
  assert.equal(losers.edges.length, 4 + 4 + 2 + 2 + 1)
  const boxes = new Map(winners.boxes.map((b) => [b.id, b]))
  for (const e of winners.edges) {
    const from = boxes.get(e.from)
    const to = boxes.get(e.to)
    assert.equal(e.x1, from.x + CARD_W)
    assert.equal(e.x2, to.x)
    assert.equal(e.y1, from.y + CARD_H / 2)
    assert.equal(e.y2, to.y + CARD_H / 2)
  }
  assert.match(wirePath(winners.edges.slice(0, 1)), /^M\d+(\.\d+)? \d+(\.\d+)?H\d+(\.\d+)?V\d+(\.\d+)?H\d+(\.\d+)?$/)
})

test('the same layout comes out when start.gg sends no prereq ids', () => {
  const f = fixture('local16')
  const a = layoutElimination(f.sets)
  const b = layoutElimination(stripPrereqs(f.sets))
  for (const [la, lb] of a.lanes.map((lane, i) => [lane, b.lanes[i]])) {
    const rows = (lane) => Object.fromEntries(lane.boxes.map((x) => [x.set.identifier, [x.x, x.y]]))
    assert.deepEqual(rows(lb), rows(la), la.name)
    assert.equal(lb.edges.length, la.edges.length, la.name)
  }
})

test('byes: play-in sets sit level with the set they feed and nothing overlaps', () => {
  const pool = buildEventFixture({
    eventId: 3001, entrants: 13, phases: [{ name: 'Pools', type: 'de', advanceWinners: 2, advanceLosers: 2 }],
  })
  const layout = layoutElimination(pool.sets, { exitLabel: 'Top 8' })
  for (const lane of layout.lanes) {
    const boxes = new Map(lane.boxes.map((b) => [b.id, b]))
    const into = new Map()
    for (const e of lane.edges) into.set(e.to, [...(into.get(e.to) || []), boxes.get(e.from)])
    for (const b of lane.boxes) {
      const feeders = into.get(b.id) || []
      if (feeders.length === 1) assert.equal(b.y, feeders[0].y, `${b.set.identifier} level with its feeder`)
      if (feeders.length === 2) assert.equal(b.y, (feeders[0].y + feeders[1].y) / 2, `${b.set.identifier} centred`)
    }
    const cols = new Map()
    for (const b of lane.boxes) cols.set(b.col, [...(cols.get(b.col) || []), b.y].sort((x, y) => x - y))
    for (const ys of cols.values()) {
      for (let i = 1; i < ys.length; i += 1) assert.ok(ys[i] - ys[i - 1] >= PITCH_Y, `${lane.name} overlap`)
    }
  }
  // the pool's exits get the next phase's pill: 2 winners side, 2 losers side
  assert.deepEqual(layout.lanes.map((l) => l.exits.length), [2, 2])
  assert.equal(layout.lanes[0].exits[0].label, 'Top 8')
  assert.equal(layoutElimination(pool.sets).lanes[0].exits.length, 0, 'no pill in a final phase')
})

test('best-of is read from finished scores, and only when consistent', () => {
  const set = (a, b, winner = 1) => ({ winner_id: winner, slots: [{ score: a }, { score: b }] })
  assert.equal(inferBestOf([set(2, 0), set(1, 2)]), 'Bo3')
  assert.equal(inferBestOf([set(3, 1), set(0, 3)]), 'Bo5')
  assert.equal(inferBestOf([set(2, 0), set(3, 1)]), null)
  assert.equal(inferBestOf([set(0, -1), set(null, null, null)]), null)
  const { layout } = local()
  assert.ok(layout.lanes[0].columns.every((c) => c.bestOf === 'Bo3'))
})

test('a set says where its winner and loser go next', () => {
  const { layout } = local()
  const w = byIdentifier(layout.lanes[0])
  const advances = advancesFrom(layout, w.A.id)
  assert.deepEqual(advances.map((a) => [a.outcome, a.set.identifier]), [['Winner', 'I'], ['Loser', 'Q']])
  const gf = advancesFrom(layout, w.O.id)
  assert.equal(gf[0].set.round_text, 'Grand Final')
})

test('an entrant\'s path is the wires between their own sets', () => {
  const { f, layout } = local()
  const me = String(f.entrants.find((e) => e.name === 'Northstar').id)
  for (const lane of layout.lanes) {
    for (const e of pathEdges(lane, lane.edges, me)) {
      const ids = lane.boxes.filter((b) => b.id === e.from || b.id === e.to).map((b) => b.entrants.includes(me))
      assert.deepEqual(ids, [true, true])
    }
  }
  assert.ok(layout.lanes.some((lane) => pathEdges(lane, lane.edges, me).length > 0))
})

test('1,024 entrants in one bracket: fast layout, and only what is on screen is mounted', () => {
  const f = fixture('single1024')
  const started = performance.now()
  const layout = layoutElimination(f.sets)
  const ms = performance.now() - started
  assert.equal(layout.setCount, 2047)
  assert.ok(ms < 250, `layout took ${ms.toFixed(1)} ms`)
  assert.equal(layout.lanes[0].columns[0].title, 'Winners Round 1')
  assert.equal(layout.lanes[0].boxes.filter((b) => b.col === 0).length, 512)
  const screen = { x: 0, y: 0, w: 1200, h: 900 }
  const mounted = visibleItems(layout, screen, 300).reduce((n, v) => n + v.boxes.length, 0)
  assert.ok(mounted > 10 && mounted < 120, `${mounted} cards mounted`)
  const deep = { x: 1500, y: 20000, w: 1200, h: 900 }
  const deepItems = visibleItems(layout, deep, 300)
  assert.ok(deepItems.every((v) => v.boxes.every((b) => b.x + CARD_W >= 1200 && b.x <= 3000)))
  // whole major: every pool and phase lays out in well under a frame budget per pool
  const major = buildEvent(fixture('major1024').sets)
  const t0 = performance.now()
  for (const g of major.groups.values()) layoutElimination(g.sets, { exitLabel: g.phase.next?.name })
  assert.ok(performance.now() - t0 < 400)
})
