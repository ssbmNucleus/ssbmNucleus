import assert from 'node:assert/strict'
import test from 'node:test'
import { luckyStartggEvent, matchesStartggEvent, startggEventFromInput } from './startggEvent.js'

const slug = 'tournament/harborline-open-8/event/melee-singles'
const singles = { id: 1049210, slug, name: 'Melee Singles' }

test('matches an explicit start.gg event ID across number and string payloads', () => {
  const identity = luckyStartggEvent({ id: '48210', externalIds: { startggEventId: '1049210' } })
  assert.equal(matchesStartggEvent(singles, identity), true)
  assert.equal(matchesStartggEvent(singles, { ...identity, id: '1049211', slug }), false)
})

test('matches a full event slug and never matches a tournament slug or a name', () => {
  const identity = luckyStartggEvent({ url: `https://www.start.gg/${slug}/brackets` })
  assert.equal(matchesStartggEvent(singles, identity), true)
  assert.equal(matchesStartggEvent(singles, { slug: 'tournament/harborline-open-8', name: singles.name }), false)
  assert.equal(luckyStartggEvent({ name: singles.name, slug: 'melee-singles', id: singles.id }), null)
  assert.equal(luckyStartggEvent({ url: `https://start.gg.example/${slug}` }), null)
  assert.deepEqual(startggEventFromInput(`https://start.gg/${slug}`), { id: null, slug })
})

test('combines tournament and event slug fields when the provider is start.gg', () => {
  const event = { slug: 'melee-singles', tournament: { slug: 'harborline-open-8', source: 'STARTGG' } }
  assert.equal(matchesStartggEvent(singles, luckyStartggEvent(event)), true)
  assert.equal(luckyStartggEvent({ ...event, tournament: { ...event.tournament, source: 'PARRYGG' } }), null)
})
