import assert from 'node:assert/strict'
import test from 'node:test'
import { countsUnder, openingSource, pickSource, pickedSource, unmarkedNote } from './statsSource.js'

const seat = (port, code = null) => ({ port, code, type: 0, character: 2 })
const online = { players: [seat(1, 'ME#1'), seat(2, 'YOU#2')], user_port: 1 }
const marked = { players: [seat(1), seat(2)], user_port: 2 }
const unmarked = { players: [seat(1), seat(2)], user_port: null }

test('each choice counts its own games, and nobody marked never counts', () => {
  const counts = (source) => [online, marked, unmarked].map((g) => countsUnder(source, g))
  assert.deepEqual(counts('online'), [true, false, false])
  assert.deepEqual(counts('offline'), [false, true, false])
  assert.deepEqual(counts('all'), [true, true, false])
})

test('Stats opens on Online unless that is empty and marked offline games are not', () => {
  assert.equal(openingSource(12, 300), 'online')
  assert.equal(openingSource(0, 0), 'online')
  assert.equal(openingSource(0, 300), 'offline')
})

test('the choice is remembered, a stranger value is not taken, and no storage is fine', () => {
  const kept = new Map()
  assert.equal(pickedSource(), null)
  pickSource('all') // no localStorage here: nothing to keep, nothing thrown
  globalThis.localStorage = { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, v) }
  try {
    assert.equal(pickedSource(), null)
    pickSource('all')
    assert.equal(pickedSource(), 'all')
    pickSource('wii')
    assert.equal(pickedSource(), null)
  } finally { delete globalThis.localStorage }
})

test('the note reads right for none, one and many', () => {
  assert.equal(unmarkedNote(0), '')
  assert.match(unmarkedNote(1), /^1 offline game has nobody marked/)
  assert.match(unmarkedNote(300), /^300 offline games have nobody marked/)
})
