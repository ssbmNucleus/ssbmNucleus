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
  '../shared/ui/HexagonLoader': () => null,
  '../shared/audio/sounds': {},
  '../shared/config/config.js': { API_URL: 'http://127.0.0.1:5000/api/mex' },
  './lib/imageDownload.js': {},
  './PosePicker': () => null,
}
const module = { exports: {} }
new Function('require', 'module', 'exports', code)(
  name => stubs[name] ?? (name.endsWith('.css') ? {} : require(name)), module, module.exports,
)
const EditModal = module.exports.default

test('the skin editor shows the desktop file action for Vault skins', t => {
  const oldWindow = globalThis.window
  globalThis.window = { electron: { revealVaultSkin() {} } }
  t.after(() => {
    if (oldWindow === undefined) delete globalThis.window
    else globalThis.window = oldWindow
  })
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
