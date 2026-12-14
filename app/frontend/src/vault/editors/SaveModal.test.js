import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import test from 'node:test'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { transformSync } from 'esbuild'

const require = createRequire(import.meta.url)
const { code } = transformSync(readFileSync(new URL('./SaveModal.jsx', import.meta.url), 'utf8'),
  { loader: 'jsx', format: 'cjs', jsx: 'automatic' })
const mod = { exports: {} }
new Function('require', 'module', 'exports', code)(
  name => name.endsWith('/sounds') ? {} : require(name), mod, mod.exports)
const render = props => renderToStaticMarkup(React.createElement(mod.exports.default, { skinName: 'Copy', ...props }))
const skinEdit = { revision: 'original', name: 'Midnight' }

test('the new skin name gets focus and overwrite identifies the original separately', () => {
  const html = render({ skinEdit })
  assert.match(html, /<input [^>]*autoFocus[^>]*value="Copy"/i)
  assert.match(html, /Save as new skin.*Midnight.*Save over this skin/)
  assert.doesNotMatch(html, /Undo last save/)
  const empty = render({ skinEdit, skinName: ' ' })
  assert.match(empty, /disabled="">Save as new skin/)
  assert.doesNotMatch(empty, /disabled="">Save over this skin/)
})

test('only a matching backup offers Undo on save and reopen', () => {
  const saved = { ...skinEdit, can_undo: true }
  assert.match(render({ skinEdit: saved, savedOver: true }), /Skin saved.*Undo last save/)
  assert.match(render({ skinEdit: saved }), /Undo last save.*Save over this skin/)
  assert.match(render({ skinEdit: saved, isSaving: true }), /disabled="">Undo last save.*disabled="">Save over this skin/)
})

test('vanilla and protected skins explain copy-only, stages keep their own save', () => {
  const vanilla = render({})
  const pack = render({ skinEdit: { reason: 'Read-only pack' } })
  assert.match(vanilla, /Save as new skin.*Vanilla costumes are read-only/)
  assert.match(pack, /Save as new skin.*Read-only pack/)
  assert.doesNotMatch(vanilla + pack, /Save over|Undo last save/)
  const stage = render({ itemLabel: 'stage' })
  assert.match(stage, /Stage name.*>Save<\/button>/)
  assert.doesNotMatch(stage, /Save over|Save as new skin|read-only/)
})
