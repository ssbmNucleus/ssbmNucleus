import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import test from 'node:test'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { transformSync } from 'esbuild'

const require = createRequire(import.meta.url)
const source = readFileSync(new URL('./EditModal.jsx', import.meta.url), 'utf8')
const { code } = transformSync(source, { loader: 'jsx', format: 'cjs', jsx: 'automatic' })
const stubs = {
  '../shared/viewer/InGameTestPanel': {},
  '../shared/audio/sounds': {},
  '../shared/config/config.js': { API_URL: 'http://127.0.0.1:5000/api/mex' },
  './lib/imageDownload.js': {},
  './PortraitRetake': () => null,
  './SkinSoundPack': ({ skin, ActionButton, disabled }) =>
    React.createElement(ActionButton, { label: 'Sound pack for ' + skin.id, disabled }),
}
const module = { exports: {} }
new Function('require', 'module', 'exports', code)(
  name => stubs[name] ?? (name.endsWith('.css') ? {} : require(name)), module, module.exports,
)
const EditModal = module.exports.default

function mockWindow(t, value) {
  const oldWindow = globalThis.window
  globalThis.window = value
  t.after(() => {
    if (oldWindow === undefined) delete globalThis.window
    else globalThis.window = oldWindow
  })
}

test('only supported saved costumes offer Edit model alongside Edit Textures', t => {
  mockWindow(t, {})
  const render = (type, id, onEditModel, deleting = false) => renderToStaticMarkup(React.createElement(EditModal, {
    show: true, editingItem: { type, data: { character: 'Fox', id, color: 'Blue' } }, editName: 'Blue',
    onStartSkinCreator() {}, onEditModel, deleting,
  }))
  const edit = () => {}
  assert.match(render('costume', 'blue', edit), /Edit Textures.*Edit model/)
  const buttons = render('costume', 'blue', edit, true).split('<button ')
  assert.match(buttons.find(button => button.includes('Edit model')), /disabled/)
  assert.doesNotMatch(render('costume', 'blue'), /Edit model/)
  assert.doesNotMatch(render('costume', null, edit), /Edit model/)
  assert.doesNotMatch(render('stage', 'blue', edit), /Edit model/)
})

test('the costume menu passes the selected skin and locks its sound controls during export', t => {
  mockWindow(t, {})
  const render = (type, exporting) => renderToStaticMarkup(React.createElement(EditModal, {
    show: true, editingItem: { type, data: { character: 'Fox', id: 'fox-blue' } }, editName: 'Blue',
    onStartSkinCreator() {}, onEditModel() {}, exporting,
  }))
  assert.match(render('costume', false), /Sound pack for fox-blue.*Edit Textures.*Edit model/)
  const buttons = render('costume', true).split('<button ')
  assert.match(buttons.find(button => button.includes('Sound pack for fox-blue')), /disabled/)
  assert.doesNotMatch(render('stage', false), /Sound pack/)
})

test('the skin editor shows the desktop file action for Vault skins', t => {
  mockWindow(t, { electron: { revealVaultSkin() {} } })
  const render = (type, data) => renderToStaticMarkup(React.createElement(EditModal, {
    show: true, editingItem: { type, data }, editName: 'Blue',
  }))

  for (const character of ['Fox', 'custom_characters/demo/skins', 'custom_characters/demo/costumes']) {
    assert.match(render('costume', { character, id: 'blue', color: 'Blue' }), /Show in Folder<\/button>/)
  }
  assert.doesNotMatch(render('stage', { id: 'blue', name: 'Blue' }), /Show in Folder/)
  delete window.electron
  assert.doesNotMatch(render('costume', { character: 'Fox', id: 'blue', color: 'Blue' }), /Show in Folder/)
})
