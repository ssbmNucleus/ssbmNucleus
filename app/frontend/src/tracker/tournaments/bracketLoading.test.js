import assert from 'node:assert/strict'
import test from 'node:test'
import { eventPhasesPage, fixture } from '../../../../../tests/frontend/bracketFixtures.mjs'
import { createBracketLoader, firstStartedGroup } from './bracketLoading.js'

// Fake proxy: answers from a fixture and records every request.
function proxy(f, { phasesFail = false, failGroups = new Set(), partial = false } = {}) {
  const calls = []
  return {
    calls,
    fetchSets: async (eventId, { phaseGroupIds = null, onProgress } = {}) => {
      calls.push(['event-sets', phaseGroupIds ? phaseGroupIds.slice() : null])
      if (phaseGroupIds?.some((id) => failGroups.has(id))) {
        failGroups.clear() // fail once, then recover
        throw new Error('fixture outage')
      }
      const wanted = phaseGroupIds && new Set(phaseGroupIds.map(String))
      const sets = f.sets.filter((s) => !wanted || wanted.has(String(s.pg.id)))
      if (partial && !phaseGroupIds) {
        onProgress?.({ sets: sets.slice(0, 40), loading: { page: 1, pages: 10 } })
        return { name: f.name, sets: sets.slice(0, 400), partial: true }
      }
      return { name: f.name, sets, partial: false }
    },
    fetchPhases: async (eventId, { phaseId = null, page = 1 } = {}) => {
      calls.push(['event-phases', phaseId, page])
      if (phasesFail) throw new Error('phases offline')
      return eventPhasesPage(f, { phaseId, page })
    },
  }
}

function load(f, options, fake = proxy(f)) {
  const states = []
  const loader = createBracketLoader({
    eventId: f.event_id, fetchSets: fake.fetchSets, fetchPhases: fake.fetchPhases,
    onChange: (s) => states.push(s), ...options,
  })
  return { loader, states, fake, last: () => states[states.length - 1] }
}

const ownPools = (f) => [...new Set(f.sets.filter((s) => s.slots.some((sl) => sl.name === 'Northstar'))
  .map((s) => s.pg.id))].sort()

test('a small event loads all its sets and never asks for the phase list', async () => {
  const f = fixture('local16')
  const { loader, last, fake } = load(f, { entrants: 16, runGroupIds: ownPools(f) })
  await loader.start()
  assert.deepEqual(fake.calls, [['event-sets', null]])
  assert.equal(last().sets.length, f.sets.length)
  assert.equal(last().loaded, 'all')
  assert.equal(last().phases, null)
  assert.equal(last().done, true)
})

test('a large event with a run loads the player\'s pools and the phase list, nothing else', async () => {
  const f = fixture('major1024')
  const own = ownPools(f)
  const { loader, last, fake } = load(f, { entrants: 1024, runGroupIds: own })
  await loader.start()
  assert.deepEqual(fake.calls, [['event-sets', own], ['event-phases', null, 1]])
  assert.deepEqual([...last().loaded].sort(), own.map(String).sort())
  assert.deepEqual(last().phases.map((p) => [p.name, p.groups.length, p.groups_total]),
    [['R1 Pools', 16, 32], ['Top 64', 1, 1], ['Top 8', 1, 1]])
})

test('picking another pool loads just that pool once; a failure can be retried', async () => {
  const f = fixture('major1024')
  const fake = proxy(f, { failGroups: new Set([f.phases[0].groups[3].id]) })
  const { loader, last } = load(f, { entrants: 1024, runGroupIds: ownPools(f) }, fake)
  await loader.start()
  const pool = f.phases[0].groups[1].id
  const pending = loader.loadGroup(pool)
  assert.equal(last().status.get(String(pool)), 'loading')
  await loader.loadGroup(pool) // already loading: no second request
  await pending
  await loader.loadGroup(pool) // loaded: no refetch
  assert.equal(fake.calls.filter(([op, ids]) => op === 'event-sets' && ids?.[0] === pool).length, 1)
  assert.ok(last().loaded.has(String(pool)))
  assert.ok(last().sets.some((s) => s.pg.id === pool))

  const broken = f.phases[0].groups[3].id
  await loader.loadGroup(broken)
  assert.equal(last().status.get(String(broken)), 'error')
  assert.equal(last().loaded.has(String(broken)), false)
  await loader.loadGroup(broken) // Try again
  assert.equal(last().status.has(String(broken)), false)
  assert.ok(last().loaded.has(String(broken)))
})

test('a phase with more than 16 pools fetches the rest of its list only when asked', async () => {
  const f = fixture('major1024')
  const { loader, last, fake } = load(f, { entrants: 1024, runGroupIds: ownPools(f) })
  await loader.start()
  assert.equal(fake.calls.filter(([op]) => op === 'event-phases').length, 1)
  const phase = f.phases[0]
  await loader.loadPhasePools(phase.id)
  assert.deepEqual(fake.calls.slice(-1), [['event-phases', phase.id, 1]])
  const listed = last().phases.find((p) => p.id === phase.id)
  assert.equal(listed.groups.length, 32)
  assert.equal(new Set(listed.groups.map((g) => g.id)).size, 32)
  await loader.loadPhasePools(phase.id) // complete: no request
  await loader.loadPhasePools(f.phases[1].id) // one pool: nothing to fetch
  assert.equal(fake.calls.filter(([op]) => op === 'event-phases').length, 2)
})

test('a large event without a player opens the deepest started phase, one pool', async () => {
  const f = fixture('invitational160')
  const { loader, last, fake } = load(f, { entrants: 160 })
  await loader.start()
  const pools = f.phases[0]
  assert.equal(firstStartedGroup(f.phases), String(pools.groups[0].id))
  assert.deepEqual(fake.calls, [['event-phases', null, 1], ['event-sets', [pools.groups[0].id]]])
  assert.equal(last().focusGroup, String(pools.groups[0].id))
  assert.deepEqual([...last().loaded], [String(pools.groups[0].id)])
  // the not-started top bracket: loads, comes back empty
  await loader.loadGroup(f.phases[1].groups[0].id)
  assert.ok(last().loaded.has(String(f.phases[1].groups[0].id)))
})

test('an event of unknown size asks the phase list first and follows its entrant count', async () => {
  const small = fixture('regional128')
  const a = load(small, { entrants: null })
  await a.loader.start()
  assert.deepEqual(a.fake.calls, [['event-phases', null, 1], ['event-sets', null]])
  assert.equal(a.last().loaded, 'all')
  const big = fixture('invitational160')
  const b = load(big, { entrants: null })
  await b.loader.start()
  assert.deepEqual(b.fake.calls.map(([op]) => op), ['event-phases', 'event-sets'])
  assert.deepEqual(b.fake.calls[1][1], [big.phases[0].groups[0].id])
})

test('without the phase list everything falls back to the sets-only view', async () => {
  const f = fixture('major1024')
  const own = ownPools(f)
  const scoped = load(f, { entrants: 1024, runGroupIds: own }, proxy(f, { phasesFail: true }))
  await scoped.loader.start()
  assert.equal(scoped.last().phases, null)
  assert.equal(scoped.last().phasesFailed, true)
  assert.equal(scoped.last().failed, false)
  assert.equal(scoped.last().sets.length, f.sets.filter((s) => own.includes(s.pg.id)).length)
  const anon = load(f, { entrants: 1024 }, proxy(f, { phasesFail: true }))
  await anon.loader.start()
  assert.deepEqual(anon.fake.calls, [['event-phases', null, 1], ['event-sets', null]])
  assert.equal(anon.last().loaded, 'all')
})

test('a capped load keeps its pages, and with the phase list its pools reload when picked', async () => {
  const f = fixture('major1024')
  const { loader, last, fake, states } = load(f, { entrants: 100 }, proxy(f, { partial: true }))
  await loader.start()
  assert.ok(states.some((s) => s.loading?.page === 1), 'pages paint as they land')
  assert.equal(last().partial, true)
  assert.deepEqual(fake.calls.map(([op]) => op), ['event-sets', 'event-phases'])
  assert.equal(last().loaded.size, 0)
})

test('a stopped loader stays quiet', async () => {
  const f = fixture('local16')
  const { loader, states } = load(f, { entrants: 16 })
  const pending = loader.start()
  loader.stop()
  await pending
  assert.equal(states.length, 0)
})
