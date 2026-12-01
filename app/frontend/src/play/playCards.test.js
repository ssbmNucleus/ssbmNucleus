import test from 'node:test'
import assert from 'node:assert/strict'
import { deferred, hookHarness, loadModule } from '../../../../tests/frontend/hookHarness.mjs'
import {
  CPU_MESSAGE, NUCLEUS_IN_DOLPHIN, UNSUPPORTED_PLATFORM, addingCard, bannerFit, cardLine, cardState, coverKind, crashButton,
  crashJobId, crashReportSummary, crashSendError, engineNote, fileSize, installLine, percent,
  pickTarget, replacedEntry, targetChoices,
} from './playCards.js'

const retail = {
  id: 'retail', name: 'Nucleus Unlocked', description: 'Mods, online lobbies and training, built in.', builtin: true,
  engine: 'source', defaultTarget: 'mu', hasCover: false,
  targets: { mu: { available: true }, dolphin: { available: true } },
}
const vanilla = {
  id: 'vanilla', name: 'Vanilla', description: 'Melee with nothing changed.', builtin: true, hasCover: true,
  engine: 'source', defaultTarget: 'mu', options: { vanilla: true },
  targets: { mu: { available: true }, dolphin: { available: false, reason: 'Vanilla runs on Melee Unlocked only.' } },
}
const ready = {
  platform: { supported: true }, retailIso: { set: true }, slippiPath: 'C:\\Slippi',
  client: { set: true, valid: true, engines: { source: true, compat: true } },
}
const job = (fields) => ({ id: 'j', kind: 'play_launch', status: 'running', params: { entryId: 'retail' }, extra: {}, ...fields })
// An added game, and the installed client's states (play/managed.py status, the play_client_install job).
const added = { id: 'abcdefabcdef', name: 'PokeMelee', builtin: false, engine: 'source', defaultTarget: 'mu',
  targets: { mu: { available: true }, dolphin: { available: true } } }
const none = { ...ready, client: { set: false, source: null, valid: false, error: null, folder: '' } }
const offer = { version: '1.0.8', size: 312 * 1024 * 1024, minAppVersion: '0.9.3', appTooOld: false }
const installJobRecord = (progress, fields = {}) => ({ id: 'i1', kind: 'play_client_install', status: 'running',
  progress, detail: 'Downloading 131 of 312 MB', params: { action: 'install' }, extra: { phase: 'downloading' }, ...fields })
const installed = { ...ready, client: { set: true, source: 'managed', valid: true, folder: 'C:\\x' } }

test('a card with everything set up is ready', () => {
  assert.deepEqual(cardState({ entry: retail, env: ready }),
    { state: 'ready', label: 'Play', reason: null, canPlay: true, target: 'mu', action: 'play', progress: null })
})

test('not on Windows or Linux', () => {
  const s = cardState({ entry: retail, env: { ...ready, platform: { supported: false, message: 'Nucleus Unlocked runs on Windows and Linux only for now.' } } })
  assert.equal(s.state, 'unsupported')
  assert.equal(s.reason, "Can't run on this PC, see above")
  assert.equal(s.label, null)
  assert.equal(UNSUPPORTED_PLATFORM, 'Nucleus Unlocked runs on Windows and Linux only for now.')
  assert.equal(s.canPlay, false)
})

test('Dolphin can play when the Nucleus Unlocked client is blocked', () => {
  const env = { ...none, platform: { supported: false, message: 'This PC has glibc 2.35.' } }
  const blocked = [retail, vanilla, added].map(entry => cardState({ entry, env }))
  assert.ok(blocked.every(card => card.state === 'unsupported' && !card.action && !card.label))
  const dolphin = cardState({ entry: added, env, target: 'dolphin' })
  assert.equal(dolphin.action, 'play')
  assert.equal(dolphin.canPlay, true)
})

test('the client install waits for the release requirement, including a repair', () => {
  for (const client of [none.client, { ...installed.client, valid: false }]) {
    const env = { ...none, client, platform: { supported: null }, managed: { available: offer } }
    const waiting = cardState({ entry: retail, env })
    assert.deepEqual([waiting.action, waiting.label, waiting.reason], [null, null, 'Checking...'])
    const verified = cardState({ entry: retail, env: { ...env, platform: { supported: true } } })
    assert.equal(verified.action, 'install')
  }
})

test('needs your ISO', () => {
  const s = cardState({ entry: retail, env: { ...ready, retailIso: { set: false } } })
  // The button does the missing step itself: it is not a disabled Play.
  assert.deepEqual([s.state, s.label, s.action, s.canPlay], ['needs-iso', 'Choose ISO', 'iso', false])
  assert.equal(s.reason, 'Nucleus Unlocked needs your Melee ISO: the original NTSC 1.02 disc file. Choose ISO looks for it, then asks you for the file.')
  assert.doesNotMatch(s.reason, /Settings, Setup/)
  // A recorded disc whose file is gone (moved, renamed, a drive not connected) is named.
  const gone = 'C:\\Games\\Melee.iso'
  for (const entry of [retail, vanilla]) {
    const m = cardState({ entry, env: { ...installed, retailIso: { set: false, missing: gone } } })
    assert.deepEqual([m.state, m.label, m.action, m.canPlay], ['needs-iso', 'Choose ISO', 'iso', false])
    assert.equal(m.reason, 'Your Melee ISO was not found at C:\\Games\\Melee.iso. Choose it again.')
  }
})

test('while the ISO is looked for or checked the button waits and says so', () => {
  const env = { ...ready, retailIso: { set: false } }
  let s = cardState({ entry: retail, env: { ...env, setup: { iso: 'looking' } } })
  assert.deepEqual([s.state, s.label, s.action, s.reason], ['needs-iso', 'Looking...', null, 'Looking for your Melee ISO...'])
  s = cardState({ entry: added, env: { ...env, setup: { iso: 'checking' } } })
  assert.deepEqual([s.state, s.label, s.action], ['needs-iso', 'Checking...', null])
  // Found: the card is ready whatever the search was doing.
  assert.equal(cardState({ entry: retail, env: { ...ready, setup: { iso: 'looking' } } }).state, 'ready')
})

test('every card whose game cannot start for want of setup has a button that does that step', () => {
  const steps = [
    [{ ...none, retailIso: { set: false } }, retail, 'install', 'Install'],
    [{ ...none, retailIso: { set: false } }, added, 'install', 'Install'],
    [{ ...ready, retailIso: { set: false } }, retail, 'iso', 'Choose ISO'],
    [{ ...ready, retailIso: { set: false } }, added, 'iso', 'Choose ISO'],
    [{ ...ready, client: { set: true, source: 'managed', valid: false } }, added, 'install', 'Install'],
    [{ ...ready, client: { set: true, source: 'managed', valid: false } }, vanilla, 'install', 'Install'],
  ]
  for (const [env, entry, action, label] of steps) {
    const s = cardState({ entry, env })
    assert.deepEqual([s.action, s.label, s.canPlay], [action, label, false], `${entry.id}: ${s.state}`)
    assert.ok(s.reason, 'the line still says what is missing')
  }
  const dolphin = cardState({ entry: added, env: { ...ready, slippiPath: '' }, target: 'dolphin' })
  assert.deepEqual([dolphin.action, dolphin.label], ['slippi', 'Set up Dolphin'])
  // Nothing the user can do from the card: the button stays disabled, with its line.
  const stuck = [
    cardState({ entry: retail, env: { ...ready, platform: { supported: false } } }),
    cardState({ entry: vanilla, env: ready, active: job({}) }),
    cardState({ entry: retail, env: ready, active: job({}) }),
    cardState({ entry: added, env: { ...none, install: installJobRecord(0.3) } }),
    cardState({ entry: retail, env: { ...none, managed: { available: { ...offer, appTooOld: true } } } }),
    cardState({ entry: retail, env: { ...ready, client: { ...ready.client, cpuSupported: false } } }),
  ]
  for (const s of stuck) {
    assert.deepEqual([s.action, s.canPlay], [null, false], s.state)
    assert.ok(s.reason)
  }
})

test('client not installed', () => {
  // No client: every card's button installs it, an added game's too.
  let s = cardState({ entry: retail, env: { ...ready, client: { set: false, valid: false } } })
  assert.deepEqual([s.state, s.label, s.action, s.canPlay], ['install', 'Install', 'install', false])
  s = cardState({ entry: added, env: { ...ready, client: { set: false, valid: false } } })
  assert.deepEqual([s.state, s.label, s.action, s.reason],
    ['install', 'Install', 'install', 'Nucleus Unlocked is not installed yet. Install downloads it.'])
  // Dolphin does not need the client (an added game; the built-in cards never start Dolphin).
  s = cardState({ entry: added, env: { ...ready, client: { set: false } }, target: 'dolphin' })
  assert.equal(s.state, 'ready')
  s = cardState({ entry: retail, env: { ...ready, client: { set: false } }, target: 'dolphin' })
  assert.deepEqual([s.state, s.target], ['install', 'mu'])
})

// ---------------------------------------------------------------- the installed client (play/managed.py)

test('no client: Install says what it downloads, on both built-in cards, whatever else is missing', () => {
  const env = { ...none, retailIso: { set: false }, managed: { state: 'not_installed', available: offer } }
  for (const entry of [retail, vanilla]) {
    const s = cardState({ entry, env })
    assert.deepEqual([s.state, s.label, s.action], ['install', 'Install', 'install'])
    assert.equal(s.reason, 'Nucleus Unlocked is not installed yet. Install downloads it (312 MB).')
  }
  // The feed not read yet: no size.
  assert.equal(cardState({ entry: retail, env: { ...none, managed: null } }).reason,
    'Nucleus Unlocked is not installed yet. Install downloads it.')
})

test('installing shows the percent on the button and the step under it; added games wait', () => {
  let s = cardState({ entry: retail, env: { ...none, install: installJobRecord(0.42) } })
  assert.deepEqual([s.state, s.label, s.action, s.canPlay, s.progress], ['installing', 'Installing 42%', null, false, 0.42])
  assert.equal(s.reason, 'Downloading 131 of 312 MB')
  assert.equal(cardState({ entry: vanilla, env: { ...none, install: installJobRecord(0.999) } }).label, 'Installing 99%')
  assert.equal(cardState({ entry: retail, env: { ...none, install: installJobRecord(0) } }).label, 'Installing...')
  // Only the shelf answer knows (the job store has not caught up): the same.
  s = cardState({ entry: retail, env: { ...none, managed: { state: 'installing', job: { id: 'i1', action: 'install', progress: 0.5, detail: 'Unpacking' } } } })
  assert.deepEqual([s.state, s.label, s.reason], ['installing', 'Installing 50%', 'Unpacking'])
  // An ended job the shelf answer still names is not running.
  s = cardState({ entry: retail, env: { ...none, install: { ...installJobRecord(1), status: 'done' },
    managed: { state: 'installing', job: { id: 'i1', action: 'install', progress: 0.95 } } } })
  assert.equal(s.state, 'install')
  s = cardState({ entry: added, env: { ...none, install: installJobRecord(0.3) } })
  assert.deepEqual([s.state, s.canPlay], ['no-client', false])
})

test('a failed install says why in plain words and offers Install again', () => {
  const env = { ...none, managed: { state: 'failed', error: 'The download is not the one the client feed names (its SHA-256 differs). Nothing was installed.' } }
  const s = cardState({ entry: retail, env })
  assert.deepEqual([s.state, s.label, s.action], ['install-failed', 'Install', 'install'])
  assert.match(s.reason, /SHA-256 differs/)
  // An app older than the client needs: no Install, say so.
  const old = cardState({ entry: retail, env: { ...none, managed: { state: 'not_installed', available: { ...offer, appTooOld: true } } } })
  assert.deepEqual([old.state, old.action], ['unavailable', null])
  assert.equal(old.reason, 'This Nucleus Unlocked needs SSBM Nucleus 0.9.3 or newer. Update the app first.')
})

test('a broken development client folder says why and offers no install', () => {
  const dev = { ...ready, client: { set: true, source: 'dev', valid: false, error: "The development client folder (NUCLEUS_DEV_CLIENT_FOLDER) can't be used: it has no melee_game.dll." } }
  const s = cardState({ entry: retail, env: dev })
  assert.deepEqual([s.state, s.action], ['no-client', null])
  assert.match(s.reason, /development client folder/)
})

test('installed: Play; an installed client that broke offers Install again on every card', () => {
  assert.equal(cardState({ entry: retail, env: installed }).state, 'ready')
  const broken = { ...ready, client: { set: true, source: 'managed', valid: false, error: "The installed Nucleus Unlocked can't be used: it has no melee_game.dll Install it again from its card." } }
  let s = cardState({ entry: retail, env: broken })
  assert.deepEqual([s.state, s.action], ['install-failed', 'install'])
  assert.match(s.reason, /Install it again/)
  s = cardState({ entry: retail, env: { ...broken, retailIso: { set: false } } })
  assert.equal(s.action, 'install')
  s = cardState({ entry: retail, env: { ...broken, retailIso: { set: false }, install: installJobRecord(0.42) } })
  assert.deepEqual([s.state, s.label, s.progress], ['installing', 'Installing 42%', 0.42])
  s = cardState({ entry: added, env: broken })
  assert.deepEqual([s.state, s.action], ['install-failed', 'install'])
  // While it is being installed again nothing more can be started from the card.
  s = cardState({ entry: added, env: { ...broken, install: installJobRecord(0.2) } })
  assert.deepEqual([s.state, s.action], ['no-client', null])
})

test('a newer verified client replaces Play with Update for every managed game', () => {
  const env = { ...installed, managed: { state: 'installed', updateAvailable: true, available: offer } }
  for (const entry of [retail, vanilla, added]) {
    const card = cardState({ entry, env })
    assert.deepEqual([card.state, card.label, card.action, card.canPlay], ['update-required', 'Update', 'update', false])
    assert.equal(card.reason, 'Update required: everyone online has to be on the same version.')
  }

  const updating = { ...env, install: installJobRecord(0.42, { params: { action: 'update' } }) }
  const progress = cardState({ entry: retail, env: updating })
  assert.deepEqual([progress.label, progress.action, progress.progress], ['Updating 42%', null, 0.42])

  const current = { ...env, managed: { ...env.managed, updateAvailable: false } }
  const own = { ...env, client: { ...env.client, source: 'folder' } }
  for (const readyEnv of [current, own]) {
    const card = cardState({ entry: retail, env: readyEnv })
    assert.deepEqual([card.label, card.action, card.canPlay, card.reason], ['Play', 'play', true, null])
  }
  assert.equal(cardState({ entry: added, env, target: 'dolphin' }).action, 'play')

  const old = { ...env, managed: { ...env.managed, available: { ...offer, appTooOld: true } } }
  const card = cardState({ entry: retail, env: old })
  assert.equal(card.action, null)
  assert.match(card.reason, /Update the app first/)
})

test('the launch verdict shows Update before a shelf refresh and survives a late page failure', async () => {
  const hooks = hookHarness()
  const request = deferred()
  const refresh = deferred()
  let checked = { installed: { version: '1.0.7' }, available: { version: '1.0.7' }, verifiedAt: 10 }
  const onChanged = async () => { checked = await refresh.promise }
  const { usePlayLaunch } = loadModule(new URL('./usePlayLaunch.js', import.meta.url), {
    react: hooks.react,
    '../shared/transport/api': { api: { post: () => request.promise } },
    '../shared/jobs/useJobs': { useActiveJob: () => null, useJobEnd: () => {} },
    '../shared/audio/sounds': { playSound: () => {} },
    '../shared/config/gamePaths': { readSlippiPath: () => '' },
  })
  const launchView = () => hooks.render(() => usePlayLaunch(onChanged, true))
  const card = (managed, verdict = launchView().verdict) => cardState({ entry: retail, env: { ...installed, managed }, verdict })
  const start = launchView().launch(retail, 'mu')
  const checking = cardState({ entry: retail, env: installed, checking: launchView().checking })
  assert.equal(checking.label, 'Checking for updates…')
  assert.equal(checking.canPlay, false)
  request.reject(Object.assign(new Error('Update required'), {
    data: { code: 'client_update_required', offer, verifiedAt: 20, verdictAt: 21 },
  }))
  await start
  assert.equal(launchView().checking, null)
  assert.equal(card(checked).label, 'Update')
  refresh.resolve({ ...checked, checkError: 'Offline', checkedAt: 22 })
  await refresh.promise
  assert.equal(card(checked).label, 'Update')
  const failedPage = { ...checked, available: offer, updateAvailable: true, verifiedAt: 20, checkError: 'Offline' }
  assert.equal(card(failedPage, null).reason, 'Update required: everyone online has to be on the same version.')
  assert.equal(card({ ...checked, checkError: 'Offline' }, null).reason, 'Offline')
  assert.equal(card({ ...checked, verifiedAt: 23 }).label, 'Play')
  assert.equal(card({ ...checked, installed: { version: offer.version } }).label, 'Play')
  hooks.unmount()
})

test('checking for a managed launch disables the button and takes priority over a previous offer', () => {
  const env = { ...installed, managed: { available: offer, updateAvailable: true } }
  const card = cardState({ entry: retail, env, checking: retail.id })
  assert.deepEqual([card.label, card.action, card.canPlay], ['Checking for updates…', null, false])
  const other = cardState({ entry: vanilla, env, checking: retail.id })
  assert.deepEqual([other.label, other.action, other.canPlay], ['Play', null, false])
})

test('an ended update offers Play with its reason until a new launch confirms the update', () => {
  const job = installJobRecord(0, { params: { action: 'update' } })
  const error = 'The download server stopped responding. Try again.'
  const managed = { available: offer, updateAvailable: true, verifiedAt: 20, job: { id: job.id, action: 'update' } }
  const verdict = { offer, verifiedAt: 20, verdictAt: 21 }
  const card = (env, response = verdict) => cardState({ entry: retail, env: { ...installed, ...env }, verdict: response })
  assert.equal(card({ managed: {}, install: job }).label, 'Updating...')
  const beforeRefresh = card({ managed, install: { ...job, status: 'failed', ended_at: 23, error } })
  assert.deepEqual([beforeRefresh.label, beforeRefresh.action, beforeRefresh.reason], ['Play', 'play', error])
  const cancelled = card({ managed, install: { ...job, status: 'cancelled', ended_at: 23 } })
  assert.equal(cancelled.label, 'Play')
  assert.match(cancelled.reason, /update was canceled/)
  const afterRefresh = { ...managed, job: null, retryPlay: true, error, errorAction: 'update', updateErrorAt: 23 }
  const offline = card({ managed: { ...afterRefresh, checkError: 'Offline' } })
  assert.deepEqual([offline.label, offline.action, offline.reason], ['Play', 'play', error])
  const required = card({ managed: afterRefresh }, { offer, verifiedAt: 24, verdictAt: 24 })
  assert.deepEqual([required.label, required.action], ['Update', 'update'])
  assert.match(required.reason, /stopped responding/)
})

test('a successful check restores Update after a cancelled or failed update and keeps the reason', () => {
  const card = (managed, install) => cardState({ entry: retail, env: { ...installed, managed, install } })
  for (const [status, error] of [
    ['cancelled', 'The Nucleus Unlocked update was canceled.'],
    ['failed', 'The download server stopped responding. Try again.'],
  ]) {
    const ended = installJobRecord(0, { params: { action: 'update' }, status, ended_at: 23, error })
    const managed = { available: offer, updateAvailable: true, checkedAt: 20, verifiedAt: 20,
      retryPlay: true, error, errorAction: 'update', updateErrorAt: 23 }
    assert.equal(card(managed, ended).action, 'play')
    assert.equal(card({ ...managed, checkedAt: 24, checkError: 'Offline' }, ended).action, 'play')
    const checked = card({ ...managed, checkedAt: 25, verifiedAt: 25 }, ended)
    assert.deepEqual([checked.label, checked.action], ['Update', 'update'])
    assert.ok(checked.reason.includes(error))
  }
})

test('the Games card shows the newest update, crash or launch failure', () => {
  const error = 'The download server took too long to respond. Try again.'
  const managed = { retryPlay: true, error, errorAction: 'update', updateErrorAt: 23 }
  const crash = job({ status: 'done', ended_at: 21, result: { outcome: 'crashed', message: 'The game crashed.' } })
  const failed = job({ status: 'failed', ended_at: 22, error: 'The game could not start.' })
  const card = (last, requestError) => cardState({ entry: retail, env: { ...installed, managed }, last, requestError })
  assert.deepEqual([card(crash).label, card(crash).reason], ['Play', error])
  assert.equal(card(failed).reason, error)
  assert.equal(card(crash, { message: 'Start refused.', at: 22 }).reason, error)
  assert.equal(card({ ...crash, ended_at: 24 }).reason, 'The game crashed.')
  assert.equal(card(failed, { message: 'Start refused again.', at: 24 }).reason, 'Start refused again.')
})

test('percent never reads 100 before the end, and never below 0', () => {
  assert.deepEqual([0, 0.004, 0.42, 0.999, 1, -1, null, 'x'].map(percent), [0, 0, 42, 99, 99, 0, 0, 0])
  assert.equal(installLine({ size: 0 }), 'Nucleus Unlocked is not installed yet. Install downloads it.')
})

test('a processor Melee Unlocked cannot run on leaves Dolphin', () => {
  const env = { ...ready, client: { ...ready.client, cpuSupported: false, cpuBaseline: 'AVX2' } }
  let s = cardState({ entry: retail, env })
  assert.equal(s.state, 'unavailable')
  assert.equal(s.reason, CPU_MESSAGE)
  assert.equal(s.canPlay, false)
  s = cardState({ entry: added, env, target: 'dolphin' })
  assert.equal(s.state, 'ready')
  // Facts not known (an older answer, or none yet): nothing is held back.
  s = cardState({ entry: retail, env: { ...ready, client: { ...ready.client, cpuSupported: null } } })
  assert.equal(s.state, 'ready')
})

test('launching, then running, only on the card that was started', () => {
  let s = cardState({ entry: retail, env: ready, active: job({ detail: 'Checking your Melee disc...', extra: { phase: 'launching' } }) })
  assert.equal(s.state, 'launching')
  assert.equal(s.reason, 'Checking your Melee disc...')
  s = cardState({ entry: retail, env: ready, active: job({ extra: { phase: 'running', pid: 4 } }) })
  assert.deepEqual([s.state, s.canPlay], ['running', false])
  s = cardState({ entry: vanilla, env: ready, active: job({ extra: { phase: 'running' } }) })
  assert.deepEqual([s.state, s.reason, s.canPlay], ['busy', 'Another game is running.', false])
  s = cardState({ entry: vanilla, env: ready, active: job({ params: { entryId: null, settingsWindow: true } }) })
  assert.equal(s.reason, 'The game settings window is open.')
})

test('crashed, and other bad endings, say so and can play again', () => {
  const crashed = job({ status: 'done', result: { outcome: 'crashed', message: 'The game crashed. Its crash report is in its data folder.' } })
  let s = cardState({ entry: retail, env: ready, last: crashed })
  assert.deepEqual([s.state, s.label, s.canPlay], ['crashed', 'Play again', true])
  assert.match(s.reason, /crash report/)
  s = cardState({ entry: retail, env: ready, last: job({ status: 'done', result: { outcome: 'refused', message: 'The game refused to start this disc.' } }) })
  assert.deepEqual([s.state, s.reason], ['error', 'The game refused to start this disc.'])
  for (const outcome of ['fatal', 'cpu', 'disc_error', 'stopped']) {
    s = cardState({ entry: retail, env: ready, last: job({ status: 'done', result: { outcome, message: `said: ${outcome}` } }) })
    assert.deepEqual([s.state, s.reason, s.canPlay], ['error', `said: ${outcome}`, true])
  }
  s = cardState({ entry: retail, env: ready, last: job({ status: 'failed', error: "Your Melee ISO can't be used." }) })
  assert.deepEqual([s.state, s.reason], ['error', "Your Melee ISO can't be used."])
  // A normal quit leaves the card ready; another entry's crash is not this card's.
  s = cardState({ entry: retail, env: ready, last: job({ status: 'done', result: { outcome: 'quit' } }) })
  assert.equal(s.state, 'ready')
  s = cardState({ entry: vanilla, env: ready, last: crashed })
  assert.equal(s.state, 'ready')
})

test('a target that is not available says why', () => {
  const game = { ...added, targets: { mu: { available: true }, dolphin: { available: false, reason: 'This game runs on Melee Unlocked only.' } } }
  const s = cardState({ entry: game, env: ready, target: 'dolphin' })
  assert.deepEqual([s.state, s.reason], ['unavailable', 'This game runs on Melee Unlocked only.'])
  const noSlippi = cardState({ entry: added, env: { ...ready, slippiPath: '' }, target: 'dolphin' })
  assert.deepEqual([noSlippi.state, noSlippi.label, noSlippi.action], ['needs-dolphin', 'Set up Dolphin', 'slippi'])
  assert.match(noSlippi.reason, /Slippi Dolphin folder/)
  const checking = cardState({ entry: added, env: { ...ready, slippiPath: '', setup: { slippi: 'checking' } }, target: 'dolphin' })
  assert.deepEqual([checking.label, checking.action], ['Checking...', null])
})

test('the compatibility engine', () => {
  const entry = { ...retail, id: 'abcdefabcdef', builtin: false, engine: 'compat', engineReason: 'Runs on the compatibility engine (slower): 2 fighters have no native code.' }
  assert.equal(cardState({ entry, env: ready }).state, 'ready')
  const without = { ...ready, client: { ...ready.client, engines: { source: true, compat: false } } }
  assert.equal(cardState({ entry, env: without }).state, 'unavailable')
  assert.match(cardState({ entry, env: without }).reason, /Dolphin, or choose the Source Port/)
  assert.equal(cardState({ entry, env: without, target: 'dolphin' }).target, 'dolphin')
  assert.equal(engineNote(entry), entry.engineReason)
  assert.equal(engineNote(retail), null)
})

test('the target defaults to the last one used, and the chooser lists every target', () => {
  const game = { ...retail, id: '0123456789ab', builtin: false }
  assert.equal(pickTarget({ ...game, lastTarget: 'dolphin' }), 'dolphin')
  assert.equal(pickTarget(game, 'dolphin'), 'dolphin')
  // The built-in cards have no chooser: they start the client whatever was remembered.
  assert.equal(pickTarget({ ...retail, lastTarget: 'dolphin' }), 'mu')
  assert.equal(pickTarget(retail, 'dolphin'), 'mu')
  assert.equal(pickTarget(vanilla, 'switch'), 'mu')
  assert.deepEqual(targetChoices(vanilla), [
    { id: 'mu', label: 'Melee Unlocked', available: true, reason: null },
    { id: 'dolphin', label: 'Dolphin', available: false, reason: 'Vanilla runs on Melee Unlocked only.' },
  ])
  // On the Nucleus Unlocked card the Melee Unlocked target reads Nucleus Unlocked; its value, and Dolphin, stay.
  assert.deepEqual(targetChoices(retail).map((c) => [c.id, c.label]), [['mu', 'Nucleus Unlocked'], ['dolphin', 'Dolphin']])
  const added = { ...retail, id: '0123456789ab', builtin: false }
  assert.equal(targetChoices(added)[0].label, 'Melee Unlocked')
})

test("Vanilla's banner is drawn at the largest whole multiple of its pixels that fits, with room around it", () => {
  // The card picture at 1920 and 1440 wide windows (662 x 220), and at 960 (449 x 149).
  assert.deepEqual(bannerFit({ width: 662, height: 220 }), { scale: 5, width: 480, height: 160 })
  assert.deepEqual(bannerFit({ width: 449, height: 149 }), { scale: 3, width: 288, height: 96 })
  // Counted in device pixels: at 150% display scaling, 8 of them per banner pixel.
  const scaled = bannerFit({ width: 662, height: 220, dpr: 1.5 })
  assert.equal(scaled.scale, 8)
  assert.equal(Math.round(scaled.height * 1.5), 32 * 8)
  // A wide, short area is limited by its height, a narrow one by its width; never below 1x.
  assert.equal(bannerFit({ width: 2000, height: 104 }).scale, 2)
  assert.equal(bannerFit({ width: 232, height: 1000 }).scale, 2)
  assert.equal(bannerFit({ width: 0, height: 0 }).scale, 1)
})

test('a replay playing from Tracker keeps the cards busy and says so', () => {
  const s = cardState({ entry: retail, env: ready, active: job({ params: { entryId: null, replay: true } }) })
  assert.equal(s.state, 'busy')
  assert.equal(s.reason, 'A replay is playing in Nucleus Unlocked.')
})

test('a game Nucleus found still running after a restart shows as playing, and its end as usual', () => {
  // play/launch.py reattach: a play_launch job of its own, marked reattached, phase running at once.
  const reattached = job({ params: { entryId: 'retail', target: 'mu', reattached: true }, extra: { phase: 'running', pid: 9 } })
  let s = cardState({ entry: retail, env: ready, active: reattached })
  assert.deepEqual([s.state, s.label, s.canPlay], ['running', 'Playing', false])
  s = cardState({ entry: vanilla, env: ready, active: reattached })
  assert.deepEqual([s.state, s.reason], ['busy', 'Another game is running.'])
  const ended = { ...reattached, status: 'done',
    result: { outcome: 'fatal', exitCode: 70, reattached: true, message: 'The game stopped on an error: x.' } }
  s = cardState({ entry: retail, env: ready, last: ended })
  assert.deepEqual([s.state, s.reason, s.canPlay], ['error', 'The game stopped on an error: x.', true])
  // Its exit code unknown (it ended between two looks): read as a quit, the card is ready.
  s = cardState({ entry: retail, env: ready, last: { ...ended, result: { outcome: 'quit', exitCode: null, reattached: true } } })
  assert.equal(s.state, 'ready')
})

test('the card of a game being added says Adding, or Replacing for a new version of one on the shelf', () => {
  assert.deepEqual(addingCard({ params: { artifactId: 'a', name: 'PokeMelee' }, detail: 'Linking the disc...' }),
    { name: 'PokeMelee', badge: 'Adding', detail: 'Linking the disc...' })
  assert.deepEqual(addingCard({ params: { patchId: 'p', name: 'PokeMelee', replace: '0123456789ab' } }),
    { name: 'PokeMelee', badge: 'Replacing', detail: 'Replacing...' })
  assert.deepEqual(addingCard({ params: {} }), { name: 'New game', badge: 'Adding', detail: 'Adding...' })
})

test('a finished replace asks for that game cover again; an add or a failure does not', () => {
  assert.equal(replacedEntry({ status: 'done', result: { entryId: '0123456789ab', replaced: true } }), '0123456789ab')
  assert.equal(replacedEntry({ status: 'done', result: { entryId: '0123456789ab', how: 'linked' } }), null)
  assert.equal(replacedEntry({ status: 'failed', result: null }), null)
  assert.equal(replacedEntry(null), null)
})

test('the line under a name is the description, except Nucleus played in Dolphin, which is only your disc', () => {
  assert.equal(cardLine(retail, 'mu'), 'Mods, online lobbies and training, built in.')
  assert.equal(cardLine(retail, 'dolphin'), NUCLEUS_IN_DOLPHIN)
  assert.equal(cardLine(vanilla, 'mu'), 'Melee with nothing changed.')
  const added = { id: '0123456789ab', name: 'Nucleus Unlocked', description: 'An export.', builtin: false }
  assert.equal(cardLine(added, 'dolphin'), 'An export.')          // only the built-in one is Nucleus Unlocked itself
  assert.equal(cardLine({ id: 'x' }, 'mu'), null)
})

test('pictures: Nucleus is drawn, Vanilla is the disc banner, an added game its cover or its name', () => {
  assert.equal(coverKind(retail), 'nucleus')
  assert.equal(coverKind(vanilla), 'banner')
  assert.equal(coverKind({ ...vanilla, hasCover: false }), 'plain')     // no disc yet
  assert.equal(coverKind({ id: '0123456789ab', builtin: false, hasCover: true }), 'picture')
  assert.equal(coverKind({ id: '0123456789ab', builtin: false, hasCover: false }), 'plain')
})

// "Send crash report" (play/crash_report.py): which crash a card reports, the button, the confirmation.
const crashedJob = (id) => job({ id, status: 'done', result: { outcome: 'crashed', message: 'The game crashed: CRASH: exception C0000005.' } })

test('only a crashed card has a crash to send, and it is that crash', () => {
  const last = crashedJob('crash-1')
  const card = cardState({ entry: retail, env: ready, last })
  assert.equal(card.state, 'crashed')
  assert.equal(crashJobId({ state: card.state, last }), 'crash-1')
  // A refused start shown on the card, a clean quit, a game that stopped on its own error: no button.
  assert.equal(crashJobId({ state: 'error', last }), null)
  assert.equal(crashJobId({ state: 'ready', last: job({ status: 'done', result: { outcome: 'quit' } }) }), null)
  assert.equal(crashJobId({ state: 'crashed', last: job({ status: 'done', result: { outcome: 'fatal' } }) }), null)
  assert.equal(crashJobId({ state: 'crashed', last: null }), null)
})

test('the button: send, sending, sent for that crash, and again after a failure', () => {
  assert.deepEqual(crashButton(undefined), { label: 'Send crash report', disabled: false, error: null })
  assert.deepEqual(crashButton({ status: 'checking' }), { label: 'Send crash report', disabled: true, error: null })
  assert.deepEqual(crashButton({ status: 'working' }), { label: 'Sending...', disabled: true, error: null })
  assert.deepEqual(crashButton({ status: 'sent' }), { label: 'Sent', disabled: true, error: null })
  assert.deepEqual(crashButton({ status: 'error', error: 'Too many reports right now. Try again in a minute.' }),
    { label: 'Send crash report', disabled: false, error: 'Too many reports right now. Try again in a minute.' })
  // Sent is per crash: a new crash is a new job id with no record yet.
  const byJob = { 'crash-1': { status: 'sent' } }
  assert.equal(crashButton(byJob['crash-1']).disabled, true)
  assert.equal(crashButton(byJob['crash-2']).disabled, false)
})

test('the confirmation lists every file and fact that would be sent', () => {
  const text = crashReportSummary({
    files: [
      { name: 'melee_port_crash.txt', size: 731, truncated: false },
      { name: 'melee_port.log', size: 2 * 1024 * 1024, truncated: true },
      { name: 'melee_port_console.txt', size: 4096, truncated: false },
    ],
    game: { version: '1.0.6', build: '1.0.6-0a1b2c3d' }, appVersion: '0.10.0', os: 'Windows-11-10.0.26100-SP0',
    signedIn: true, notSent: ['replays', 'your Melee ISO', 'your Slippi account files'],
  })
  assert.equal(text, [
    'This sends the developer:',
    '',
    '• melee_port_crash.txt (1 KB): the crash report the game wrote',
    "• melee_port.log (its last 2.0 MB): the game's log",
    '• melee_port_console.txt (4 KB): what the game printed while it ran',
    '• Nucleus Unlocked 1.0.6 (build 1.0.6-0a1b2c3d), SSBM Nucleus 0.10.0, Windows-11-10.0.26100-SP0',
    '• Your Discord name, because you are signed in to Nucleus',
    '',
    'Your Windows user name is removed from file paths, and your Slippi name and connect codes are removed.',
    'Not sent: replays, your Melee ISO, your Slippi account files.',
    '',
    'It goes privately to the developer.',
  ].join('\n'))
  // Not signed in: no Discord line. No files: the facts still go.
  const bare = crashReportSummary({ files: [], game: {}, appVersion: '0.10.0', os: 'Windows', signedIn: false })
  assert.ok(!bare.includes('Discord'))
  assert.ok(bare.includes('• Your Nucleus Unlocked version, SSBM Nucleus 0.10.0, Windows'))
})

test('file sizes and send errors in words', () => {
  assert.equal(fileSize(1), '1 KB')
  assert.equal(fileSize(46277), '45 KB')
  assert.equal(fileSize(3 * 1024 * 1024), '3.0 MB')
  assert.equal(crashSendError({ status: 0, message: 'Backend unreachable' }), 'No connection. Check your internet and try again.')
  assert.equal(crashSendError({ status: 429, message: 'Too many reports right now. Try again in a minute.' }),
    'Too many reports right now. Try again in a minute.')
  assert.equal(crashSendError({}), 'The crash report could not be sent.')
})
