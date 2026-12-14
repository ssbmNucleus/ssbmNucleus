import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { transformSync } from 'esbuild'
import * as scroll from './comboMovesScroll.js'

const { createWheelGestures, NO_EDGES, sameEdges, scrollEdges, wheelScrollDelta } = scroll

test('a chain that fits has no clipped sides; a long one fades only where chips are hidden', () => {
  assert.deepEqual(scrollEdges({ scrollLeft: 0, scrollWidth: 300, clientWidth: 300 }), NO_EDGES)
  assert.deepEqual(scrollEdges({ scrollLeft: 0, scrollWidth: 300.5, clientWidth: 300 }), NO_EDGES)
  assert.deepEqual(scrollEdges({ scrollLeft: 0, scrollWidth: 600, clientWidth: 300 }),
    { scrollable: true, start: false, end: true })
  assert.deepEqual(scrollEdges({ scrollLeft: 120, scrollWidth: 600, clientWidth: 300 }),
    { scrollable: true, start: true, end: true })
  assert.deepEqual(scrollEdges({ scrollLeft: 299.6, scrollWidth: 600, clientWidth: 300 }),
    { scrollable: true, start: true, end: false })
  assert.ok(sameEdges(NO_EDGES, { scrollable: false, start: false, end: false }))
  assert.ok(!sameEdges(NO_EDGES, { scrollable: true, start: false, end: true }))
})

test('a vertical wheel scrolls a long chain sideways until an end, then the page has it', () => {
  const box = { scrollLeft: 0, scrollWidth: 600, clientWidth: 300 }
  const wheel = (deltaY, extra = {}) => ({ deltaX: 0, deltaY, deltaMode: 0, shiftKey: false, ctrlKey: false, ...extra })
  assert.equal(wheelScrollDelta(wheel(100), box), 100)
  assert.equal(wheelScrollDelta(wheel(-100), box), 0) // already at the start
  assert.equal(wheelScrollDelta(wheel(-100), { ...box, scrollLeft: 150 }), -100)
  assert.equal(wheelScrollDelta(wheel(100), { ...box, scrollLeft: 300 }), 0) // at the end
  assert.equal(wheelScrollDelta(wheel(3, { deltaMode: 1 }), box), 48) // lines
  assert.equal(wheelScrollDelta(wheel(100), { ...box, scrollWidth: 300 }), 0) // fits
  assert.equal(wheelScrollDelta(wheel(100, { shiftKey: true }), box), 0) // native sideways
  assert.equal(wheelScrollDelta(wheel(100, { ctrlKey: true }), box), 0) // zoom
  assert.equal(wheelScrollDelta(wheel(10, { deltaX: 40 }), box), 0) // trackpad swipe
})

test('a wheel gesture stays with what it started over', () => {
  const g = createWheelGestures(200)
  const strip = {}
  g.note(null, 1000) // page scroll starts elsewhere
  g.note(strip, 1050) // ...and glides over the strip
  assert.ok(!g.owns(strip))
  g.note(strip, 1500) // a fresh gesture on the strip
  assert.ok(g.owns(strip))
  g.note(null, 1600) // it keeps the gesture as the pointer leaves
  assert.ok(g.owns(strip))
})

test('the move strip renders the same chips, with no scroll state before it is measured', () => {
  const source = readFileSync(new URL('./ComboMoves.jsx', import.meta.url), 'utf8')
  const code = transformSync(source, { loader: 'jsx', format: 'cjs', jsx: 'automatic' }).code
  const output = { exports: {} }
  const require = createRequire(import.meta.url)
  const deps = {
    '../../shared/data/meleeNames': { moveName: (id) => `M${id}` },
    './comboMovesScroll': scroll,
  }
  new Function('require', 'module', 'exports', code)((id) => deps[id] || require(id), output, output.exports)
  const html = renderToStaticMarkup(React.createElement(output.exports.default, {
    moves: [{ move_id: 1, hits: 1 }, { move_id: 2, hits: 3 }],
    title: 'M1 → M2 ×3',
  }))
  assert.match(html, /^<div class="combo-seq hide-scrollbar" title="M1 → M2 ×3">/)
  assert.match(html, /class="combo-seq-track"/)
  assert.equal((html.match(/class="combo-move"/g) || []).length, 2)
  assert.equal((html.match(/class="combo-seq-arrow"/g) || []).length, 1)
  assert.match(html, /M2<span class="combo-move-hits">×3<\/span>/)
  assert.doesNotMatch(html, /is-/)
})
