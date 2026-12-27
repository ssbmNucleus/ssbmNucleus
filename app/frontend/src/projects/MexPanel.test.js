import assert from 'node:assert/strict'
import test from 'node:test'
import * as jsxRuntime from 'react/jsx-runtime'
import { flush, hookHarness, loadModule } from '../../../../tests/frontend/hookHarness.mjs'
import * as projectCatalog from './projectCatalog.js'

const stubs = (given) => new Proxy(given, { has: () => true, get: (all, name) => all[name] ?? {} })
const Selector = () => null
const Export = () => null

function find(tree, type) {
  if (Array.isArray(tree)) return tree.map((item) => find(item, type)).find(Boolean)
  if (!tree?.props) return undefined
  return tree.type === type ? tree : find(tree.props.children, type)
}

// The Install page with `open` loaded, driven through its jump prop as App.jsx drives it.
async function installPage(open) {
  const hooks = hookHarness()
  const state = { open, jump: null, opened: [], alerts: [], events: [] }
  const { default: MexPanel } = loadModule(new URL('./MexPanel.jsx', import.meta.url), stubs({
    react: hooks.react,
    'react/jsx-runtime': jsxRuntime,
    './projectCatalog': projectCatalog,
    './ProjectSelector': Selector,
    './export/IsoBuilder': Export,
    './characters/orderSaves': { orderSavesPending: () => false },
    './openProject': { openProject: async (path) => { state.opened.push(path); state.open = path } },
    '../shared/ui/appDialogs': { appAlert: (message, { title }) => state.alerts.push(title) },
    '../shared/transport/projectGeneration': { setProjectGeneration() {} },
    '../shared/transport/api': { api: { get: async (path) => path === '/status'
      ? { connected: true, projectLoaded: !!state.open, project: { path: state.open } } : { fighters: [], costumes: [] } } },
  }), {
    window: { addEventListener() {}, removeEventListener() {}, dispatchEvent: (event) => state.events.push(event.type) },
    requestAnimationFrame() {},
  })
  let tree
  const settle = async () => {
    for (let i = 0; i < 6; i++) {
      tree = hooks.render(() => MexPanel({ active: true, playEnabled: true, jump: state.jump, onJumpDone: () => { state.jump = null } }))
      await flush()
    }
  }
  const send = async (jump) => { state.jump = jump; await settle() }
  await settle()
  return { state, settle, send, picker: () => find(tree, Selector)?.props, exporting: () => find(tree, Export)?.props }
}

const A = 'C:\\p\\projects\\A\\project.mexproj'
const B = 'C:\\p\\projects\\B\\project.mexproj'

test('Edit mods opens its project over another one, and leaves an open one as it is', async () => {
  const page = await installPage(A)
  await page.send({ projectPath: A })
  assert.deepEqual(page.state.opened, [])
  await page.send({ projectPath: B })
  assert.deepEqual(page.state.opened, [B])
  assert.equal(page.state.jump, null)
  assert.equal(page.exporting(), undefined)
})

test('Add a game: a chosen project lands on Export, a created one on its Install page', async () => {
  for (const created of [false, true]) {
    for (const open of [A, null]) {
      const page = await installPage(open)
      await page.send({ addGame: true })
      assert.equal(page.picker().addingGame, true)
      page.state.open = B
      const done = page.picker().onProjectOpened(created ? { created } : undefined)
      await page.settle()
      await done
      page.picker()?.onClose?.()
      await page.settle()
      assert.equal(page.exporting()?.forUnlocked, created ? undefined : true)
      assert.deepEqual(page.state.events, [])
      assert.equal(page.picker(), undefined)
    }
  }
})

test('canceling Add a game goes back to Games', async () => {
  const page = await installPage(A)
  await page.send({ addGame: true })
  page.picker().onCancel()
  assert.deepEqual(page.state.events, ['nucleus:open-play'])
})

test('a running export is not closed by a jump', async () => {
  const page = await installPage(A)
  await page.send({ addGame: true })
  page.picker().onProjectOpened()
  await page.settle()
  page.exporting().busyRef.current = true
  await page.send({ projectPath: B })
  assert.deepEqual(page.state.opened, [])
  assert.deepEqual(page.state.alerts, ['Project busy'])
  assert.ok(page.exporting())
})
