import assert from 'node:assert/strict'
import test from 'node:test'
import {
  nearbyRequests, nearbyTournaments, nextNearbyPage, readNearbySettings, saveNearbySettings,
} from './nearbyEventData.js'

test('location is opt-in, saved locally, and capped at four extra areas', () => {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  const stored = new Map()
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: {
    getItem: key => stored.get(key), setItem: (key, value) => stored.set(key, value),
  } })
  try {
    const initial = readNearbySettings()
    assert.equal(initial.country, 'US')
    assert.equal(initial.addrState, '')
    assert.deepEqual(nearbyRequests(initial), [])
    assert.deepEqual(nearbyRequests(saveNearbySettings({ ...initial, confirmed: true })), [])
    saveNearbySettings({
      country: 'US', addrState: 'MD', confirmed: true, when: 'recent', online: 'online',
      nearby: ['VA', 'PA', 'NC', 'DE', 'NJ', 'VA', 'MD', 'ON'],
    })
    const request = { op: 'tournaments', countryCode: 'US', when: 'recent', online: 'online', perPage: 25 }
    assert.deepEqual(nearbyRequests(readNearbySettings()), ['MD', 'DE', 'NC', 'NJ', 'PA']
      .map(addrState => ({ ...request, addrState })))
    assert.deepEqual(nearbyRequests(saveNearbySettings({ country: 'CA', addrState: 'ON', confirmed: true })),
      [{ ...request, countryCode: 'CA', addrState: 'ON', when: 'upcoming', online: 'in-person' }])
    saveNearbySettings({ country: 'JP', addrState: 'MD', confirmed: true, online: 'any', nearby: ['VA'] })
    assert.deepEqual(nearbyRequests(readNearbySettings()), [{ ...request, countryCode: 'JP', when: 'upcoming', online: 'any' }])
  } finally {
    if (original) Object.defineProperty(globalThis, 'localStorage', original)
    else delete globalThis.localStorage
  }
})

test('paging obeys each location total and stops at page ten', () => {
  assert.equal(nextNearbyPage([]), 1)
  assert.equal(nextNearbyPage([{ total_pages: 3 }]), 2)
  assert.equal(nextNearbyPage([{ total_pages: 1 }]), null)
  const pages = Array.from({ length: 9 }, () => ({ total_pages: 20 }))
  assert.equal(nextNearbyPage(pages), 10)
  assert.equal(nextNearbyPage([...pages, pages[0]]), null)
})

test('results join locations, sort by date, and keep only selectable Melee events', () => {
  const tournament = { id: 1, name: 'Harborline Open', slug: 'tournament/harborline-open', start_at: 100, events: [
    { id: 11, name: 'Melee Singles', slug: 'melee-singles', num_entrants: 64 },
    { id: 12, name: 'Doubles', slug: 'tournament/harborline-open/event/team-bracket', videogame_id: 1, num_entrants: 12 },
    { id: 13, name: 'Ultimate Singles', slug: 'ultimate-singles', videogame_id: 1386 },
  ] }
  const later = { ...tournament, id: 2, name: 'Melee Monday', start_at: 200, events: [{ id: 21, name: 'Singles' }] }
  const excluded = { ...tournament, id: 3, events: [tournament.events[2]] }
  const pages = [[{ tournaments: [later, excluded, tournament] }], [{ tournaments: [tournament] }]]
  const upcoming = nearbyTournaments(pages, 'upcoming')
  assert.deepEqual(upcoming.map(result => result.id), [1, 2])
  assert.deepEqual(upcoming[0].events.map(event => [event.id, event.slug, event.entrants]), [
    ['11', 'tournament/harborline-open/event/melee-singles', 64],
    ['12', 'tournament/harborline-open/event/team-bracket', 12],
  ])
  assert.equal(upcoming[1].events[0].slug, null)
  const recent = nearbyTournaments(pages, 'recent')
  assert.deepEqual(recent.map(result => result.id), [2, 1])
  assert.equal(recent[0].events[0].upcoming, false)
})
