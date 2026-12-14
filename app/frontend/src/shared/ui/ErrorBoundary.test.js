// The boundary that keeps one part of the window from blanking the rest (issue 110). Server rendering does not run
// boundaries, so its three decisions are checked directly: a throw is caught, another subject is tried again,
// and a caught throw draws the fallback.
import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { transformSync } from 'esbuild'

const compiled = transformSync(readFileSync(new URL('./ErrorBoundary.jsx', import.meta.url), 'utf8'),
  { loader: 'jsx', format: 'cjs', jsx: 'automatic' }).code
const module = { exports: {} }
new Function('require', 'module', 'exports', compiled)(createRequire(import.meta.url), module, module.exports)
const ErrorBoundary = module.exports.default

test('a throw is caught as an error to show', () => {
  const error = new Error('files.filter is not a function')
  assert.deepEqual(ErrorBoundary.getDerivedStateFromError(error), { error })
  assert.ok(ErrorBoundary.getDerivedStateFromError(undefined).error instanceof Error)
})

test('another subject (another chat, an updated message) is tried again', () => {
  const failed = { error: new Error('x'), key: 'chat-1' }
  assert.equal(ErrorBoundary.getDerivedStateFromProps({ resetKey: 'chat-1' }, failed), null)
  assert.deepEqual(ErrorBoundary.getDerivedStateFromProps({ resetKey: 'chat-2' }, failed), { error: null, key: 'chat-2' })
})

test('a caught throw draws the fallback, with a way to try again', () => {
  const seen = []
  const boundary = new ErrorBoundary({ resetKey: 1, children: 'the chat', fallback: (error, reset) => {
    seen.push([error.message, typeof reset]); return 'fallback'
  } })
  assert.equal(boundary.render(), 'the chat')
  boundary.state = { ...boundary.state, error: new Error('broken') }
  assert.equal(boundary.render(), 'fallback')
  assert.deepEqual(seen, [['broken', 'function']])
  boundary.props = { ...boundary.props, fallback: undefined }
  assert.equal(boundary.render(), null)
})
