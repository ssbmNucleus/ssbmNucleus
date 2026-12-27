import test from 'node:test'
import assert from 'node:assert/strict'
import { practiceParam, practiceShown, setPracticeShown } from './practiceGames.js'
import { isPractice } from './replayLabel.js'

const seats = (...types) => types.map((type, i) => ({ port: i + 1, character: 2, type }))

// The same games as tests/backend/console_replays.py (PRACTICE, TOGETHER).
test('practice is a CPU in any port, or fewer than two people', () => {
  for (const types of [[0, 1], [1, 1], [0, 0, 1], [0]]) assert.equal(isPractice(seats(...types)), true, `${types}`)
  for (const types of [[0, 0], [0, 0, 0, 0], []]) assert.equal(isPractice(seats(...types)), false, `${types}`)
  // rows synced before the type was kept
  assert.equal(isPractice([{ port: 1 }, { port: 2 }]), false)
})

test('the switch is off until turned on, then remembered', (t) => {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  t.after(() => original ? Object.defineProperty(globalThis, 'localStorage', original) : delete globalThis.localStorage)
  const values = new Map()
  const use = (value) => Object.defineProperty(globalThis, 'localStorage', { configurable: true, value })
  use({ getItem: (k) => values.get(k) ?? null, setItem: (k, v) => values.set(k, v) })
  assert.deepEqual([practiceShown(), practiceParam()], [false, ''])
  setPracticeShown(true)
  assert.deepEqual([practiceShown(), practiceParam()], [true, '1'])
  setPracticeShown(false)
  assert.deepEqual([practiceShown(), practiceParam()], [false, ''])
  use({ getItem() { throw new Error('blocked') }, setItem() { throw new Error('blocked') } })
  setPracticeShown(true)
  assert.equal(practiceShown(), false)
})
