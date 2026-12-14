import test from 'node:test'
import assert from 'node:assert/strict'
import { clipPick, overrideCount, setClipPick, setProjectPick } from './looks.js'

const project = { characters: { 2: 'fox-blue' }, stages: { 31: 'bf-night' } }

test('a clip shows the project skin until it sets its own, and Vanilla is a choice of its own', () => {
  assert.deepEqual(clipPick(project, undefined, 'character', 2), { value: 'fox-blue', inherited: true })
  assert.deepEqual(clipPick(project, undefined, 'stage', 31), { value: 'bf-night', inherited: true })
  let own = setClipPick(undefined, 'character', 2, '')
  assert.deepEqual(own, { characters: { 2: '' } })
  assert.deepEqual(clipPick(project, own, 'character', 2), { value: '', inherited: false })
  own = setClipPick(own, 'stage', 31, 'bf-day')
  assert.equal(overrideCount(own), 2)
  assert.deepEqual(clipPick(project, own, 'stage', 31), { value: 'bf-day', inherited: false })
  // back to the project's choice: nothing left to save on the clip
  own = setClipPick(setClipPick(own, 'character', 2, null), 'stage', 31, null)
  assert.equal(own, undefined)
})

test('the project defaults drop a pick set back to Vanilla', () => {
  const next = setProjectPick(project, 'character', 20, 'falco-gold')
  assert.deepEqual(next.characters, { 2: 'fox-blue', 20: 'falco-gold' })
  assert.deepEqual(setProjectPick(next, 'character', 2, '').characters, { 20: 'falco-gold' })
  assert.deepEqual(setProjectPick(undefined, 'stage', 32, 'fd-x'), { characters: {}, stages: { 32: 'fd-x' } })
})
