import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { existsSync, mkdtempSync, mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { createServer } from 'vite'
import { gameSessionNotice } from './gameReportForm.js'

const frontend = fileURLToPath(new URL('../../', import.meta.url))
const scratch = fileURLToPath(new URL('../../../scratch/', import.meta.url))
const playAvailable = existsSync(join(frontend, 'src/play/PlayApp.jsx'))
const chrome = [
  process.env.CHROME_BIN,
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/usr/bin/chromium',
  '/usr/bin/google-chrome',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
].find(path => path && existsSync(path))

test('the report describes the recorded outcome even when a crash file is missing', () => {
  const session = { state: 'session', entry: { name: 'Test game' } }
  for (const [outcome, message, expected] of [
    ['quit', 'Closed.', 'Closed.'],
    ['crashed', 'The game crashed. Its log has no error line.', 'The game crashed. Its log has no error line.'],
    ['crashed', 'The game stopped unexpectedly (signal 15).', 'Crashed. The game stopped unexpectedly (signal 15).'],
    ['fatal', 'The game stopped on an error: stage file missing.', 'The game stopped on an error: stage file missing.'],
  ]) {
    assert.equal(gameSessionNotice({ ...session, outcome, message }), `Last session for Test game. ${expected}`)
  }
})

async function exerciseForm(mount) {
  const checks = []
  const check = (condition, message) => {
    if (!condition) throw new Error(message)
    checks.push(message)
  }
  const wait = async (ready) => {
    for (let attempt = 0; attempt < 100; attempt++) {
      if (ready()) return
      await new Promise(resolve => setTimeout(resolve, 25))
    }
    throw new Error('Timed out waiting for the report preview')
  }
  const contents = () => document.querySelector('.play-report-attachments')?.textContent
  const checkbox = () => document.querySelector('input[type=checkbox]')
  const radio = value => document.querySelector('input[value="' + value + '"]')
  const send = () => [...document.querySelectorAll('button')].find(el => el.textContent === 'Send Report')
  const ready = () => contents()?.includes('report.json')
  const actualFetch = window.fetch
  let shelfRefreshed = false
  let cardMissing = false
  let sessionState = 'session'
  let nextId = 0
  let reviewedId
  let pausePreview = false
  let resumePreview
  const discarded = new Set()

  window.fetch = async (url, options) => {
    const path = new URL(url, location.href).pathname
    if (!path.startsWith('/api/mex/bugreport')) return actualFetch(url, options)
    check(options.headers.get('X-Nucleus-UI-Key') === 'test-window', 'report uses the window key')
    const body = JSON.parse(options.body)
    if (options.method === 'DELETE') {
      discarded.add(body.previewId)
      return new Response(null, { status: 204 })
    }
    if (path.endsWith('/preview')) {
      if (cardMissing && body.gameSession?.entryId === 'gone') {
        return Response.json({ code: 'game_card_missing', error: 'The card was removed.' }, { status: 404 })
      }
      const names = ['report.json']
      if (body.gameSession) names.push(sessionState === 'session' ? 'game/melee_port.log' : 'logs/app.log')
      const previewId = 'preview-' + ++nextId
      if (pausePreview) await new Promise(resolve => { resumePreview = resolve })
      reviewedId = previewId
      return Response.json({
        previewId: reviewedId, submitted: '2026-01-01T00:00:00+00:00',
        files: names.map(name => ({ name, size: 25 })),
        fields: { app_version: '0.10.1', platform: 'windows', zip_size: 128, description: Boolean(body.description),
          kind: body.playReport === 'idea' ? 'suggestion' : 'bug' },
        notSent: ['replays', 'the crash dump (.dmp)'],
        gameSession: body.gameSession ? { state: sessionState, entry: { name: 'Test game' } } : null,
      })
    }
    check(Object.keys(body).length === 1 && body.previewId === reviewedId, 'submit carries only the reviewed id')
    return Response.json({ code: 'report_preview_expired', error: 'Review the new preview.' }, { status: 409 })
  }

  mount('games')
  await wait(ready)
  check(document.querySelector('dialog').matches(':modal'), 'the Unlocked form opens as a modal')
  check(radio('problem').checked && contents().includes('game/melee_port.log'), 'Problem previews its game log')
  check(contents().includes('25 B'), 'each attachment displays its size')
  check(contents().includes('the crash dump'), 'the Unlocked dump exclusion is disclosed')

  const firstId = reviewedId
  const close = () => [...document.querySelectorAll('button')].find(el => el.textContent === 'Close')
  close().click()
  await wait(() => discarded.has(firstId) && !document.querySelector('dialog'))

  pausePreview = true
  mount('games')
  await wait(() => resumePreview)
  close().click()
  await wait(() => !document.querySelector('dialog'))
  pausePreview = false
  resumePreview()
  await wait(() => discarded.has(reviewedId) && reviewedId !== firstId)

  mount('games', () => { shelfRefreshed = true })
  await wait(() => ready() && radio('problem'))
  check(radio('problem').checked && contents().includes('game/melee_port.log'), 'Problem previews its game log')
  radio('idea').click()
  await wait(() => ready() && !contents().includes('game/melee_port.log'))
  check(contents().includes('App version 0.10.1') && contents().includes('Platform windows'), 'Idea discloses metadata')
  checkbox().click()
  await wait(() => contents().includes('game/melee_port.log'))
  check(radio('idea').checked, 'Idea opt-in includes its game log')
  cardMissing = true
  radio('problem').click()
  const note = document.querySelector('textarea')
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(note, 'A test report')
  note.dispatchEvent(new Event('input', { bubbles: true }))
  await wait(() => shelfRefreshed && document.querySelector('select') && send() && !send().disabled)
  check(document.querySelector('select').value === '', 'a removed card refreshes to the current default')
  const expiredId = reviewedId
  send().click()
  await wait(() => document.querySelector('[role=alert]')?.textContent === 'Review the new preview.' && !send().disabled)
  check(reviewedId !== expiredId && contents().includes('game/melee_port.log'), '409 refreshes before enabling Send again')
  close().click()
  await wait(() => !document.querySelector('dialog'))

  cardMissing = false
  sessionState = 'running'
  mount('games')
  const sessionNotice = () => document.querySelector('.play-report-session [role=status]')?.textContent
  await wait(() => sessionNotice()?.includes('still running'))
  check(!contents().includes('game/melee_port.log'), 'running games withhold the session')
  close().click()
  await wait(() => !document.querySelector('dialog'))

  sessionState = 'never_played'
  mount('games')
  await wait(() => sessionNotice() === 'No recorded session for this game.')
  check(contents().includes('logs/app.log'), 'a game without a recorded session falls back to app logs')
  return checks
}

async function exerciseSettings(mount) {
  const check = (condition, message) => { if (!condition) throw new Error(message) }
  const wait = async (ready) => {
    for (let attempt = 0; attempt < 100; attempt++) {
      if (ready()) return
      await new Promise(resolve => setTimeout(resolve, 25))
    }
    throw new Error('Timed out waiting for the Settings report')
  }
  const requests = []
  const originalFetch = window.fetch
  window.fetch = async (url, options) => {
    if (new URL(url, location.href).pathname === '/report-test-result') return originalFetch(url, options)
    // The shared game-path store: the Slippi folder the window saved earlier.
    const saved = new URL(url, location.href).pathname.match(/\/settings\/(vanilla-iso|slippi-path)$/)
    if (saved) return Response.json({ path: saved[1] === 'slippi-path' ? '/synthetic/dolphin' : '', configured: true })
    requests.push({ url: new URL(url, location.href).pathname, method: options.method, body: JSON.parse(options.body) })
    return Response.json({ id: 'aaaaaaaaaaaaaaaa' })
  }
  mount('settings')
  const note = () => document.querySelector('.bugreport-description')
  await wait(note)
  const boxes = document.querySelectorAll('input[type=checkbox]')
  check(boxes.length === 1 && boxes[0].checked && boxes[0].parentElement.textContent.includes('Slippi Dolphin logs'),
    'Settings has only the original Dolphin checkbox')
  check(!document.body.textContent.includes('What is sent'), 'Settings shows the original form')
  const set = (input, value) => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), 'value').set.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  }
  set(note(), ' Test the Nucleus builder ')
  set(document.querySelector('.bugreport-contact'), ' player@example.invalid ')
  const send = () => [...document.querySelectorAll('button')].find(el => el.textContent === 'Send Report')
  await wait(() => send() && !send().disabled)
  send().click()
  await wait(() => document.querySelector('.bugreport-id'))
  return requests
}

async function runInBrowser(exercise) {
    mkdirSync(scratch, { recursive: true })
    const work = mkdtempSync(join(scratch, 'report-renderer-'))
    let finish
    const result = new Promise(resolve => { finish = resolve })
    const fixture = {
      name: 'report-form-test',
      resolveId: id => id === 'report-form-fixture' ? '\0report-form-fixture' : null,
      load: id => id === '\0report-form-fixture' ? `
        import { createElement } from 'react'
        import { createRoot } from 'react-dom/client'
        import BugReportModal from '/src/settings/BugReportModal.jsx'
        import PlayReportDialog from '/src/play/PlayReportDialog.jsx'
        import { loadGamePaths } from '/src/shared/config/gamePaths.js'
        import '/src/index.css'
        import '/src/settings/Settings.css'
        const root = createRoot(document.getElementById('test'))
        const onClose = () => root.render(null)
        // Like the app, Settings reads the saved game paths at startup before the form opens.
        const mount = (mode, onShelfChanged) => mode === 'games'
          ? root.render(createElement(PlayReportDialog, { onClose, onShelfChanged,
            entries: [{ id: 'retail', name: 'Test game' }], cardId: 'gone' }))
          : loadGamePaths().finally(() => root.render(createElement(BugReportModal, { show: true, onClose })))
        const run = ${exercise}
        run(mount).then(checks => ({ checks }), error => ({ error: error.stack }))
          .then(result => fetch('/report-test-result', { method: 'POST', body: JSON.stringify(result) }))
      ` : null,
      configureServer(server) {
        server.middlewares.use('/report-test-result', (req, res) => {
          let body = ''
          req.on('data', chunk => { body += chunk })
          req.on('end', () => { res.end(); finish(JSON.parse(body)) })
        })
        server.middlewares.use('/report-test.html', async (_req, res) => {
          const html = await server.transformIndexHtml('/report-test.html', `<!doctype html><html><head></head><body><div id="test"
            style="transform: translateZ(0)"></div><script>
            window.electron = { backendPort: location.port, uiApprovalKey: 'test-window', getAppVersion: async () => '0.10.1',
              getElectronDiagnostics: async () => ({ platform: 'win32' }),
              getBackendDiagnostics: async () => ({ alive: true }) }
            localStorage.setItem('slippi_dolphin_path', '/synthetic/dolphin')
            </script><script type="module" src="/@id/report-form-fixture"></script></body></html>`)
          res.setHeader('Content-Type', 'text/html')
          res.end(html)
        })
      },
    }
    const vite = await createServer({ root: frontend, configFile: false, cacheDir: join(work, 'vite'),
      plugins: [react(), fixture], server: { host: '127.0.0.1', port: 0, hmr: false } })
    await vite.listen()
    const port = vite.httpServer.address().port
    const browser = spawn(chrome, [
      '--headless=new', '--disable-background-networking', '--disable-component-update', '--no-first-run', '--no-proxy-server',
      '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
      '--user-data-dir=' + join(work, 'chrome'), `http://127.0.0.1:${port}/report-test.html`,
    ], { stdio: 'ignore', windowsHide: true })
    let timeout
    try {
      const stopped = new Promise((_, reject) => {
        browser.once('error', reject)
        browser.once('exit', code => reject(new Error(`Browser exited (${code})`)))
        timeout = setTimeout(() => reject(new Error('No result from the rendered form')), 35000)
      })
      const outcome = await Promise.race([result, stopped])
      assert.equal(outcome.error, undefined, outcome.error)
      return outcome.checks
    } finally {
      clearTimeout(timeout)
      if (browser.exitCode === null) browser.kill()
      await vite.close()
    }
}

const browserTest = { skip: !playAvailable || (!chrome && 'Set CHROME_BIN to run the renderer test'), timeout: 45000 }

test('the Unlocked form previews both kinds, reports session status, and refreshes stale previews', browserTest, async () => {
  const checks = await runInBrowser(exerciseForm)
  assert.ok(checks.includes('409 refreshes before enabling Send again'))
})

test('Settings sends the original bug-report payload directly', browserTest, async () => {
  assert.deepEqual(await runInBrowser(exerciseSettings), [{
    url: '/api/mex/bugreport', method: 'POST', body: {
      description: 'Test the Nucleus builder', contact: 'player@example.invalid',
      slippiPath: '/synthetic/dolphin', app_version: '0.10.1',
      electron: { platform: 'win32', backend: { alive: true } }, renderer_errors: [],
    },
  }])
})
