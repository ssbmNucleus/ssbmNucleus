// Add to Nucleus with the app closed: the link starts the app, so its question comes up while the
// app is still on its loading screen. The real page (main.jsx) runs here in a hidden browser.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { createServer } from 'vite'

const frontend = fileURLToPath(new URL('../../../', import.meta.url))
const scratch = fileURLToPath(new URL('../../../../scratch/', import.meta.url))
const chrome = [
  process.env.CHROME_BIN,
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/usr/bin/chromium',
  '/usr/bin/google-chrome',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
].find(path => path && existsSync(path))

// Runs in the page before the app. window.electron hands over the links as the main process does
// (protocol-handoff.js): the first when the window says it is ready, the next once that is answered.
function startPage() {
  const links = ['First', 'Second'].map(title => ({ title, url: `https://ssbmnucleus.net/${title}.zip` }))
  const requests = []
  let deliver
  const next = () => { if (links.length) Promise.resolve(deliver(links.shift())).then(next) }
  window.electron = new Proxy({
    backendPort: location.port, uiApprovalKey: 'test-window', platform: 'win32',
    onNucleusImport: callback => { deliver = callback; return () => {} },
    protocolRendererReady: async () => next(),
  }, { get: (own, name) => name in own ? own[name] : String(name).startsWith('on') ? () => () => {} : async () => null })

  let finishLoading
  const loading = new Promise(resolve => { finishLoading = resolve })
  const pageFetch = window.fetch
  window.fetch = async (input, init) => {
    const url = String(input?.url || input)
    if (url.includes('/test-result')) return pageFetch(input, init)
    requests.push(url + (init?.body || ''))
    if (url.includes('/setup/status')) { await loading; return Response.json({ complete: true }) }
    return Response.json({ success: true, problems: [], jobs: [], confirmations: [], reports: [], metadata: { characters: {} } })
  }

  const wait = async (what, ready) => {
    for (let attempt = 0; attempt < 400; attempt++) {
      if (ready()) return
      await new Promise(resolve => setTimeout(resolve, 25))
    }
    throw new Error(`Timed out: ${what}. The page shows: ${document.body.innerText.slice(0, 400)}`)
  }
  const question = () => document.querySelector('.app-dialog-message')?.textContent || ''
  const answer = label => [...document.querySelectorAll('.app-dialog button')].find(b => b.textContent.trim() === label).click()
  const run = async () => {
    await wait('the question on the loading screen', () => question().includes('First') && document.querySelector('.app-loading'))
    finishLoading()
    await wait('the app itself', () => document.querySelector('.app-header'))
    await new Promise(resolve => setTimeout(resolve, 300))
    const kept = question().includes('First')
    if (kept) answer('Import')
    else return { kept }
    await wait('the next link', () => question().includes('Second'))
    answer('Cancel')
    await wait('the download', () => requests.some(r => r.includes('First.zip')))
    return { kept, second: requests.some(r => r.includes('Second.zip')) }
  }
  addEventListener('load', () => run().catch(error => ({ error: error.message }))
    .then(result => fetch('/test-result', { method: 'POST', body: JSON.stringify(result) })))
}

test('an import question asked on the loading screen stays until it is answered', {
  skip: !chrome && 'Set CHROME_BIN to run the page', timeout: 60000,
}, async () => {
  mkdirSync(scratch, { recursive: true })
  const work = mkdtempSync(join(scratch, 'report-renderer-'))
  let finish
  const result = new Promise(resolve => { finish = resolve })
  const page = {
    name: 'cold-start-page',
    configureServer(server) {
      server.middlewares.use('/test-result', (req, res) => {
        let body = ''
        req.on('data', chunk => { body += chunk })
        req.on('end', () => { res.end(); finish(JSON.parse(body)) })
      })
      server.middlewares.use('/cold-start.html', async (_req, res) => {
        res.setHeader('Content-Type', 'text/html')
        res.end(await server.transformIndexHtml('/cold-start.html', `<!doctype html><html><body><div id="root"></div>
          <script>(${startPage})()</script><script type="module" src="/src/main.jsx"></script></body></html>`))
      })
    },
  }
  const vite = await createServer({ root: frontend, configFile: false, cacheDir: join(work, 'vite'), logLevel: 'error',
    plugins: [react(), page], server: { host: '127.0.0.1', port: 0, hmr: false } })
  await vite.listen()
  const browser = spawn(chrome, [
    '--headless=new', '--disable-background-networking', '--disable-component-update', '--no-first-run', '--no-proxy-server',
    '--mute-audio', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1', '--user-data-dir=' + join(work, 'chrome'),
    `http://127.0.0.1:${vite.httpServer.address().port}/cold-start.html`,
  ], { stdio: 'ignore', windowsHide: true })
  let timeout
  try {
    const outcome = await Promise.race([result, new Promise((_, reject) => {
      browser.once('error', reject)
      browser.once('exit', code => reject(new Error(`Browser exited (${code})`)))
      timeout = setTimeout(() => reject(new Error('No result from the page')), 50000)
    })])
    assert.deepEqual(outcome, { kept: true, second: false })
  } finally {
    clearTimeout(timeout)
    if (browser.exitCode === null) browser.kill()
    await vite.close()
  }
})
