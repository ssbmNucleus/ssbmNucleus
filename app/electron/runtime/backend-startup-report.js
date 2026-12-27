'use strict';

// What a failed backend start means, in plain words, and the log kept of it.
// Everything here works without Python: the backend may never have run.
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');

const LOG_NAME = 'backend-startup.log';
const LOG_READ_LIMIT = 256 * 1024;
// The one-file backend unpacks about 175 MB before Python starts.
const UNPACK_BYTES = 300 * 1024 ** 2;

// Windows exit codes for a DLL that is missing, damaged, blocked or would not initialize.
const DLL_EXITS = new Set([0xC0000135, 0xC0000142, 0xC0000022, 0xC000007B, 0xC0000139]);
const BLOCKED = /WinError (?:4551|1260|225|226)\b|Application Control policy|contains a virus/i;
const NO_SPACE = /No space left on device|WinError 112\b|Errno 28\b/i;
const PORT = /WinError 100(?:13|48)\b|Address already in use|Errno (?:98|48)\]/i;
const LIBRARY = /DLL load failed|Importing the numpy C-extensions failed|Failed to load Python (?:DLL|shared library)|LoadLibrary|No module named|Failed to extract/i;

const stderrLines = output => output.filter(line => line.startsWith('[stderr] ')).map(line => line.slice(9));

// The line that names the cause: the last exception of a traceback, else the last line of stderr.
function lastMeaningfulLine(output) {
  const lines = stderrLines(output).filter(line => /^\S/.test(line)
    && !/^BACKEND_|Failed to execute script|^Traceback |^(?:During handling|The above exception)/.test(line));
  const exception = lines.findLast(line => /^[\w.]*(?:Error|Exception|Exit|Interrupt)\b/.test(line));
  const line = exception || lines.at(-1) || '';
  return line.replace(/^\[PYI-\d+:\w+\] /, '').replace(/^(?:\w+\.)+(?=\w+(?:Error|Exception))/, '').slice(0, 240);
}

function exitText({ exitCode, signal }) {
  if (signal) return signal;
  if (exitCode == null) return '';
  return exitCode >= 0xC0000000 ? `0x${exitCode.toString(16).toUpperCase()}` : String(exitCode);
}

// error: what runtime/backend.js rejected with. Returns the kind, the words for the
// player, and whether the same start can succeed a moment later without them.
function describeFailure({ error, output = [], freeBytes = null, platform = process.platform }) {
  const text = [error.message, ...output].join('\n');
  const line = lastMeaningfulLine(output);
  const file = error.file || 'the backend';
  const early = error.stage === 'opening' || error.stage === 'loading';
  const guard = platform === 'win32' ? 'your antivirus or Windows Security' : 'your security software';
  const step = `Open ${guard}, allow ${file}, then press Retry.`;

  if (error.missing || error.code === 'ENOENT') return { kind: 'missing', autoRetry: false, line: '',
    title: 'A Nucleus file is missing', message: `${file} is gone. Antivirus programs sometimes remove it by mistake.`,
    step: `Restore ${file} from your antivirus's quarantine and press Retry. If it is not there, install Nucleus again.` };
  if (error.code || BLOCKED.test(text)) return { kind: 'blocked', autoRetry: true, line,
    title: 'Nucleus was blocked from starting', message: `Your computer would not let ${file} run. This is usually an antivirus.`, step };
  if (NO_SPACE.test(text) || (error.stage === 'opening' && freeBytes !== null && freeBytes < UNPACK_BYTES)) return {
    kind: 'disk', autoRetry: false, line,
    title: 'The drive is full', message: 'Nucleus needs about 300 MB of free space on the drive with its data folder.',
    step: 'Free some space on that drive, then press Retry.' };
  if (/DataRootBusyError/.test(text)) return { kind: 'busy', autoRetry: true, line: '',
    title: 'The Nucleus data folder is in use', message: 'Another copy of Nucleus is still using it.',
    step: 'Close every Nucleus window and press Retry. If that does not help, restart your computer.' };
  if (PORT.test(text)) return { kind: 'port', autoRetry: true, line,
    title: 'Nucleus could not open its local port', message: 'Another program is using it, or a firewall is blocking it.',
    step: 'Press Retry to try another port. If it fails again, allow Nucleus in your firewall or VPN.' };
  if (LIBRARY.test(text) || DLL_EXITS.has(error.exitCode)) return { kind: 'library', autoRetry: true,
    line: line || `Exit code ${exitText(error)}`,
    title: 'A part of Nucleus could not load',
    message: /numpy|_multiarray_umath/i.test(text) ? 'A bundled library (NumPy) could not load.'
      : 'One of its files is missing, damaged or blocked.',
    step: `Press Retry. If it fails again, allow ${file} in ${guard}, then install Nucleus again.` };
  // Python and the unpacker both say why they stop. An early end with no reason came from outside.
  if (early && !line && !(error.exitCode >= 0xC0000000)) return { kind: 'blocked', autoRetry: true, line: '',
    title: 'Something closed Nucleus while it was starting', message: `${file} was stopped before it could run. This is usually an antivirus.`, step };
  return { kind: 'crash', autoRetry: false, line: line || `Exit code ${exitText(error)}`,
    title: 'Nucleus hit an error while starting', message: 'It stopped with this error:',
    step: 'Press Retry. If it happens again, copy the log and send it to us on Discord.' };
}

// heading + one block per attempt, with secrets and the home folder removed: the
// backend can fail before its own report scrubber is available.
function startupReport({ version, heading = 'backend startup failure', attempts, secrets = [], home = os.homedir(),
  when = new Date(), system = { platform: os.platform(), release: os.release(), arch: os.arch(),
    cpu: os.cpus()[0]?.model || 'Unknown', memory: os.totalmem() } }) {
  let report = [
    `Nucleus ${version} — ${heading}`,
    `When: ${when.toISOString()}`,
    `OS: ${system.platform} ${system.release} (${system.arch})`,
    `CPU: ${system.cpu}`,
    `Memory: ${(system.memory / 1024 ** 3).toFixed(1)} GiB`,
    ...attempts.flatMap(({ kind, seconds, freeBytes, output }, index) => ['',
      `--- Start ${index + 1}${kind ? `: ${kind}` : ''}${seconds != null ? ` after ${seconds} s` : ''} ---`,
      ...(freeBytes != null ? [`Free space: ${(freeBytes / 1024 ** 3).toFixed(1)} GiB`] : []),
      ...output]),
  ].join('\n');
  for (const secret of secrets.filter(Boolean)) report = report.split(secret).join('[redacted]');
  return withoutHome(report, home);
}

function withoutHome(text, home = os.homedir()) {
  if (!home) return text;
  const pattern = home.split(/[\\/]+/).map(part => part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('[\\\\/]+');
  return text.replace(new RegExp(pattern, 'gi'), '[home]');
}

const logFile = app => path.join(app.getPath('logs'), LOG_NAME);

// Keep one bounded report. Returns its path, or null when it could not be saved.
async function saveStartupLog(app, report) {
  try {
    const file = logFile(app);
    await fs.mkdir(path.dirname(file), { recursive: true });
    await fs.writeFile(file, report, { encoding: 'utf8', mode: 0o600 });
    return file;
  } catch { return null; }
}

// The last saved report, for the in-app bug report. Null when there is none.
async function readStartupLog(app) {
  try { return (await fs.readFile(logFile(app), 'utf8')).slice(0, LOG_READ_LIMIT); } catch { return null; }
}

module.exports = { describeFailure, exitText, lastMeaningfulLine, startupReport, withoutHome, saveStartupLog, readStartupLog };
