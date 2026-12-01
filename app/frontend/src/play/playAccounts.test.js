import test from 'node:test'
import assert from 'node:assert/strict'
import {
  ADD_HELP, BUSY_REASON, accountMenu, accountName, checkResult, forgetQuestion,
} from './playAccounts.js'

const fox = { id: 'aaa', displayName: 'Fox Fixture', connectCode: 'FOX#123' }
const falco = { id: 'bbb', displayName: 'Falco Fixture', connectCode: 'FALC#456' }
const marth = { id: 'ccc', displayName: null, connectCode: 'MRTH#789' }
const answer = (active, accounts, more = {}) => ({
  active, accounts: accounts.map((a) => ({ ...a, active: a.id === active?.id })), chosen: false, busy: false,
  busyReason: null, ...more,
})

test('before the first answer the line is loading and nothing can be switched', () => {
  assert.deepEqual(accountMenu(null), { state: 'loading', current: null, others: [], canSwitch: false, reason: null })
})

test('no account anywhere: the line says how to get one', () => {
  const menu = accountMenu(answer(null, []))
  assert.equal(menu.state, 'none')
  assert.equal(menu.current, null)
  assert.deepEqual(menu.others, [])
})

test('one account: it is the current one and there is nothing to switch to', () => {
  const menu = accountMenu(answer(fox, [fox]))
  assert.equal(menu.state, 'ready')
  assert.deepEqual(menu.current, { id: 'aaa', name: 'Fox Fixture', code: 'FOX#123' })
  assert.deepEqual(menu.others, [])
  assert.equal(menu.canSwitch, true)
  assert.equal(menu.reason, null)
})

test('the other remembered accounts are listed by name, never the current one', () => {
  const menu = accountMenu(answer(fox, [fox, marth, falco]))
  assert.deepEqual(menu.others.map((a) => a.name), ['Falco Fixture', 'MRTH#789'])
  assert.ok(!menu.others.some((a) => a.id === fox.id))
})

test('an account with no display name goes by its connect code', () => {
  assert.equal(accountName(marth), 'MRTH#789')
  assert.equal(accountName(fox), 'Fox Fixture')
  assert.equal(accountName({}), 'Signed in')
})

test('remembered accounts but none in use: the user picks one', () => {
  const menu = accountMenu(answer(null, [fox, falco]))
  assert.equal(menu.state, 'pick')
  assert.equal(menu.others.length, 2)
  assert.equal(menu.canSwitch, true)
})

test('switching is off while a game runs, with one line saying why', () => {
  const fromPage = accountMenu(answer(fox, [fox, falco]), { running: true })
  assert.equal(fromPage.canSwitch, false)
  assert.equal(fromPage.reason, BUSY_REASON)
  const fromAnswer = accountMenu(answer(fox, [fox, falco], { busy: true, busyReason: 'Close the game to switch accounts.' }))
  assert.equal(fromAnswer.canSwitch, false)
  assert.equal(fromAnswer.reason, 'Close the game to switch accounts.')
  // The current account and the list still show.
  assert.equal(fromPage.current.name, 'Fox Fixture')
  assert.equal(fromPage.others.length, 1)
})

test('nothing can be switched while a switch is under way, and no reason is shown for that', () => {
  const menu = accountMenu(answer(fox, [fox, falco]), { working: true })
  assert.equal(menu.canSwitch, false)
  assert.equal(menu.reason, null)
})

test('check again says what it found', () => {
  const before = answer(fox, [fox])
  assert.match(checkResult(before, answer(fox, [fox])), /^No new account yet\./)
  assert.equal(checkResult(before, answer(fox, [fox, falco])), 'Added Falco Fixture. Choose it above to play as it.')
  assert.equal(checkResult(before, answer(fox, [fox, falco, marth])), 'Added 2 accounts. Choose one above to play as it.')
  assert.match(checkResult(null, answer(null, [])), /^No new account yet\./)
})

test('the add-account help is the two plain steps', () => {
  assert.equal(ADD_HELP, 'Sign in to the other account in the Slippi Launcher and press Play once, then come back here.')
})

test('forgetting asks first and says the Slippi Launcher is left alone', () => {
  const question = forgetQuestion({ id: 'bbb', name: 'Falco Fixture', code: 'FALC#456' })
  assert.match(question, /^Forget Falco Fixture \(FALC#456\)\?/)
  assert.match(question, /Your Slippi Launcher is not changed/)
  assert.match(forgetQuestion({ id: 'ccc', name: 'MRTH#789', code: 'MRTH#789' }), /^Forget MRTH#789\? /)
})
