'use strict';

// No Electron dependency: the host owns dialogs, trusted IPC and startup order.
const fs = require('node:fs/promises');
const { constants } = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const crypto = require('node:crypto');
const { spawn } = require('node:child_process');
const { isDeepStrictEqual } = require('node:util');

const MARKER = '.nucleus-data-location.json';
const INCOMPLETE_MARKER = '.nucleus-move-incomplete';
const INCOMPLETE_MOVE = 'This folder is an unfinished Nucleus data move. Use your original data folder.';
const SELECTION_CHANGED = 'The selected data folder or its saved location changed. Review the folder and try again.';

function isMoveStage(folder) {
  return typeof folder === 'string' && path.basename(folder).toLowerCase().startsWith('.nucleus-move-');
}
function defaultDataRoot({ platform = process.platform, env = process.env, home = os.homedir() } = {}) {
  if (platform === 'win32') return path.join(env.LOCALAPPDATA || path.join(home, 'AppData', 'Local'), 'SSBM Nucleus');
  if (platform === 'darwin') return path.join(home, 'Library', 'Application Support', 'SSBM Nucleus');
  return path.join(home, '.melee-nexus');
}
function contains(parent, child) {
  const relative = path.relative(parent, child);
  return relative === '' || (!relative.startsWith(`..${path.sep}`) && relative !== '..' && !path.isAbsolute(relative));
}
async function exists(file) {
  try { await fs.lstat(file); return true; } catch (error) { if (error.code === 'ENOENT') return false; throw error; }
}
async function safePath(raw, { missingLeaf = false } = {}) {
  if (typeof raw !== 'string' || !raw.trim() || !path.isAbsolute(raw) || raw.includes('\0')) throw new Error('Choose an absolute local folder path.');
  const resolved = path.resolve(raw);
  if (resolved === path.parse(resolved).root) throw new Error('Choose a dedicated data folder, not a drive root.');
  if (process.platform === 'win32' && (resolved.startsWith('\\\\') || resolved.slice(2).includes(':'))) throw new Error('Choose a local drive folder, not a network or device path.');
  // Reject links/junctions at every existing ancestor, including the leaf.
  for (let current = resolved; ; current = path.dirname(current)) {
    try {
      const stat = await fs.lstat(current);
      if (stat.isSymbolicLink() || !stat.isDirectory()) throw new Error(`Storage path is not an ordinary directory: ${current}`);
    } catch (error) {
      if (!(error.code === 'ENOENT' && missingLeaf && current === resolved)) throw error;
    }
    if (current === path.dirname(current)) break;
  }
  return resolved;
}
async function checkLibraryPath(raw, options) {
  if (typeof raw === 'string' && isMoveStage(path.normalize(raw))) throw new Error(INCOMPLETE_MOVE);
  const root = await safePath(raw, options);
  if (await exists(path.join(root, INCOMPLETE_MARKER))) throw new Error(INCOMPLETE_MOVE);
  return root;
}
async function writable(folder) {
  const probe = path.join(folder, `.nucleus-write-check-${crypto.randomUUID()}`);
  const handle = await fs.open(probe, 'wx', 0o600);
  try { await handle.writeFile('storage check'); await handle.sync(); }
  finally { await handle.close(); await fs.unlink(probe); }
}
async function atomicJson(file, value, canPublish) {
  const temp = `${file}.${crypto.randomUUID()}.tmp`;
  try {
    await fs.writeFile(temp, JSON.stringify(value, null, 2), { flag: 'wx', mode: 0o600, flush: true });
    if (canPublish && !(await canPublish())) return false;
    await fs.rename(temp, file);
    return true;
  } finally { await fs.unlink(temp).catch(() => {}); }
}

async function readIdentity(file) {
  if (!(await fs.lstat(file)).isFile()) throw new Error('The data folder marker is not an ordinary file.');
  const marker = JSON.parse(await fs.readFile(file, 'utf8'));
  if (typeof marker?.identity !== 'string' || !marker.identity.trim()) throw new Error('The data folder marker has no valid identity.');
  return marker.identity;
}

// The exclusive root lease serializes first use across profiles. Rename works
// on exFAT as well, and the canonical marker never contains partially written JSON.
async function initializeIdentity(root, assertLease) {
  const marker = path.join(root, MARKER);
  try { return await readIdentity(marker); }
  catch (error) { if (error.code !== 'ENOENT') throw error; }
  const identity = crypto.randomUUID();
  const created = await atomicJson(marker, { identity }, async () => {
    if (await exists(marker)) return false;
    assertLease();
    return true;
  });
  return created ? identity : readIdentity(marker);
}

async function checkWritableWithoutProbe(root) {
  if (process.platform === 'win32') {
    // An existing directory can be opened with write access without creating
    // anything. Unlike fs.access on Windows, the open checks its ACL.
    const handle = await fs.open(root, 'r+');
    await handle.close();
  } else {
    await fs.access(root, constants.R_OK | constants.W_OK | constants.X_OK);
  }
}

async function librarySummary(root) {
  const vault = path.join(root, 'storage');
  const projects = path.join(root, 'projects');
  const metadata = path.join(vault, 'metadata.json');
  const fileInfo = async file => {
    const stat = await fs.lstat(file).catch(() => null);
    return stat?.isFile() ? stat : null;
  };
  const logs = path.join(root, 'logs');
  let logNames = [];
  try {
    if ((await fs.lstat(logs)).isDirectory()) {
      logNames = (await fs.readdir(logs)).filter(name => /^mex_api_\d{8}\.log$/.test(name)).sort().slice(-3);
    }
  } catch { /* Activity can still be estimated from the Vault and projects. */ }
  const activity = await Promise.all([
    metadata, path.join(vault, 'vault.db'), path.join(vault, 'vault.db-wal'),
    path.join(vault, 'nucleome.db'), path.join(vault, 'nucleome.db-wal'),
    ...logNames.map(name => path.join(logs, name)),
  ].map(fileInfo));
  let lastUsed = Math.max(0, ...activity.map(stat => stat?.mtimeMs ?? 0));
  let skinCount = null;
  try {
    if (activity[0]) {
      const data = JSON.parse(await fs.readFile(metadata, 'utf8'));
      const countSkins = skins => Array.isArray(skins)
        ? skins.filter(skin => skin && typeof skin === 'object' && skin.type !== 'folder').length : 0;
      skinCount = Object.values(data.characters ?? {}).reduce((total, fighter) => total + countSkins(fighter?.skins), 0);
      for (const fighter of data.custom_characters ?? []) {
        skinCount += countSkins(fighter?.added_skins) + countSkins(fighter?.costume_meta);
      }
    } else if (!(await exists(metadata)) && !activity[1] && !activity[2]) {
      skinCount = 0;
    }
  } catch { skinCount = null; }

  let projectCount = null;
  try {
    let count = 0;
    for (const entry of await fs.readdir(projects, { withFileTypes: true })) {
      if (!entry.isDirectory()) continue;
      const folder = path.join(projects, entry.name);
      const files = await fs.readdir(folder, { withFileTypes: true });
      const project = files.find(file => file.isFile() && file.name === 'project.mexproj')
        ?? files.find(file => file.isFile() && file.name.endsWith('.mexproj'));
      if (!project) continue;
      count++;
      const stat = await fileInfo(path.join(folder, project.name));
      lastUsed = Math.max(lastUsed, stat?.mtimeMs ?? 0);
    }
    projectCount = count;
  } catch { /* An unreadable directory leaves the project count unknown. */ }
  return { lastUsed, skinCount, projectCount };
}

class StorageLocationManager {
  constructor({ bootstrapDir, defaultRoot = defaultDataRoot(), migrate, acquireLease, onProgress = () => {}, disabledReason = null }) {
    this.file = path.join(bootstrapDir, 'storage-location.json');
    this.defaultRoot = path.resolve(defaultRoot);
    this.migrate = migrate;
    this.acquireLease = acquireLease;
    this.onProgress = onProgress;
    this.disabledReason = disabledReason;
    this.busy = false;
    this.state = null;
    this.progress = null;
  }
  async readBootstrap() {
    const state = JSON.parse(await fs.readFile(this.file, 'utf8'));
    if (state.version !== 1 || !state.active || typeof state.active.root !== 'string' || !path.isAbsolute(state.active.root)) throw new Error('Invalid storage bootstrap setting.');
    if (state.previous && (typeof state.previous.root !== 'string' || !path.isAbsolute(state.previous.root))) throw new Error('Invalid previous storage location.');
    if (state.pending && (!/^[0-9a-f-]{36}$/.test(state.pending.id)
        || !['scheduled', 'copying', 'verified', 'failed'].includes(state.pending.phase)
        || !['source', 'stage', 'target'].every(key => typeof state.pending[key] === 'string' && path.isAbsolute(state.pending[key])))) throw new Error('Invalid pending storage move.');
    return state;
  }
  async load() {
    if (this.state) return this.state;
    try {
      this.state = await this.readBootstrap();
    } catch (error) {
      if (error.code !== 'ENOENT') throw error;
      this.state = { version: 1, active: { root: this.defaultRoot }, pending: null, previous: null };
      this.firstUse = true;
    }
    return this.state;
  }
  async save(next, canPublish) {
    await fs.mkdir(path.dirname(this.file), { recursive: true });
    if (!(await atomicJson(this.file, next, canPublish))) return false;
    this.state = next;
    this.firstUse = false;
    return true;
  }
  async status() {
    const state = await this.load();
    return { currentRoot: state.active.root, scratchRoot: path.join(state.active.root, 'scratch'),
      pending: state.pending, previousRoot: state.previous?.root || null,
      progress: this.progress, busy: this.busy, disabledReason: this.disabledReason };
  }
  async exclusive(fn) {
    if (this.busy) throw new Error('A storage operation is already running.');
    this.busy = true;
    try { return await fn(); } finally { this.busy = false; }
  }
  async withRootLease(root, fn) {
    const lease = await this.acquireLease(root);
    try { return await fn(lease.assertAlive); }
    finally { await lease.release(false).catch(() => {}); }
  }
  async validateDestination(source, raw) {
    const target = await safePath(raw, { missingLeaf: true });
    if (isMoveStage(target)) throw new Error(INCOMPLETE_MOVE);
    if (contains(source, target) || contains(target, source)) throw new Error('The new folder must be separate from the current data folder.');
    const profile = path.resolve(path.dirname(this.file));
    if (contains(target, profile) || contains(profile, target)) throw new Error('The data folder must be separate from the application profile.');
    if (await exists(target) && (await fs.readdir(target)).length) throw new Error('The destination must be a new or completely empty folder.');
    await writable(await exists(target) ? target : path.dirname(target));
    return target;
  }
  async schedule(raw) {
    return this.exclusive(async () => {
      if (this.disabledReason) throw new Error(this.disabledReason);
      const state = await this.load();
      if (state.pending) throw new Error('Cancel the scheduled move before choosing another folder.');
      const source = await safePath(state.active.root);
      const target = await this.validateDestination(source, raw);
      const id = crypto.randomUUID();
      const pending = { id, source, target, stage: path.join(path.dirname(target), `.nucleus-move-${id}`), phase: 'scheduled' };
      await this.save({ ...state, pending });
      return this.status();
    });
  }
  async cancel() {
    return this.exclusive(async () => {
      const state = await this.load();
      // Partial/verified copies remain untouched, available for manual recovery.
      await this.save({ ...state, pending: null });
      return this.status();
    });
  }
  async checkActive(active) {
    const root = await checkLibraryPath(active.root);
    if (active.identity) {
      const identity = await readIdentity(path.join(root, MARKER));
      if (identity !== active.identity) throw new Error('The selected data folder is missing or belongs to another library. Reconnect the original drive.');
      await writable(root);
    }
    return root;
  }
  async activeRecovery(state) {
    if (this.disabledReason) return null;
    const { active } = state ?? await this.load();
    if (!active.identity) return null;
    const root = await fs.realpath(await checkLibraryPath(active.root));
    const profile = await fs.realpath(path.dirname(this.file));
    if (contains(root, profile) || contains(profile, root)) return null;
    const identity = await readIdentity(path.join(root, MARKER));
    if (identity === active.identity) return null;
    for (const folder of ['storage', 'projects']) await safePath(path.join(root, folder));
    await checkWritableWithoutProbe(root);
    return { root, identity, savedIdentity: active.identity, savedRoot: active.root };
  }
  async useActiveFolder(candidate) {
    return this.exclusive(async () => {
      // Re-read the profile and library after the user confirms the displayed folder.
      const root = await checkLibraryPath(candidate.root);
      await this.withRootLease(root, async assertLease => {
        const current = await this.activeRecovery(await this.readBootstrap());
        if (!isDeepStrictEqual(current, candidate)) throw new Error(SELECTION_CHANGED);

        // Electron's single-instance lock serializes app writers for this profile.
        // Also pick up external profile edits that land while preparing the save.
        for (;;) {
          const state = await this.readBootstrap();
          if (state.active.root !== candidate.savedRoot || state.active.identity !== candidate.savedIdentity) {
            throw new Error(SELECTION_CHANGED);
          }
          const next = { ...state, active: { ...state.active, identity: current.identity } };
          if (await this.save(next, async () => {
            if (!isDeepStrictEqual(await this.readBootstrap(), state)) return false;
            assertLease();
            return true;
          })) return;
        }
      });
    });
  }
  async rollback() {
    return this.exclusive(async () => {
      const state = await this.load();
      if (!state.previous) throw new Error('There is no previous data location.');
      const root = await checkLibraryPath(state.previous.root);
      await this.withRootLease(root, async assertLease => {
        await this.checkActive(state.previous);
        await this.save({ ...state, active: state.previous, previous: state.active, pending: null }, () => {
          assertLease();
          return true;
        });
      });
      return this.status();
    });
  }
  async prepareLaunch() {
    return this.exclusive(async () => {
      let state = await this.load();
      if (this.disabledReason) return {};
      // Only a never-selected default root may be created. A selected missing
      // drive/library is always an error, never a fresh C: library.
      if (this.firstUse && state.active.root === this.defaultRoot && !(await exists(state.active.root))) {
        await checkLibraryPath(state.active.root, { missingLeaf: true });
        try { await fs.mkdir(state.active.root); }
        catch (error) { if (error.code !== 'EEXIST') throw error; }
      }
      // A stale source marker is recoverable. Leave the scheduled move in
      // place and recheck the source next time, after the user confirms it.
      let root = await this.checkActive(state.active);
      if (!state.active.identity) {
        await this.withRootLease(root, async assertLease => {
          await checkLibraryPath(root);
          const latest = await this.readBootstrap().catch(error => {
            if (error.code !== 'ENOENT') throw error;
            return null;
          });
          if (latest) {
            this.state = latest;
            this.firstUse = false;
            if (latest.active.root !== state.active.root) throw new Error(SELECTION_CHANGED);
            await this.checkActive(latest.active);
            if (latest.active.identity) return;
          }
          await writable(root);
          const identity = await initializeIdentity(root, assertLease);
          await this.save({ ...(latest ?? state), active: { root, identity } }, () => {
            assertLease();
            return true;
          });
        });
        state = this.state;
      }
      if (state.pending) {
        const pending = state.pending;
        if (pending.phase !== 'scheduled') throw new Error(`Storage move was interrupted or failed. Original data is retained at ${pending.source}. Cancel the pending move to use it, or choose a new empty folder. Partial copy: ${pending.stage}. ${pending.error || ''}`);
        let migration = null;
        let activated = false;
        try {
          const target = await this.validateDestination(state.active.root, pending.target);
          if (pending.source !== state.active.root || pending.stage !== path.join(path.dirname(target), `.nucleus-move-${pending.id}`)) throw new Error('Invalid pending storage move.');
          if (await exists(pending.stage)) throw new Error('An interrupted copy already exists. Cancel and choose a fresh destination.');
          await this.save({ ...state, pending: { ...pending, phase: 'copying' } });
          migration = await this.migrate({ source: pending.source, stage: pending.stage, target,
            onProgress: (progress) => { this.progress = progress; this.onProgress(progress); } });
          if (migration?.phase !== 'verified') throw new Error('Storage worker did not verify the copied data.');
          await safePath(pending.stage);
          await atomicJson(path.join(pending.stage, MARKER), { identity: pending.id, source: pending.source });
          await fs.rm(path.join(pending.stage, INCOMPLETE_MARKER), { force: true });
          await this.save({ ...this.state, pending: { ...pending, phase: 'verified' } });
          // Revalidate immediately before publication; rmdir can only remove an empty directory.
          await this.validateDestination(pending.source, target);
          if (await exists(target)) await fs.rmdir(target);
          await fs.rename(pending.stage, target);
          const active = { root: target, identity: pending.id };
          root = await this.checkActive(active);
          migration.assertAlive?.();
          await this.save({ version: 1, active, previous: state.active, pending: null });
          activated = true;
          await migration.release?.(true);
        } catch (error) {
          if (!activated) {
            await migration?.release?.(false).catch(() => {});
            await this.save({ ...this.state, pending: { ...this.state.pending, phase: 'failed', error: error.message } }).catch(() => {});
          }
          throw error;
        }
      }
      const scratch = path.join(root, 'scratch');
      await safePath(scratch, { missingLeaf: true });
      await fs.mkdir(scratch, { recursive: true });
      await writable(scratch);
      return { NUCLEUS_DATA_ROOT: root, NUCLEUS_SCRATCH_DIR: scratch,
        NUCLEUS_MANAGED_DATA_ROOT: '1', TMP: scratch, TEMP: scratch, TMPDIR: scratch };
    });
  }
}

// Host supplies its known backend executable and argument prefix. Never shell
// interpolate user paths; no server is started by this maintenance invocation.
function runStorageWorker({ command, args = [], cwd, env = process.env }, workerArgs, readyPhase, onProgress = () => {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, [...args, '--storage-maintenance', ...workerArgs],
      { cwd, env, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] });
    let buffer = '', stderr = '', ready = false, workerError = '', exited = false, releasePromise = null;
    let finish;
    // This completion promise never rejects until a caller explicitly releases
    // the worker, avoiding an unhandled rejection during publication awaits.
    const completion = new Promise(resolveCompletion => { finish = resolveCompletion; });
    child.on('error', (error) => { exited = true; finish({ error }); reject(error); });
    child.stdin.on('error', (error) => { workerError = error.message; });
    const assertAlive = () => {
      if (exited || child.exitCode !== null) throw new Error('The storage worker exited before location activation.');
    };
    const release = (activate) => {
      if (releasePromise) return releasePromise;
      releasePromise = (async () => {
        assertAlive();
        child.stdin.end(activate ? 'activate\n' : 'abort\n');
        const result = await completion;
        if (activate && (result.error || result.code !== 0)) throw result.error || new Error(workerError || stderr || 'Storage worker could not finish activation.');
      })();
      return releasePromise;
    };
    const consume = (line) => {
      try {
        const progress = JSON.parse(line);
        if (progress.phase === readyPhase && !ready) {
          ready = true;
          resolve({ ...progress, release, assertAlive });
        }
        if (progress.phase === 'error') workerError = progress.error || 'Storage worker failed.';
        onProgress(progress);
      } catch { /* non-protocol diagnostics are not success */ }
    };
    child.stdout.on('data', (chunk) => {
      buffer += chunk.toString();
      let end;
      while ((end = buffer.indexOf('\n')) !== -1) { consume(buffer.slice(0, end)); buffer = buffer.slice(end + 1); }
      if (buffer.length > 65536) buffer = buffer.slice(-65536);
    });
    child.stderr.on('data', (chunk) => { stderr = (stderr + chunk.toString()).slice(-4000); });
    child.on('close', (code) => {
      exited = true;
      finish({ code });
      if (buffer.trim()) consume(buffer);
      if (!ready) reject(new Error(workerError || stderr.trim() || `Storage worker exited before it was ready (exit ${code}).`));
    });
  });
}

function createMigrationRunner(launch) {
  return ({ source, stage, target, onProgress }) => runStorageWorker(launch,
    ['--await-activation', '--source', source, '--stage', stage, '--target', target], 'verified', onProgress);
}

function createLeaseRunner(launch) {
  return root => runStorageWorker(launch, ['--lease-root', root], 'leased');
}

module.exports = { StorageLocationManager, createMigrationRunner, createLeaseRunner, defaultDataRoot, librarySummary,
  safePath, MARKER, INCOMPLETE_MARKER };
