'use strict';

// The Flask backend as an owned child process: launch, the BACKEND_PORT
// handshake, the output kept for backend-diagnostics and the startup log, and
// the graceful-then-forced shutdown on quit. What the player sees while it
// starts, or when it cannot, is backend-startup.js.
// main.js owns the child's environment (the release gates) and the secrets.
const { spawn } = require('child_process');
const http = require('http');
const net = require('net');
const path = require('path');
const { BackendPortParser } = require('./backend-port-parser');
const { backendLaunch } = require('./backend-launch');
const { exitText } = require('./backend-startup-report');
const { terminateOwnedChild } = require('./owned-child-shutdown');

const BACKEND_OUTPUT_BUFFER_LINES = 80;
// All of a start's output is kept until its port answers: a traceback can be longer than the ring above.
const STARTUP_OUTPUT_LINES = 2000;

// Whether the announced port takes connections yet.
function portAnswers(port) {
  return new Promise((resolve) => {
    const socket = net.connect({ host: '127.0.0.1', port });
    socket.once('connect', () => { socket.destroy(); resolve(true); });
    socket.once('error', () => resolve(false));
  });
}

// environment(): the env the child is spawned with, built at spawn time.
// onExit({code, signal}): the backend died after startup while the app was not
// quitting. Nothing in the window can work after that, so main.js tells it.
// ctx.backendPort is written here once the backend announces its port.
function createBackendRuntime({ app, ctx, isDev, appRoot, resourcesPath, environment,
  onExit = () => {}, spawnProcess = spawn, answers = portAnswers }) {
  let pythonProcess = null;
  let backendStartupError = null;
  // Set once when the running backend dies outside a quit; read by diagnostics
  // so a window that reloads after the event still knows.
  let backendExit = null;
  const backendOutputBuffer = [];
  let startup = { output: [], startedAt: 0, endedAt: null, cancel: () => {} };

  function recordLine(stream, line) {
    if (!line) return;
    const entry = `[${stream}] ${line}`;
    backendOutputBuffer.push(entry);
    if (backendOutputBuffer.length > BACKEND_OUTPUT_BUFFER_LINES) backendOutputBuffer.shift();
    if (startup.endedAt === null) {
      startup.output.push(entry);
      if (startup.output.length > STARTUP_OUTPUT_LINES) startup.output.shift();
    }
  }

  const startupSeconds = () => Math.round(((startup.endedAt ?? Date.now()) - startup.startedAt) / 100) / 10;

  // Resolves with the port once it takes connections. Rejects when the start
  // ends: never because it is slow, which only the player can call a failure.
  // The error carries stage and file, plus missing, code (spawn), exitCode and
  // signal, or canceled. onStage(stage): opening, loading, library, connecting.
  function start({ onStage = () => {} } = {}) {
    console.log('[Electron] Starting Flask backend...');
    ctx.backendPort = null;
    backendStartupError = null;
    const run = { output: [], startedAt: Date.now(), endedAt: null, cancel: () => {} };
    startup = run;
    let stage = 'opening';
    let file = 'the backend';
    const setStage = (next) => {
      stage = next;
      recordLine('nucleus', `${startupSeconds()} s: ${next}`);
      onStage(next);
    };

    return new Promise((resolve, reject) => {
      let settled = false;
      const fail = (message, fields = {}) => {
        if (settled) return;
        settled = true;
        recordLine('nucleus', `${startupSeconds()} s: ${message}`);
        run.endedAt = Date.now();
        reject(Object.assign(new Error(message), { stage, file }, fields));
      };
      run.cancel = () => fail('Stopped by the player', { canceled: true });
      setStage('opening');

      let launch;
      try {
        launch = backendLaunch({ isDev, appRoot, resourcesPath });
      } catch (error) {
        file = path.basename(error.file || file);
        fail(error.message, { missing: true });
        return;
      }
      file = path.basename(launch.command);

      // Spawn options with hidden window
      const spawnOptions = {
        cwd: launch.cwd,
        stdio: ['ignore', 'pipe', 'pipe'],
        env: environment()
      };

      // Hide CMD window on Windows
      if (process.platform === 'win32') {
        spawnOptions.windowsHide = true;
      } else {
        // Own a process GROUP on Unix. Shutdown signals -pythonProcess.pid, which
        // only reaches a group if the child is a group leader -- without this the
        // kill silently hits just the backend and leaves mexcli/hsdrawviewer
        // children (and the port they hold) behind. Observed on Linux: quitting
        // the app left the renderer alive still holding port 5000.
        spawnOptions.detached = true;
      }

      let child;
      try {
        child = spawnProcess(launch.command, launch.args, spawnOptions);
      } catch (error) {
        // Windows refusals Node has no name for ("spawn UNKNOWN") are thrown, not emitted.
        fail(error.message, { code: error.code });
        return;
      }
      pythonProcess = child;

      const acceptReportedPort = async (port) => {
        if (settled || stage === 'connecting') return;
        setStage('connecting');
        // The backend names its port just before it listens on it.
        while (!settled && !(await answers(port))) await new Promise(next => setTimeout(next, 50));
        if (settled) return;
        settled = true;
        run.endedAt = Date.now();
        ctx.backendPort = port;
        console.log(`[Electron] Flask backend running on port ${port}`);
        resolve(port);
      };

      const flushes = [];
      const listen = (pipe, stream, log) => {
        const ports = new BackendPortParser();
        let partial = '';
        const record = (line) => {
          const [, named] = line.match(/^BACKEND_STAGE:(loading|library)$/) || [];
          if (!named) recordLine(stream, line);
          else if (!settled) setStage(named);
        };
        pipe.on('data', (data) => {
          const output = data.toString();
          log(output.trim());
          const lines = (partial + output).split(/\r?\n/);
          partial = lines.pop();
          lines.forEach(record);
          for (const port of ports.feed(output)) void acceptReportedPort(port);
        });
        flushes.push(() => { record(partial); partial = ''; });
      };
      listen(child.stdout, 'stdout', text => console.log(`[Flask] ${text}`));
      listen(child.stderr, 'stderr', text => console.error(`[Flask Error] ${text}`));

      child.on('close', (code, signal) => {
        console.log(`[Flask] Process exited with code ${code}`);
        flushes.forEach(flush => flush());
        // A child already let go was stopped by Nucleus. Its exit code (1 from
        // taskkill) says nothing about the backend, so it is not reported.
        if (pythonProcess !== child) return;
        pythonProcess = null;
        if (!settled) {
          fail(`The backend stopped before it was ready (${exitText({ exitCode: code, signal })})`,
            { exitCode: code, signal: signal || null });
          return;
        }
        // stopForQuit is the only intended way the running backend ends.
        if (ctx.isQuitting) return;
        backendExit = { code, signal: signal || null };
        recordLine('exit', `Backend stopped (code ${code}${signal ? `, ${signal}` : ''})`);
        onExit(backendExit);
      });

      child.on('error', (err) => {
        console.error('[Flask] Failed to start:', err);
        if (settled) recordLine('error', err.message);
        else fail(err.message, { code: err.code });
      });
    });
  }

  // The backend-diagnostics IPC snapshot.
  function diagnostics() {
    return {
      startupError: backendStartupError,
      output: backendOutputBuffer.slice(),
      pid: pythonProcess ? pythonProcess.pid : null,
      alive: pythonProcess !== null && !pythonProcess.killed,
      port: ctx.backendPort,
      exit: backendExit,
    };
  }

  // After start() rejected: keep the reason for backend-diagnostics and stop
  // the child that never announced a port.
  async function discardFailedStart(err) {
    console.error('[Electron] Failed to start Flask backend:', err.message);
    backendStartupError = err.message;
    const failedChild = pythonProcess;
    pythonProcess = null;
    await terminateOwnedChild(failedChild).catch(error => console.error('[Backend] Cleanup failed:', error.message));
  }

  // One shutdown attempt against the backend. Resolves {deferred, operations}:
  // deferred=true means the backend answered 409 because a critical operation
  // (ISO export/save/download) is still in flight and exiting now would leave
  // the user a truncated file. Any error/timeout counts as NOT deferred -- the
  // backend is unreachable or already gone, so the caller proceeds to kill.
  function requestBackendShutdown() {
    return new Promise((resolve) => {
      const req = http.request({
        hostname: '127.0.0.1',
        port: ctx.backendPort,
        path: '/api/mex/shutdown',
        method: 'POST',
        headers: { 'X-Nucleus-Token': ctx.backendToken },
        timeout: 2000
      }, (res) => {
        let body = '';
        res.on('data', (chunk) => { body += chunk; });
        res.on('end', () => {
          let operations = [];
          try { operations = JSON.parse(body).operations || []; } catch (e) { /* not JSON */ }
          resolve({ deferred: res.statusCode === 409, operations });
        });
      });

      req.on('error', (err) => {
        console.log('[Electron] Shutdown request failed:', err.message);
        resolve({ deferred: false, operations: [] });
      });

      req.on('timeout', () => {
        console.log('[Electron] Shutdown request timed out');
        req.destroy();
        resolve({ deferred: false, operations: [] });
      });

      req.end();
    });
  }

  // The backend half of app 'before-quit'. While the child is alive this holds
  // the quit (event.preventDefault, synchronously), asks the backend to stop,
  // force-kills what is left, and quits again.
  async function stopForQuit(event) {
    // Kill Flask backend
    if (pythonProcess && !pythonProcess.killed) {
      event.preventDefault(); // Prevent immediate quit
      const starting = !ctx.backendPort; // nothing to ask yet, and 5000 may be another program
      console.log('[Electron] Attempting graceful Flask shutdown...');

      try {
        // Poll while the backend defers (critical op in flight). Bounded: an
        // export can legitimately run long, but past the deadline we fall back
        // to the old force-kill rather than lingering forever.
        const deadline = Date.now() + 120000;
        while (!starting) {
          const result = await requestBackendShutdown();
          if (!result.deferred) break;
          if (Date.now() >= deadline) {
            console.log('[Electron] Giving up on deferred shutdown:', result.operations);
            break;
          }
          console.log('[Electron] Shutdown deferred by backend:', result.operations);
          await new Promise(resolve => setTimeout(resolve, 1000));
        }

        // Give it a moment to shut down
        if (!starting) await new Promise(resolve => setTimeout(resolve, 1000));
      } catch (e) {
        console.log('[Electron] Could not reach shutdown endpoint:', e.message);
      }

      // Now force kill if still running
      if (pythonProcess && !pythonProcess.killed) {
        console.log('[Electron] Force killing Flask process...');

        const ownedChild = pythonProcess;
        terminateOwnedChild(ownedChild).catch((error) => {
          console.error('[Electron] Failed to terminate owned backend child:', error);
        }).finally(() => {
          pythonProcess = null;
          app.quit();
        });
      } else {
        pythonProcess = null;
        app.quit();
      }
    }
  }

  return { start, diagnostics, discardFailedStart, stopForQuit, startupSeconds,
    cancelStart: () => startup.cancel(), startupOutput: () => startup.output.slice() };
}

module.exports = { createBackendRuntime };
