'use strict';

// Real child processes and files stand in for the backend, so the causes are the
// ones the operating system reports. Only the window is a stand-in.
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { EventEmitter, once } = require('node:events');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createBackendRuntime } = require('../../app/electron/runtime/backend');
const { createBackendStartup } = require('../../app/electron/runtime/backend-startup');

const root = fs.mkdtempSync(path.join(os.tmpdir(), 'nucleus-backend-startup-'));
test.after(() => fs.rmSync(root, { recursive: true, force: true }));
const EXE = process.platform === 'win32' ? 'mex_backend.exe' : 'mex_backend';
const alive = pid => { try { process.kill(pid, 0); return true; } catch { return false; } };

const SERVE = `const s = require('net').createServer(c => c.end()).listen(0, '127.0.0.1', () =>
  console.log('BACKEND_PORT:' + s.address().port));`;

// scripts: the JavaScript each start runs, in order (the last one repeats). With
// `file`, the packaged exe itself is that content and is really spawned.
function harness(t, { scripts, file, ...timers }) {
  const resourcesPath = fs.mkdtempSync(path.join(root, 'run-'));
  const exe = path.join(resourcesPath, 'backend', EXE);
  fs.mkdirSync(path.dirname(exe));
  if (file !== null) fs.writeFileSync(exe, file ?? '', { mode: 0o755 });
  const children = [];
  const app = Object.assign(new EventEmitter(), { getVersion: () => '9.9.9', getPath: () => path.join(resourcesPath, 'logs'), quit() {} });
  const ctx = { isQuitting: false };
  const exits = [];
  const backend = createBackendRuntime({ app, ctx, isDev: false, appRoot: root, resourcesPath, environment: () => process.env,
    onExit: exit => exits.push(exit),
    ...(scripts ? { spawnProcess: (_command, _args, options) => {
      const child = spawn(process.execPath, ['-e', scripts[Math.min(children.length, scripts.length - 1)]],
        { ...options, env: process.env });
      children.push(child);
      return child;
    } } : {}) });
  const shown = [];
  const screen = new EventEmitter();
  let click;
  let copied = null;
  const startup = createBackendStartup({ app, backend, ctx, secrets: ['s3cret'],
    clipboard: { writeText: async text => { copied = text; } }, shell: { showItemInFolder() {} },
    createWindow: ({ onAction }) => { click = onAction; return { close() {}, show: (state) => { shown.push(state); screen.emit(state.view, state); } }; },
    showAfterMs: 60_000, slowAfterMs: 60_000, autoRetryDelayMs: 10, ...timers });
  t.after(async () => { ctx.isQuitting = true; await backend.discardFailedStart(new Error('test over')); });
  return { startup, backend, ctx, exits, children, shown, app, click: action => click(action), copied: () => copied,
    on: async view => (await once(screen, view))[0] };
}

test('a normal start resolves once the port answers, and shows no window', async (t) => {
  const h = harness(t, { scripts: [SERVE] });
  assert.equal(await h.startup.run(), true);
  assert.ok(h.ctx.backendPort > 0);
  assert.deepEqual(h.shown, []);
  assert.equal(await h.startup.readLog(), null);
});

test('an error at startup shows its last line, keeps all of its output, and Retry starts again', async (t) => {
  const crash = `for (let i = 0; i < 200; i++) console.error('  File "deep.py", line ' + i);
    console.error('ValueError: bad settings s3cret'); process.exitCode = 1;`;
  const h = harness(t, { scripts: [crash, SERVE] });
  const done = h.startup.run();
  const failed = await h.on('failed');
  assert.equal(h.children.length, 1);
  assert.match(failed.line, /^ValueError: bad settings/);
  const log = fs.readFileSync(failed.logPath, 'utf8');
  for (const part of ['line 0\n', 'line 199\n', 'ValueError', '(1)']) assert.ok(log.includes(part), part);
  assert.doesNotMatch(log, /s3cret/);
  await h.click('copy');
  assert.equal(h.copied(), log);
  h.click('retry');
  assert.equal(await done, true);
  assert.match(await h.startup.readLog(), /started after trouble[\s\S]*ValueError[\s\S]*Start 2/);
});

test('Quit on the failure screen ends the launch', async (t) => {
  const h = harness(t, { scripts: ["console.error('ValueError: x'); process.exitCode = 1"] });
  const done = h.startup.run();
  await h.on('failed');
  h.click('quit');
  assert.equal(await done, false);
});

test('a slow start is never ended by Nucleus: it asks, and carries on by itself', async (t) => {
  const h = harness(t, { scripts: [`console.log('BACKEND_STAGE:library'); setTimeout(() => { ${SERVE} }, 900)`], slowAfterMs: 250 });
  const done = h.startup.run();
  const slow = await h.on('slow');
  assert.match(slow.stage, /library/);
  h.click('wait');
  assert.equal(h.shown.at(-1).view, 'starting');
  await h.on('slow');                          // asks again later
  assert.equal(await done, true);
  assert.equal(h.children.length, 1);
  assert.match(await h.startup.readLog(), /s: library/);   // a slow start leaves its stage times behind
});

test('Retry while waiting stops the old backend, and its forced exit is not reported as a crash', async (t) => {
  const h = harness(t, { scripts: ['setInterval(() => {}, 1000)', SERVE], slowAfterMs: 300 });
  const done = h.startup.run();
  await h.on('slow');
  const first = h.children[0].pid;
  h.click('retry');
  assert.equal(await done, true);
  assert.equal(alive(first), false);
  assert.deepEqual(h.exits, []);
  assert.equal(h.backend.diagnostics().exit, null);
  const log = await h.startup.readLog();
  assert.match(log, /restarted by the player/);
  assert.doesNotMatch(log, /Backend stopped \(code/);
});

test('Quit while waiting stops the backend', async (t) => {
  const h = harness(t, { scripts: ['setInterval(() => {}, 1000)'], slowAfterMs: 300 });
  const done = h.startup.run();
  await h.on('slow');
  h.click('quit');
  assert.equal(await done, false);
  assert.equal(alive(h.children[0].pid), false);
});

test('a backend killed at launch is retried once by itself, then blamed on security software', async (t) => {
  const recovers = harness(t, { scripts: ['process.exit(1)', SERVE] });
  assert.equal(await recovers.startup.run(), true);
  assert.deepEqual(recovers.shown, []);
  assert.match(await recovers.startup.readLog(), /Start 1: blocked/);

  const stays = harness(t, { scripts: ['process.exit(1)'] });
  const done = stays.startup.run();
  const failed = await stays.on('failed');
  assert.equal(stays.children.length, 2);
  assert.match(failed.step, /allow mex_backend/);
  stays.click('quit');
  assert.equal(await done, false);
});

test('a removed backend file is named', async (t) => {
  const h = harness(t, { file: null });
  const done = h.startup.run();
  const failed = await h.on('failed');
  assert.match(failed.title, /missing/);
  assert.match(failed.message, /mex_backend/);
  assert.match(fs.readFileSync(failed.logPath, 'utf8'), /Backend file not found/);
  h.click('quit');
  await done;
});

test('a file the system refuses to run is a blocked start', { skip: process.platform !== 'win32' && 'Windows refusal' }, async (t) => {
  const h = harness(t, { file: 'emptied by an antivirus' });
  const done = h.startup.run();
  const failed = await h.on('failed');
  assert.match(failed.title, /blocked/);
  assert.equal(failed.line, '');              // "spawn UNKNOWN" helps nobody but the log
  assert.match(fs.readFileSync(failed.logPath, 'utf8'), /spawn /);
  h.click('quit');
  await done;
});

test('a port taken between its choice and its use is a failed start, not a ready one', async (t) => {
  const taken = "console.log('BACKEND_PORT:1'); console.error('OSError: [WinError 10048] Only one usage of each socket address'); setTimeout(() => process.exit(1), 100)";
  const h = harness(t, { scripts: [taken, SERVE] });
  assert.equal(await h.startup.run(), true);
  assert.equal(h.children.length, 2);
  assert.match(await h.startup.readLog(), /Start 1: port/);
});

test('a second launch while it starts brings the window up', async (t) => {
  const h = harness(t, { scripts: [`setTimeout(() => { ${SERVE} }, 400)`] });
  const done = h.startup.run();
  h.app.emit('second-instance');
  assert.equal(h.shown.at(-1).view, 'starting');
  assert.equal(await done, true);
});

test('a crash while the app runs keeps the last output for the next report', async (t) => {
  const h = harness(t, { scripts: [`${SERVE} setTimeout(() => { console.error('MemoryError'); process.exit(3); }, 300)`] });
  assert.equal(await h.startup.run(), true);
  await once(h.children[0], 'close');
  assert.deepEqual(h.exits, [{ code: 3, signal: null }]);
  await h.startup.recordExit();
  assert.match(await h.startup.readLog(), /stopped while running[\s\S]*MemoryError[\s\S]*code 3/);
});

test('quitting while it starts stops the backend without asking whatever is on port 5000', async (t) => {
  const h = harness(t, { scripts: ['setInterval(() => {}, 1000)'] });
  const done = h.startup.run();
  await once(h.children[0], 'spawn');
  h.ctx.isQuitting = true;
  const began = Date.now();
  await h.backend.stopForQuit({ preventDefault() {} });
  assert.equal(await done, false);
  assert.ok(Date.now() - began < 1000);       // the polite shutdown waits a second
  assert.equal(alive(h.children[0].pid), false);
});
