import assert from 'node:assert/strict'
import test from 'node:test'
import * as jsxRuntime from 'react/jsx-runtime'
import { flush, hookHarness, loadModule } from '../../../../tests/frontend/hookHarness.mjs'
import * as playCards from './playCards.js'

const targets = { mu: { available: true }, dolphin: { available: true } }
const builtIn = { id: 'retail', builtin: true, defaultTarget: 'mu', targets }
const unavailable = { id: 'unavailable', targets: { ...targets, dolphin: { available: false } } }
const added = { id: 'added', defaultTarget: 'mu', targets }

for (const [description, supported, entries, expected] of [
  ['an unsupported PC with only client games skips disc discovery', false, [builtIn, unavailable], []],
  ['an unsupported PC with an available Dolphin target looks for the disc', false, [builtIn, added], ['/setup/auto-detect']],
  ['a supported PC still looks for the disc with only client games', true, [builtIn], ['/setup/auto-detect']],
  ['a PC waiting for compatibility with only client games defers disc discovery', null, [builtIn], []],
]) {
  test(description, async () => {
    const hooks = hookHarness()
    const requests = []
    const shelf = { entries, loaded: true, env: { platform: { supported }, retailIso: { set: false } } }
    const setup = loadModule(new URL('./usePlaySetup.js', import.meta.url), {
      react: hooks.react,
      '../shared/transport/api': { api: { get: async (path) => { requests.push(path); return {} } } },
      '../shared/audio/sounds': {},
      '../shared/config/gamePaths': { loadGamePaths: async () => {}, isoWasCleared: () => false, readIsoPath: () => null },
    })
    const { default: PlayApp } = loadModule(new URL('./PlayApp.jsx', import.meta.url), {
      react: hooks.react,
      'react/jsx-runtime': jsxRuntime,
      'react-dom': {},
      '../shared/audio/sounds': {},
      '../shared/transport/api': {},
      '../shared/jobs/useJobs': { useActiveJob: () => null, useJobEnd: () => {} },
      './AccountLine': {},
      './AddingCard': {},
      './AddGameCard': {},
      './openInstall': {},
      './EntryActions': {},
      './InstalledSkins': {},
      './gameReportForm': {},
      './PlayReportDialog': {},
      './PlaySettings': {},
      './ShelfGrid': {},
      './playCards': playCards,
      './usePlayShelf': { usePlayShelf: () => shelf },
      './usePlayLaunch': { usePlayLaunch: () => ({ errors: {} }) },
      './usePlayClient': { usePlayClient: () => ({}) },
      './usePlayCrashReport': { usePlayCrashReport: () => ({}) },
      './usePlaySetup': setup,
      './play.css': {},
    })
    hooks.render(() => PlayApp({}))
    await flush()
    assert.deepEqual(requests, expected)
  })
}
