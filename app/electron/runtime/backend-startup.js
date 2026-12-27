'use strict';

// Getting the backend up, from the player's side. A start is never called a
// failure while its process is alive: after a few seconds a small window says
// what it is doing, and after a minute it offers Keep waiting or Retry. A start
// that ended says why (backend-startup-report.js) and offers Retry. Causes that
// pass by themselves, such as an antivirus's first scan, are retried once first.
const fs = require('node:fs/promises');
const { describeFailure, startupReport, withoutHome, saveStartupLog, readStartupLog } = require('./backend-startup-report');

const SHOW_AFTER_MS = 8_000;
const SLOW_AFTER_MS = 60_000;
const AUTO_RETRY_DELAY_MS = 2_000;

const STAGES = {
  opening: 'Opening its files…',
  loading: 'Loading…',
  library: 'Checking your library…',
  connecting: 'Almost ready…',
};

// window: runtime/startup-window.js ({show, close}); its buttons call onAction.
function createBackendStartup({ app, backend, clipboard, shell, ctx, secrets, createWindow,
  showAfterMs = SHOW_AFTER_MS, slowAfterMs = SLOW_AFTER_MS, autoRetryDelayMs = AUTO_RETRY_DELAY_MS }) {
  const attempts = [];
  let state = null;       // what the window shows, or would show once it opens
  let visible = false;
  let finish = null;      // ends the failure screen with 'retry' or 'quit'
  let quit = false;
  let failedLog = null;   // the text of the failure on screen: what is saved is what is copied
  const window = createWindow({ onAction });

  const current = () => ({ output: backend.startupOutput(), seconds: backend.startupSeconds() });
  const report = (heading, starts = [...attempts, current()]) => startupReport({
    version: app.getVersion(), heading, secrets, attempts: starts });

  function render(next) {
    state = { ...state, ...next };
    if (visible) window.show(state);
  }
  function reveal() { visible = true; if (state) window.show(state); }

  async function onAction(action) {
    if (action === 'copy') {
      try { await clipboard.writeText(failedLog || report()); render({ copied: true }); }
      catch (error) { console.error('[Backend] Could not copy the startup log:', error.message); }
    } else if (action === 'log') {
      const file = state?.logPath || await saveStartupLog(app, report());
      if (file) shell.showItemInFolder(file);
    } else if (action === 'wait') {
      render({ view: 'starting' });
    } else if (action === 'retry' || action === 'quit') {
      if (action === 'quit') quit = true;
      if (finish) finish(action);
      else backend.cancelStart();
    }
  }

  async function freeSpace() {
    try {
      const { bavail, bsize } = await fs.statfs(process.env.TEMP || process.env.TMPDIR || '/tmp');
      return bavail * bsize;
    } catch { return null; }
  }

  async function startOnce() {
    render({ view: 'starting', stage: STAGES.opening, since: Date.now(), copied: false, logPath: null });
    const slow = setInterval(() => { reveal(); render({ view: 'slow' }); }, slowAfterMs);
    try {
      await backend.start({ onStage: stage => render({ stage: STAGES[stage] }) });
    } finally { clearInterval(slow); }
  }

  // Resolves true once the backend answers, false when the player quits instead.
  async function run() {
    const onSecondLaunch = () => reveal();
    app.on('second-instance', onSecondLaunch);
    const opening = setTimeout(reveal, showAfterMs);
    let autoRetried = false;
    try {
      for (;;) {
        try {
          await startOnce();
          if (attempts.length || backend.startupSeconds() * 1000 >= slowAfterMs)
            await saveStartupLog(app, report('backend started after trouble'));
          return true;
        } catch (error) {
          const { output, seconds } = current();
          await backend.discardFailedStart(error);
          if (quit || ctx.isQuitting) return false;
          const freeBytes = await freeSpace();
          const failure = error.canceled ? { kind: 'restarted by the player' }
            : describeFailure({ error, output, freeBytes });
          attempts.push({ error, kind: failure.kind, seconds, freeBytes, output });
          if (attempts.length > 5) attempts.shift();
          if (error.canceled) continue;
          if (failure.autoRetry && !autoRetried) {
            autoRetried = true;
            await saveStartupLog(app, report(undefined, attempts));
            render({ view: 'starting', stage: 'Trying again…' });
            await new Promise(resolve => setTimeout(resolve, autoRetryDelayMs));
            if (quit || ctx.isQuitting) return false;
            continue;
          }
          state = { view: 'failed', title: failure.title, message: failure.message, step: failure.step,
            line: withoutHome(failure.line) };
          failedLog = report(undefined, attempts);
          state.logPath = await saveStartupLog(app, failedLog);
          const chosen = new Promise(resolve => { finish = resolve; });
          reveal();
          const action = await chosen;
          finish = failedLog = null;
          if (action === 'quit') return false;
        }
      }
    } finally {
      clearTimeout(opening);
      app.removeListener('second-instance', onSecondLaunch);
    }
  }

  // The backend died while the app was in use: keep its last output for the next report.
  function recordExit() {
    const { output } = backend.diagnostics();
    return saveStartupLog(app, report('backend stopped while running', [{ output }]));
  }

  return { run, recordExit, close: () => window.close(), readLog: () => readStartupLog(app) };
}

module.exports = { createBackendStartup };
