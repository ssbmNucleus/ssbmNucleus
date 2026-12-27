const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const { describeFailure, startupReport, saveStartupLog, readStartupLog } = require('../../app/electron/runtime/backend-startup-report');

const NUMPY = ['[stderr] Importing the numpy C-extensions failed.',
  '[stderr] Original error was: DLL load failed while importing _multiarray_umath: Error en una rutina de inicialización de biblioteca de vínculos dinámicos (DLL).'];
const report = {
  version: '0.8.3', attempts: [{ kind: 'library', seconds: 3.2, freeBytes: 5 * 1024 ** 3, output: NUMPY }],
  system: { platform: 'win32', release: '10.0.19045', arch: 'x64', cpu: 'Example CPU', memory: 8 * 1024 ** 3 },
};
const describe = (error, output = [], more = {}) => describeFailure({
  error: Object.assign(new Error('The backend stopped'), { stage: 'loading', file: 'mex_backend.exe', exitCode: 1 }, error),
  output: output.map(line => `[stderr] ${line}`), platform: 'win32', ...more });

test('reported NumPy crash retains the localized cause and host information', () => {
  assert.match(describe({}, NUMPY.map(line => line.slice(9))).message, /NumPy/);
  const text = startupReport(report);
  for (const part of ['0.8.3', '10.0.19045', 'x64', 'Example CPU', '8.0 GiB', '5.0 GiB', '3.2 s', 'inicialización', ...NUMPY])
    assert.ok(text.includes(part), part);
});

test('each cause gets its own kind, and only causes that can pass are retried', () => {
  const cases = [
    ['missing', false, { missing: true }, []],
    ['blocked', true, { code: 'EACCES', exitCode: undefined }, []],
    ['blocked', true, {}, ['ImportError: DLL load failed while importing _core: An Application Control policy has blocked this file.']],
    ['blocked', true, {}, ["OSError: [WinError 225] Operation did not complete successfully because the file contains a virus"]],
    ['blocked', true, { stage: 'opening' }, []],
    ['library', true, { stage: 'opening', exitCode: 0xC0000135 }, []],
    ['library', true, { stage: 'opening' }, ["[PYI-4120:ERROR] Failed to load Python DLL 'C:\\Temp\\_MEI41202\\python313.dll'.", 'LoadLibrary: Acceso denegado.']],
    ['disk', false, { stage: 'opening' }, [], { freeBytes: 20 * 1024 ** 2 }],
    ['disk', false, { stage: 'library' }, ['OSError: [Errno 28] No space left on device']],
    ['busy', true, {}, ['storage_data_lock.DataRootBusyError: This data folder is in use by another Nucleus backend or relocation.']],
    ['port', true, { stage: 'connecting' }, ['OSError: [WinError 10048] Only one usage of each socket address is normally permitted']],
    ['crash', false, {}, ['sqlite3.OperationalError: database disk image is malformed']],
    ['crash', false, { exitCode: 0xC000001D }, []],
    ['crash', false, { stage: 'library' }, []],
  ];
  for (const [kind, autoRetry, error, output, more] of cases) {
    const failure = describe(error, output, more);
    assert.deepEqual([failure.kind, failure.autoRetry], [kind, autoRetry], `${kind}: ${output[0] || JSON.stringify(error)}`);
    assert.ok(failure.title && failure.message && /Retry/.test(failure.step), kind);
  }
});

test('the line shown is the exception that ended it, not its traceback', () => {
  assert.equal(describe({}, ['Traceback (most recent call last):', '  File "app.py", line 3, in <module>', 'KeyError: 1', '',
    'During handling of the above exception, another exception occurred:', '', 'Traceback (most recent call last):',
    '  File "app.py", line 5, in <module>', 'core.config.SettingsError: the settings file is damaged',
    "[PYI-4120:ERROR] Failed to execute script 'app' due to unhandled exception!"]).line,
  'SettingsError: the settings file is damaged');
  assert.equal(describe({ exitCode: 0xC000001D }).line, 'Exit code 0xC000001D');
});

test('reports remove backend secrets and every form of the home path', () => {
  const text = startupReport({ ...report, home: 'C:\\Users\\A.Person', secrets: ['local-token'],
    attempts: [{ output: ['C:\\Users\\A.Person\\Temp\\numpy.pyd', 'C:/Users/A.Person/Temp/numpy.pyd',
      "'c:\\\\users\\\\a.person\\\\x'", 'Token: local-token'] }] });
  assert.doesNotMatch(text, /A\.Person|local-token/i);
  assert.equal(text.match(/\[home\]/g).length, 3);
  assert.match(text, /\[redacted\]/);
});

test('the saved log is what the in-app report reads back; a log folder that cannot be written is no error', async () => {
  const folder = await fs.mkdtemp(path.join(os.tmpdir(), 'nucleus-startup-report-test-'));
  const app = { getPath: () => path.join(folder, 'logs') };
  try {
    assert.equal(await readStartupLog(app), null);
    assert.equal(await saveStartupLog(app, 'why it failed'), path.join(folder, 'logs', 'backend-startup.log'));
    assert.equal(await readStartupLog(app), 'why it failed');
    assert.equal(await saveStartupLog({ getPath: () => { throw new Error('read-only'); } }, 'x'), null);
  } finally { await fs.rm(folder, { recursive: true, force: true }); }
});
