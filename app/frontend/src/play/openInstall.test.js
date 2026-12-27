import assert from 'node:assert/strict'
import test from 'node:test'
import * as jsxRuntime from 'react/jsx-runtime'
import { flush, hookHarness, loadModule } from '../../../../tests/frontend/hookHarness.mjs'
import * as projectCatalog from '../projects/projectCatalog.js'

const stubs = (given) => new Proxy(given, { has: () => true, get: (all, name) => all[name] ?? {} })

// A picker that knows one managed and one external project, and a backend that knows which file is the card's.
function games({ source, answers = [], files = [] }) {
  const seen = { known: [], asked: [] }
  const api = {
    get: async () => ({ projects: [{ path: 'C:\\data\\projects\\Mine\\project.mexproj' }] }),
    post: async (path, { known }) => {
      assert.equal(path, '/api/play/shelf/abc/project')
      seen.known.push(known)
      return { projectPath: known.includes(source) ? source : null }
    },
  }
  globalThis.localStorage = {
    getItem: (key) => key === 'mex_external_projects' ? JSON.stringify([{ path: 'E:\\builds\\a.mexproj' }]) : null, setItem() {},
  }
  const { findProject } = loadModule(new URL('./openInstall.js', import.meta.url), {
    '../shared/transport/api': { api },
    '../shared/ui/appDialogs': { appConfirm: async (message, { title }) => { seen.asked.push(title); return answers.shift() ?? false } },
    '../projects/projectCatalog': projectCatalog,
  }, { window: { electron: { openProjectDialog: async () => files.shift() ?? null } } })
  return { seen, find: () => findProject({ id: 'abc', name: 'My game' }) }
}

test('Edit mods looks through every project the picker lists before asking', async () => {
  const { find, seen } = games({ source: 'E:\\builds\\a.mexproj' })
  assert.equal(await find(), 'E:\\builds\\a.mexproj')
  assert.deepEqual(seen.known[0].toSorted(), ['C:\\data\\projects\\Mine\\project.mexproj', 'E:\\builds\\a.mexproj'])
  assert.deepEqual(seen.asked, [])
})

test('a chosen file that is another project is refused, and the right one is accepted', async () => {
  const { find, seen } = games({ source: 'F:\\moved\\b.mexproj', answers: [true, true], files: ['F:\\other.mexproj', 'F:\\moved\\b.mexproj'] })
  assert.equal(await find(), 'F:\\moved\\b.mexproj')
  assert.deepEqual(seen.asked, ['Project not found', 'That is a different project'])
  assert.deepEqual(seen.known.slice(1), [['F:\\other.mexproj'], ['F:\\moved\\b.mexproj']])
})

test('canceling the question or the file dialog opens nothing', async () => {
  for (const answers of [[false], [true]]) {
    assert.equal(await games({ source: 'gone', answers }).find(), null)
  }
})

test('only an exported project offers Edit mods, and it hands over the project it found', async () => {
  const menuOf = (entry) => {
    const hooks = hookHarness()
    const opened = []
    const { EntryMenu } = loadModule(new URL('./EntryActions.jsx', import.meta.url), stubs({
      react: hooks.react,
      'react/jsx-runtime': jsxRuntime,
      '../shared/hooks/useClickOutside': { useClickOutside() {} },
      './openInstall': { findProject: async () => 'found.mexproj' },
    }), { requestAnimationFrame() {} })
    const render = () => hooks.render(() => EntryMenu({
      entry, onError() {}, onEditMods: (path) => opened.push(path), onInstalledSkins() {},
    }))
    const menu = (tree) => tree.props.children[0].props.children
    menu(render())[0].props.onClick()
    const items = menu(render())[1].props.children.map((row) => row.props.children.props)
    return { items: Object.fromEntries(items.map((item) => [item.children, item.onClick])), opened }
  }
  assert.ok(!('Edit mods' in menuOf({ id: 'retail', builtin: true, name: 'Nucleus Unlocked' }).items))
  const { items, opened } = menuOf({ id: 'abc', name: 'My game' })
  assert.equal(Object.keys(items)[0], 'Edit mods')
  items['Edit mods']()
  await flush()
  assert.deepEqual(opened, ['found.mexproj'])
})
