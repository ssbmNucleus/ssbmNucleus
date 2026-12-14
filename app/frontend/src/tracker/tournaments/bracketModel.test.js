import assert from 'node:assert/strict'
import test from 'node:test'
import { buildEventFixture, eventPhasesPage, fixture } from '../../../../../tests/frontend/bracketFixtures.mjs'
import {
  buildEvent, eventEntrants, groupForEntrant, groupKind, initialGroupId, latestSetFor, pickerChips, pickerGroups,
  roundRobinGrid,
} from './bracketModel.js'

const meOf = (f) => f.entrants.find((e) => e.name === 'Northstar').id
const stripPrereqs = (sets) => sets.map((s) => ({ ...s, slots: s.slots.map(({ prereq_id, prereq_type, ...sl }) => sl) }))

test('phases come in phase order with their pools sorted naturally', () => {
  const f = fixture('major1024')
  const event = buildEvent(f.sets, { myEntrantId: meOf(f) })
  assert.deepEqual(event.phases.map((p) => p.name), ['R1 Pools', 'Top 64', 'Top 8'])
  assert.deepEqual(event.phases.map((p) => p.groups.length), [32, 1, 1])
  const labels = event.phases[0].groups.map((g) => g.label)
  assert.deepEqual(labels.slice(0, 9), ['A1', 'A2', 'A3', 'A4', 'A5', 'A6', 'A7', 'A8', 'B1'])
  assert.equal(event.phases[0].groups[0].name, 'Pool A1')
  assert.equal(event.phases[1].groups[0].name, 'Top 64')
  assert.equal(event.phases[0].next, event.phases[1])
  assert.equal(event.phases[2].next, null)
})

test('the player\'s pools are marked and the view opens on their deepest phase', () => {
  const f = fixture('major1024')
  const event = buildEvent(f.sets, { myEntrantId: meOf(f) })
  assert.deepEqual(event.phases.map((p) => p.mine), [true, true, false])
  const own = event.phases[0].groups.filter((g) => g.mine)
  assert.equal(own.length, 1)
  assert.equal(event.groups.get(initialGroupId(event)).phase.name, 'Top 64')
  // no player: the last phase
  const anon = buildEvent(f.sets)
  assert.equal(event.groups.get(initialGroupId(anon)).phase.name, 'Top 8')
})

test('the pool picker lists your pools first and collapses long phases', () => {
  const f = fixture('major1024')
  const event = buildEvent(f.sets, { myEntrantId: meOf(f) })
  const pools = event.phases[0]
  const ordered = pickerGroups(pools)
  assert.equal(ordered[0].mine, true)
  assert.equal(ordered.slice(1).some((g) => g.mine), false)
  assert.equal(ordered.length, 32)
  const current = pools.groups[30]
  const collapsed = pickerChips(pools, current)
  assert.equal(collapsed.chips[0].mine, true)
  assert.ok(collapsed.chips.includes(current), 'the open pool always has a chip')
  assert.equal(collapsed.chips.length + collapsed.hidden, 32)
  assert.ok(collapsed.hidden > 0)
  assert.equal(pickerChips(pools, current, { expanded: true }).chips.length, 32)
  const regional = buildEvent(fixture('regional128').sets)
  assert.deepEqual(pickerChips(regional.phases[0], regional.phases[0].groups[0]), {
    chips: regional.phases[0].groups, hidden: 0,
  })
})

test('find a player picks their group in the current phase, else their deepest', () => {
  const f = fixture('major1024')
  const me = meOf(f)
  const event = buildEvent(f.sets, { myEntrantId: me })
  const [pools, top64] = event.phases
  assert.equal(event.groups.get(groupForEntrant(event, me, pools.key)).phase, pools)
  assert.equal(event.groups.get(groupForEntrant(event, me, top64.key)).phase, top64)
  assert.equal(event.groups.get(groupForEntrant(event, me, event.phases[2].key)).phase, top64)
  assert.equal(groupForEntrant(event, 'nobody'), null)
  const latest = latestSetFor(event.groups.get(groupForEntrant(event, me, top64.key)), me)
  const mine = f.sets.filter((s) => s.pg.phase === 'Top 64' && s.slots.some((sl) => sl.entrant_id === me))
  assert.equal(latest.completed_at, Math.max(...mine.map((s) => s.completed_at)))
  const names = eventEntrants(event).map((e) => e.name)
  assert.equal(names.length, 1024)
  assert.ok(names.includes('Northstar'))
})

test('elimination and round robin are told apart, with or without prereqs', () => {
  for (const name of ['local16', 'regional128']) {
    const f = fixture(name)
    for (const g of buildEvent(f.sets).groups.values()) {
      assert.equal(g.kind, 'elim', name)
      assert.equal(groupKind(stripPrereqs(g.sets)), 'elim', `${name} without prereqs`)
    }
  }
  const rr = buildEvent(fixture('roundRobin').sets)
  for (const g of rr.groups.values()) {
    assert.equal(g.kind, 'rr')
    assert.equal(groupKind(stripPrereqs(g.sets)), 'rr')
    // not played yet: entrants still meet in every round
    assert.equal(groupKind(stripPrereqs(g.sets).map((s) => ({ ...s, winner_id: null }))), 'rr')
  }
  // a winners-only single elimination bracket without prereq ids
  const single = buildEventFixture({ eventId: 3002, entrants: 8, phases: [{ name: 'Bracket', type: 'de' }] })
  assert.equal(groupKind(stripPrereqs(single.sets.filter((s) => s.round > 0 && s.round_text.startsWith('Winners')))), 'elim')
})

test('round-robin grid: seed order, both directions of every set, records', () => {
  const f = fixture('roundRobin')
  const event = buildEvent(f.sets, { myEntrantId: meOf(f) })
  const pool = event.phases[0].groups[0]
  const grid = roundRobinGrid(pool)
  assert.deepEqual(grid.rows.map((r) => r.seed), [1, 4, 5, 8, 9, 12])
  assert.equal(grid.cells.size, pool.sets.length * 2)
  let sets = 0
  let games = 0
  for (const row of grid.rows) {
    const rec = grid.record.get(row.id)
    assert.equal(rec.sets[0] + rec.sets[1], grid.rows.length - 1)
    sets += rec.sets[0] - rec.sets[1]
    games += rec.games[0] - rec.games[1]
  }
  assert.equal(sets, 0)
  assert.equal(games, 0)
  const [a, b] = grid.rows
  const cell = grid.cells.get(`${a.id}|${b.id}`)
  assert.equal(String(cell.mine.entrant_id), a.id)
  assert.equal(grid.cells.get(`${b.id}|${a.id}`).set, cell.set)
})

test('with the phase list every phase and pool is listed, loaded or not', () => {
  const f = fixture('major1024')
  const me = meOf(f)
  const own = [...new Set(f.sets.filter((s) => s.slots.some((sl) => sl.entrant_id === me)).map((s) => s.pg.id))]
  const scoped = f.sets.filter((s) => own.includes(s.pg.id))
  const { phases } = eventPhasesPage(f) // overview: 16 pools a phase
  const event = buildEvent(scoped, { myEntrantId: me, phases, loaded: new Set(own.map(String)), myGroupIds: own })
  assert.deepEqual(event.phases.map((p) => [p.name, p.groupTotal]), [['R1 Pools', 32], ['Top 64', 1], ['Top 8', 1]])
  const pools = event.phases[0]
  // the player's pool may be past the first 16: it joins the listed phase from its sets
  assert.ok(pools.groups.length >= 16 && pools.groups.length <= 17)
  assert.equal(pools.groups.filter((g) => g.mine).length, 1)
  assert.equal(pools.groups.find((g) => g.mine).loaded, true)
  assert.ok(pools.groups.filter((g) => !g.mine).every((g) => !g.loaded && !g.sets.length))
  const top8 = event.phases[2].groups[0]
  assert.equal(top8.loaded, false)
  assert.equal(top8.kind, 'elim', 'kind comes from the phase list when there are no sets')
  assert.equal(top8.name, 'Top 8')
  assert.equal(pools.groups[0].name, `Pool ${pools.groups[0].label}`)
  const picker = pickerChips(pools, pools.groups[0])
  assert.equal(picker.chips[0].mine, true)
  assert.equal(picker.chips.length + picker.hidden, 32, 'hidden counts pools not listed yet')
  assert.equal(event.groups.get(initialGroupId(event)).phase.name, 'Top 64')
})

test('without a player a phase-listed event opens the pool the loader picked', () => {
  const f = fixture('invitational160')
  const first = f.phases[0].groups[0].id
  const sets = f.sets.filter((s) => s.pg.id === first)
  const event = buildEvent(sets, { phases: f.phases, loaded: new Set([String(first)]) })
  assert.equal(initialGroupId(event, String(first)), String(first))
  assert.equal(initialGroupId(event), String(first), 'else the deepest phase with sets')
  const top = event.phases[1]
  assert.equal(top.state, 'CREATED')
  assert.equal(top.groups[0].state, 1)
  assert.equal(top.groups[0].sets.length, 0)
  // a round-robin phase list types its pools before any set arrives
  const rr = fixture('roundRobin')
  const listed = buildEvent([], { phases: rr.phases, loaded: new Set() })
  assert.ok([...listed.groups.values()].every((g) => g.kind === 'rr' && !g.loaded))
  // no phase list: every pool in the sets counts as loaded (today's view)
  assert.ok([...buildEvent(sets).groups.values()].every((g) => g.loaded))
})
