import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { renderToStaticMarkup } from 'react-dom/server'
import { jsx } from 'react/jsx-runtime'
import { transformSync } from 'esbuild'
import * as shelfAdd from '../../shared/jobs/shelfAdd.js'

test('Export renders Add Unlocked Game and clicking it chooses the project export', () => {
  const require = createRequire(import.meta.url)
  const source = readFileSync(new URL('./ExportHome.jsx', import.meta.url), 'utf8')
  const compiled = transformSync(source, { loader: 'jsx', format: 'cjs', jsx: 'automatic' }).code
  const module = { exports: {} }
  const buttons = new Map()
  new Function('require', 'module', 'exports', compiled)(name => {
    if (name === './ExportHome.css') return {}
    if (name === './MeleeUnlockedCard') return () => 'Fighter plugins'
    if (name === '../../shared/jobs/shelfAdd') return shelfAdd
    if (name === 'react/jsx-runtime') {
      return {
        ...require(name),
        jsx(type, props, key) {
          if (type === 'button' && typeof props.children === 'string') {
            buttons.set(props.children, props.onClick)
          }
          return jsx(type, props, key)
        },
      }
    }
    return require(name)
  }, module, module.exports)
  const actions = []
  const render = unlockedFighters => renderToStaticMarkup(jsx(module.exports.default, {
    unlockedFighters,
    name: 'Custom Game', iso: { open: false }, patch: { open: false },
    shelf: { open: true, name: 'Shelf Game', description: 'My mods' },
    onAddUnlockedProject: () => actions.push('project'),
  }))
  assert.match(render(true), /Fighter plugins/)
  const html = render()
  assert.doesNotMatch(html, /Fighter plugins/)
  assert.match(html, /<button[^>]+>Add Unlocked Game<\/button>/)
  assert.equal((html.match(/class="export-option-main"/g) || []).length, 3)
  assert.match(html, /Name, description and cover/)
  assert.match(html, /id="shelf-name"[^>]+value="Shelf Game"/)
  assert.match(html, /id="shelf-description"[^>]*>My mods<\/textarea>/)
  assert.match(html, /Cover picture/)
  buttons.get('Add Unlocked Game')()
  assert.deepEqual(actions, ['project'])
})
