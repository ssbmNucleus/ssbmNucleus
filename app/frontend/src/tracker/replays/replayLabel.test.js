import test from 'node:test'
import assert from 'node:assert/strict'
import { replayName, comboName } from './replayLabel.js'

test('offline labels keep the actual ports, even for a mirror or CPU', () => {
  const game = { players: [{ port: 2, character: 2 }, { port: 4, character: 2, type: 1 }] }
  assert.equal(replayName(game), 'Offline · P2 Fox vs P4 Fox (CPU)')
  assert.equal(comboName({ game, port: 4, opp_port: 2, character: 2, opp_character: 2 }),
    'Offline · P4 Fox (CPU) vs P2 Fox')
})

test('a single connect code still identifies an online game', () => {
  const game = { players: [{ port: 1, character: 2 }, { port: 2, character: 9, code: 'ABC#1' }] }
  assert.equal(replayName(game), 'Fox vs Marth')
  assert.equal(comboName({ game, character: 9, opp_character: 2 }), 'Marth vs Fox')
})
