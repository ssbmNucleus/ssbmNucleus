import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { transformSync } from 'esbuild'
import { hookHarness } from '../../../../tests/frontend/hookHarness.mjs'
import * as navigation from './settingsNavigation.js'

const options = { assistant: true, tracker: true, unlocked: true, record: false }
const tabs = navigation.settingsTabs(options)

test('the header opens the settings tab of the current mode', () => {
  for (const [mode, tab, section] of [
    ['nucleus', 'nucleus', 'nucleus'],
    ['nucleome', 'tracker', 'replays'],
    ['play', 'unlocked', 'unlocked'],
  ]) {
    assert.deepEqual(navigation.resolveSettingsSection(mode, null, tabs), { tab, section })
  }
})

test('every settings destination opens from every mode, including the legacy Patreon link', () => {
  const links = {
    general: ['general', 'general'],
    setup: ['setup', 'setup'],
    patreon: ['account', 'account'],
    account: ['account', 'account'],
    storage: ['storage', 'storage'],
    nucleus: ['nucleus', 'nucleus'],
    ai: ['nucleus', 'ai'],
    tracker: ['tracker', 'replays'],
    replays: ['tracker', 'replays'],
    tournaments: ['account', 'account'],
    cloud: ['tracker', 'cloud'],
    unlocked: ['unlocked', 'unlocked'],
  }
  for (const mode of ['nucleus', 'nucleome', 'play']) {
    for (const [link, [tab, section]] of Object.entries(links)) {
      assert.deepEqual(navigation.resolveSettingsSection(mode, link, tabs), { tab, section }, link)
    }
  }
})

test('links cannot open gated cards or record-mode account controls', () => {
  const limited = navigation.settingsTabs({ assistant: false, tracker: true, unlocked: false, record: false })
  assert.deepEqual(navigation.resolveSettingsSection('nucleus', 'ai', limited), { tab: 'nucleus', section: 'nucleus' })
  assert.deepEqual(navigation.resolveSettingsSection('play', 'unlocked', limited), { tab: 'general', section: 'general' })

  const recording = navigation.settingsTabs({ ...options, record: true })
  assert.deepEqual(navigation.resolveSettingsSection('nucleome', 'tournaments', recording), { tab: 'tracker', section: 'replays' })
  assert.deepEqual(navigation.resolveSettingsSection('nucleus', 'patreon', recording), { tab: 'nucleus', section: 'nucleus' })
})

const jsx = {
  jsx: (type, props) => ({ type, props }),
  jsxs: (type, props) => ({ type, props }),
  Fragment: 'Fragment',
}

function loadJsx(file, dependencies) {
  const code = transformSync(readFileSync(new URL(file, import.meta.url), 'utf8'),
    { loader: 'jsx', format: 'cjs', jsx: 'automatic' }).code
  const module = { exports: {} }
  new Function('require', 'module', 'exports', code)(
    name => {
      assert.ok(Object.hasOwn(dependencies, name), 'Unstubbed dependency: ' + name)
      return dependencies[name]
    }, module, module.exports)
  return module.exports.default
}

function* nodes(node) {
  if (Array.isArray(node)) for (const child of node) yield* nodes(child)
  else if (node && typeof node === 'object') {
    yield node
    yield* nodes(node.props.children)
  }
}

function settingsFixture(features = {}, record = false) {
  const h = hookHarness()
  const inventory = {
    general: ['VolumeSection', 'UpdateSection', 'DiscordSection', 'BugReportSection', 'CreditsSection'],
    setup: ['IsoPathSection', 'SlippiPathSection', 'SetupSection'],
    account: ['AccountSection', 'StartggSection'],
    storage: ['StorageLocationSection', 'BackupRestore'],
    nucleus: ['MeleeUnlockedSection', 'ExportSkinsSection', 'AdditionalDataSection', 'StorageStatsSection', 'ClearStorageSection'],
    ai: ['McpSection', 'ModelImportToolsSection', 'CreationToolkitSection'],
    replays: ['ReplayFoldersSection'],
    cloud: ['VaultSection'],
    unlocked: ['UnlockedSettingsHost'],
  }
  const dependencies = {
    react: { ...h.react, useId: () => 'settings' },
    'react/jsx-runtime': jsx,
    './Settings.css': {},
    './SettingsTabList': () => null,
    '../shared/config/recordMode': { RECORD_MODE: record },
    '../shared/config/features': { ASSISTANT_ENABLED: true, NUCLEOME_ENABLED: true, PLAY_ENABLED: true, ...features },
    './settingsNavigation': navigation,
  }
  const cards = new Map()
  for (const name of Object.values(inventory).flat()) {
    if (name === 'UnlockedSettingsHost') continue
    const card = () => null
    const path = name === 'VaultSection' ? '../tracker/cloud/VaultSection' : './' + name
    dependencies[path] = card
    cards.set(card, name)
  }
  return { h, Settings: loadJsx('./Settings.jsx', dependencies), inventory, cards }
}

test('Nucleus settings omit the plugin kit and compiler by default and keep skin exports', () => {
  const { h, Settings, cards } = settingsFixture()
  const tree = h.render(() => Settings({ mode: 'nucleus', section: 'nucleus' }))
  const shown = [...nodes(tree)].map(node => cards.get(node.type))
  assert.ok(!shown.includes('MeleeUnlockedSection'))
  assert.ok(shown.includes('ExportSkinsSection'))
})

test('each settings card is rendered by exactly one section after visiting every tab', () => {
  const { h, Settings, inventory, cards } = settingsFixture()
  const unlockedRef = () => {}
  const onSectionChange = section => { requested = section }
  let requested = null
  let tree
  const render = () => h.render(() => Settings({ section: requested, onSectionChange, unlockedRef, unlockedFighters: true }))

  for (const [section, names] of Object.entries(inventory)) {
    requested = section
    tree = render()
    const { tab } = navigation.resolveSettingsSection('nucleus', section, tabs)
    const panelId = 'settings-' + tab + (tab === 'nucleus' || tab === 'tracker' ? '-' + section : '')
    const panel = [...nodes(tree)].find(node => node.props.id === panelId)
    assert.equal(panel.props.active, true)
    const cardNames = [...nodes(panel)].map(node => node.props.ref === unlockedRef ? 'UnlockedSettingsHost' : cards.get(node.type)).filter(Boolean)
    assert.deepEqual(cardNames, names, section)
  }
  for (const [card, name] of cards) {
    assert.equal([...nodes(tree)].filter(node => node.type === card).length, 1, name)
  }
  assert.equal([...nodes(tree)].filter(node => node.props.ref === unlockedRef).length, 1)

  // The controlled view sends sub-tab clicks back to the same shell state.
  const tracker = [...nodes(tree)].find(node => node.props.label === 'Tracker settings')
  tracker.props.select('cloud')
  assert.equal(requested, 'cloud')
})

test('Nucleus AI renders model import tools alongside MCP when the assistant is enabled outside recording mode', () => {
  for (const [assistant, record] of [[true, false], [false, false], [true, true]]) {
    const { h, Settings, cards } = settingsFixture({ ASSISTANT_ENABLED: assistant }, record)
    const enabled = assistant && !record
    const tree = h.render(() => Settings({ mode: 'nucleus', section: 'ai' }))
    const allNodes = [...nodes(tree)]
    const panels = allNodes.filter(node => node.props.id === 'settings-nucleus-ai')
    assert.equal(panels.length, Number(enabled))
    const toolCards = node => [...nodes(node)].map(child => cards.get(child.type)).filter(Boolean)
    if (enabled) {
      assert.equal(panels[0].props.active, true)
      assert.deepEqual(toolCards(panels[0]), ['McpSection', 'ModelImportToolsSection', 'CreationToolkitSection'])
    }
    assert.equal(toolCards(tree).filter(card => card === 'ModelImportToolsSection').length, Number(enabled))
  }
})

test('the moved Export skins action still opens the existing chooser', () => {
  const h = hookHarness()
  const chooser = () => null
  const Card = loadJsx('./ExportSkinsSection.jsx', {
    react: h.react, 'react/jsx-runtime': jsx,
    '../shared/audio/sounds': { playSound() {}, playHoverSound() {} },
    '../shared/jobs/useJobs': { useActiveJob: () => null },
    '../vault/characters/SkinExportDialog': chooser,
  })
  const render = props => h.render(() => Card(props))
  const button = [...nodes(render({ backupBusy: false }))].find(node => node.type === 'button')
  button.props.onClick()
  const dialog = [...nodes(render({ backupBusy: false }))].find(node => node.type === chooser)
  assert.ok(dialog)
  dialog.props.onClose()
  assert.ok(![...nodes(render({ backupBusy: false }))].some(node => node.type === chooser))
})
