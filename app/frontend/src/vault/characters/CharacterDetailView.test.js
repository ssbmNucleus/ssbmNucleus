import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { parse } from '@babel/parser'

const source = readFileSync(new URL('./CharacterDetailView.jsx', import.meta.url), 'utf8')
const styles = readFileSync(new URL('../extras/ExtrasPage.css', import.meta.url), 'utf8')

test('the skin grid and its pinned navigation row share the detail container', () => {
  const ast = parse(source, { sourceType: 'module', plugins: ['jsx'] })
  const view = ast.program.body.find(node => node.type === 'ExportDefaultDeclaration').declaration
  const viewer = view.body.body.at(-1).argument
  const detail = viewer.children.find(node => node.type === 'JSXElement')
  const [header, grid] = detail.children.filter(node => node.type === 'JSXElement')
  const headerSource = source.slice(header.start, header.end)
  assert.match(headerSource, /className="character-header character-header--sticky"/)
  assert.match(headerSource, /onBack\(\)/)
  assert.match(headerSource, /<h2[^>]*>\{selectedCharacter\}<\/h2>/)
  assert.match(headerSource, /<VaultSortControl\b/)
  assert.match(source.slice(grid.start, grid.openingElement.end), /skins-grid/)
})

test('the navigation row sticks to the top edge with an opaque background', () => {
  const rule = styles.match(/\.character-header--sticky\s*\{([^}]+)\}/)
  assert.ok(rule)
  assert.match(rule[1], /position:\s*sticky;/)
  assert.match(rule[1], /(?:^|\s)top:\s*0;/)
  assert.match(rule[1], /background:\s*var\(--color-bg-base\);/)
})
