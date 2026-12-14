const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const crypto = require('node:crypto');
const { createStorageHost } = require('../../app/electron/storage/storage-host');
const { MARKER, INCOMPLETE_MARKER } = require('../../app/electron/storage/storage-location');

async function fixture(t, options = {}) {
  const parent = path.resolve(os.tmpdir());
  const root = path.join(parent, `nucleus-storage-host-${crypto.randomUUID()}`);
  await fs.mkdir(root);
  t.after(async () => {
    assert.equal(path.dirname(root), parent);
    assert.ok(path.basename(root).startsWith('nucleus-storage-host-'));
    await fs.rm(root, { recursive: true, force: true });
  });
  const original = path.join(root, 'original');
  await fs.mkdir(original);
  await fs.writeFile(path.join(original, 'fixture.txt'), 'library bytes');
  const events = [];
  const dialogs = [];
  class Window {
    constructor() { events.push('window'); this.dead = false; this.webContents = { send: () => events.push('progress') }; }
    async loadFile() { events.push('loaded'); }
    show() { events.push('shown'); }
    setProgressBar() {}
    isDestroyed() { return this.dead; }
    destroy() { this.dead = true; events.push('destroyed'); }
  }
  const target = path.join(root, 'new data');
  const leased = new Set();
  const config = {
    app: { getPath: () => path.join(root, 'profile') },
    dialog: { showMessageBox: async prompt => { dialogs.push(prompt); return { response: prompt.buttons.length - 1 }; },
      showErrorBox: () => {}, showOpenDialog: async () => ({ canceled: false, filePaths: [root] }) },
    BrowserWindow: Window, isDev: false, appRoot: root, resourcesPath: root, env: {}, defaultRoot: original,
    acquireLease: async root => {
      if (leased.has(root)) throw new Error('Close other Nucleus windows and tools, then try again.');
      leased.add(root);
      return { assertAlive: () => assert.ok(leased.has(root)), release: async () => leased.delete(root) };
    },
    migrate: async ({ source, stage, onProgress }) => {
      events.push('copy');
      onProgress({ phase: 'copying' });
      await fs.cp(source, stage, { recursive: true });
      return { phase: 'verified' };
    }, ...options,
  };
  return { root, original, target, config, host: createStorageHost(config), events, dialogs, leased };
}

async function movedLibraryWithStaleProfile(t) {
  const f = await fixture(t);
  await f.host.prepareLaunch();
  await fs.mkdir(path.join(f.original, 'storage'));
  await fs.mkdir(path.join(f.original, 'projects'));
  await f.host.invoke('schedule', f.target);
  await f.host.prepareLaunch();
  f.host.closeProgress();

  const file = path.join(f.config.app.getPath('userData'), 'storage-location.json');
  const state = JSON.parse(await fs.readFile(file, 'utf8'));
  const marker = path.join(f.target, MARKER);
  const markerBytes = await fs.readFile(marker, 'utf8');
  state.active.identity = state.previous.identity;
  await fs.writeFile(file, JSON.stringify(state));
  return { ...f, file, state, marker, markerBytes };
}

test('UI schedules only; a subsequent launch shows progress before copying and returns selected env', async t => {
  const f = await fixture(t);
  await f.host.prepareLaunch();
  const scheduled = await f.host.invoke('schedule', f.target);
  assert.equal(scheduled.success, true);
  assert.equal(scheduled.currentRoot, f.original);
  assert.equal(f.events.includes('copy'), false);
  const cold = createStorageHost(f.config);
  const env = await cold.prepareLaunch();
  assert.equal(env.NUCLEUS_DATA_ROOT, f.target);
  assert.ok(f.events.indexOf('shown') < f.events.indexOf('copy'));
  assert.equal(await fs.readFile(path.join(f.original, 'fixture.txt'), 'utf8'), 'library bytes');
  cold.closeProgress();
  assert.ok(f.events.includes('destroyed'));
});

test('failed move returns no launch environment when user quits, retaining original and pending error', async t => {
  const f = await fixture(t, { migrate: async () => { throw new Error('disk full'); } });
  await f.host.prepareLaunch();
  await f.host.invoke('schedule', f.target);
  assert.equal(await f.host.prepareLaunch(), null);
  const status = await f.host.invoke('status');
  assert.equal(status.currentRoot, f.original);
  assert.equal(status.pending.phase, 'failed');
  assert.ok(f.dialogs[0].buttons.includes('Cancel move and open original'));
  assert.equal(f.dialogs[0].buttons.includes('Retry'), false, 'a retained failed stage cannot be retried in place');
  assert.equal(f.host.preparing, false);
  f.host.closeProgress();
});

test('explicit cancel recovery opens original; cancel alone never launches migration', async t => {
  const f = await fixture(t, { migrate: async () => { throw new Error('disk unavailable'); } });
  f.config.dialog.showMessageBox = async prompt => ({ response: prompt.buttons.indexOf('Cancel move and open original') });
  await f.host.prepareLaunch();
  await f.host.invoke('schedule', f.target);
  assert.equal((await f.host.prepareLaunch()).NUCLEUS_DATA_ROOT, f.original);
  assert.equal((await f.host.invoke('status')).pending, null);
  f.host.closeProgress();
});

test('confirming Use this folder changes only the active identity and opens the same library', async t => {
  const f = await movedLibraryWithStaleProfile(t);
  const metadata = path.join(f.target, 'storage', 'metadata.json');
  await fs.writeFile(metadata, JSON.stringify({ characters: { Fox: { skins: [{ id: 'blue' }, { type: 'folder' }] } },
    custom_characters: [{ added_skins: [{ id: 'green' }] }] }));
  const project = path.join(f.target, 'projects', 'my-game');
  await fs.mkdir(project);
  await fs.mkdir(path.join(f.target, 'projects', 'not-a-project'));
  const projectFile = path.join(project, 'project.mexproj');
  await fs.writeFile(projectFile, '{}');
  const lastUsed = new Date('2025-11-20T18:00:00Z');
  await fs.utimes(metadata, new Date('2025-11-19T18:00:00Z'), new Date('2025-11-19T18:00:00Z'));
  await fs.utimes(projectFile, lastUsed, lastUsed);
  const open = fs.open;
  t.mock.method(fs, 'open', async (file, flags, ...rest) => {
    if (flags === 'wx' && file.startsWith(f.target + path.sep)) {
      const saved = JSON.parse(await fs.readFile(f.file, 'utf8'));
      assert.equal(saved.active.identity, JSON.parse(f.markerBytes).identity, 'no write probes before recovery');
    }
    return open(file, flags, ...rest);
  });
  f.config.dialog.showMessageBox = async prompt => {
    f.dialogs.push(prompt);
    assert.deepEqual(JSON.parse(await fs.readFile(f.file, 'utf8')), f.state);
    assert.equal(f.leased.size, 0, 'the confirmation does not hold the lease');
    return { response: prompt.buttons.indexOf('Use this folder') };
  };
  const rename = fs.rename;
  t.mock.method(fs, 'rename', async (source, destination) => {
    if (destination === f.file) assert.ok(f.leased.has(f.target), 'lease held at profile publication');
    return rename(source, destination);
  });
  const env = await createStorageHost(f.config).prepareLaunch();
  assert.equal(env.NUCLEUS_DATA_ROOT, f.target);
  assert.deepEqual(f.dialogs[0].buttons, ['Retry', 'Use this folder', 'Use previous data folder', 'Quit']);
  assert.match(f.dialogs[0].detail, /remember this folder/);
  const [shownPath] = f.dialogs[1].detail.split('\n\n');
  assert.equal(shownPath.replaceAll('\n', ''), f.target);
  const expectedDate = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(lastUsed);
  assert.ok(f.dialogs[1].detail.includes(`Last used ${expectedDate}\n2 skins in the Vault\n1 project`));
  assert.deepEqual(f.dialogs[1].buttons, ['Cancel', 'Use this folder']);
  assert.equal(f.dialogs[1].defaultId, 0);
  assert.deepEqual(JSON.parse(await fs.readFile(f.file, 'utf8')), {
    ...f.state, active: { ...f.state.active, identity: JSON.parse(f.markerBytes).identity },
  });
  assert.equal(await fs.readFile(f.marker, 'utf8'), f.markerBytes);
  assert.equal(await fs.readFile(path.join(f.target, 'fixture.txt'), 'utf8'), 'library bytes');
});

test('confirming a busy library gives the close-windows message and leaves the profile untouched', async t => {
  const f = await movedLibraryWithStaleProfile(t);
  const inUse = await f.config.acquireLease(f.target);
  const errors = [];
  f.config.dialog.showErrorBox = (_title, detail) => errors.push(detail);
  const responses = ['Use this folder', 'Use this folder', 'Quit'];
  f.config.dialog.showMessageBox = async prompt => ({ response: prompt.buttons.indexOf(responses.shift()) });
  try { assert.equal(await createStorageHost(f.config).prepareLaunch(), null); }
  finally { await inUse.release(); }
  assert.deepEqual(errors, ['Close other Nucleus windows and tools, then try again.']);
  assert.deepEqual(JSON.parse(await fs.readFile(f.file, 'utf8')), f.state);
  assert.equal(await fs.readFile(f.marker, 'utf8'), f.markerBytes);
});

test('canceling confirmation leaves the stale profile and library untouched', async t => {
  const f = await movedLibraryWithStaleProfile(t);
  const responses = ['Use this folder', 'Cancel', 'Quit'];
  f.config.dialog.showMessageBox = async prompt => ({ response: prompt.buttons.indexOf(responses.shift()) });
  assert.equal(await createStorageHost(f.config).prepareLaunch(), null);
  assert.equal(responses.length, 0);
  assert.deepEqual(JSON.parse(await fs.readFile(f.file, 'utf8')), f.state);
  assert.equal(await fs.readFile(f.marker, 'utf8'), f.markerBytes);
});

test('a changed marker or missing bootstrap during confirmation requires a new decision', async t => {
  for (const change of ['library', 'profile']) {
    await t.test(change, async t => {
      const f = await movedLibraryWithStaleProfile(t);
      const errors = [];
      f.config.dialog.showErrorBox = (...args) => errors.push(args);
      const responses = ['Use this folder', 'Use this folder', 'Quit'];
      f.config.dialog.showMessageBox = async prompt => {
        if (prompt.title === 'Confirm Nucleus data folder') {
          if (change === 'library') await fs.writeFile(f.marker, JSON.stringify({ identity: crypto.randomUUID() }));
          else await fs.unlink(f.file);
        }
        return { response: prompt.buttons.indexOf(responses.shift()) };
      };
      assert.equal(await createStorageHost(f.config).prepareLaunch(), null);
      assert.deepEqual(errors.map(([title]) => title), ['Data recovery failed']);
      if (change === 'library') assert.deepEqual(JSON.parse(await fs.readFile(f.file, 'utf8')), f.state);
      else await assert.rejects(fs.stat(f.file), { code: 'ENOENT' });
    });
  }
});

test('a missing active folder keeps Retry and Quit and offers no adoption', async t => {
  const f = await movedLibraryWithStaleProfile(t);
  f.state.previous = null;
  await fs.writeFile(f.file, JSON.stringify(f.state));
  await fs.rename(f.target, path.join(f.root, 'disconnected'));
  assert.equal(await createStorageHost(f.config).prepareLaunch(), null);
  assert.deepEqual(f.dialogs[0].buttons, ['Retry', 'Quit']);
  assert.match(f.dialogs[0].detail, /Reconnect the drive/);
  await assert.rejects(fs.stat(f.target), { code: 'ENOENT' });
  assert.deepEqual(JSON.parse(await fs.readFile(f.file, 'utf8')), f.state);
});

test('adoption requires a valid marker, real library directories and write access', async t => {
  for (const problem of ['malformed marker', 'wrong layout', 'linked project folder', 'not writable']) {
    await t.test(problem, async t => {
      const f = await movedLibraryWithStaleProfile(t);
      const projects = path.join(f.target, 'projects');
      if (problem === 'malformed marker') await fs.writeFile(f.marker, '{broken');
      if (problem === 'wrong layout') await fs.rmdir(projects);
      if (problem === 'linked project folder') {
        await fs.rmdir(projects);
        try { await fs.symlink(f.original, projects, process.platform === 'win32' ? 'junction' : 'dir'); }
        catch (error) { if (['EPERM', 'EACCES'].includes(error.code)) return t.skip('links unavailable'); throw error; }
      }
      if (problem === 'not writable') {
        const method = process.platform === 'win32' ? 'open' : 'access';
        const check = fs[method];
        t.mock.method(fs, method, async (file, ...args) => {
          if (file === f.target) throw Object.assign(new Error('access denied'), { code: 'EACCES' });
          return check(file, ...args);
        });
      }
      assert.equal(await createStorageHost(f.config).prepareLaunch(), null);
      assert.equal(f.dialogs[0].buttons.includes('Use this folder'), false);
      assert.deepEqual(JSON.parse(await fs.readFile(f.file, 'utf8')), f.state);
    });
  }
});

test('an unfinished or stage-named folder cannot start up or be adopted', async t => {
  for (const problem of ['unfinished marker', 'stage name']) {
    await t.test(problem, async t => {
      const f = await movedLibraryWithStaleProfile(t);
      if (problem === 'unfinished marker') await fs.writeFile(path.join(f.target, INCOMPLETE_MARKER), '');
      else {
        const stage = path.join(f.root, '.nucleus-move-example');
        await fs.rename(f.target, stage);
        f.state.active.root = stage;
      }
      for (const identity of [f.state.active.identity, JSON.parse(f.markerBytes).identity]) {
        f.state.active.identity = identity;
        await fs.writeFile(f.file, JSON.stringify(f.state));
        assert.equal(await createStorageHost(f.config).prepareLaunch(), null);
        assert.match(f.dialogs.at(-1).detail, /unfinished Nucleus data move/);
        assert.equal(f.dialogs.at(-1).buttons.includes('Use this folder'), false);
        assert.deepEqual(JSON.parse(await fs.readFile(f.file, 'utf8')), f.state);
      }
    });
  }
});

test('a scheduled move with a stale source stays scheduled and runs after adoption', async t => {
  const f = await movedLibraryWithStaleProfile(t);
  const target = path.join(f.root, 'another target');
  const scheduled = await createStorageHost(f.config).invoke('schedule', target);
  assert.equal(scheduled.success, true);
  f.events.length = 0;
  const responses = ['Use this folder', 'Use this folder'];
  f.config.dialog.showMessageBox = async prompt => {
    assert.deepEqual(JSON.parse(await fs.readFile(f.file, 'utf8')).pending, scheduled.pending);
    assert.deepEqual(f.events, []);
    return { response: prompt.buttons.indexOf(responses.shift()) };
  };
  const cold = createStorageHost(f.config);
  assert.equal((await cold.prepareLaunch()).NUCLEUS_DATA_ROOT, target);
  assert.equal((await cold.invoke('status')).pending, null);
  assert.ok(f.events.includes('copy'));
  cold.closeProgress();
});

test('a move written during confirmation or profile publication is kept and run', async t => {
  for (const timing of ['during confirmation', 'after preparing the profile update']) {
    await t.test(timing, async t => {
      const f = await movedLibraryWithStaleProfile(t);
      const target = path.join(f.root, 'another target');
      const schedule = () => createStorageHost(f.config).invoke('schedule', target);
      let started = false;
      f.config.dialog.showMessageBox = async prompt => {
        if (prompt.title === 'Confirm Nucleus data folder') {
          if (timing === 'during confirmation') assert.equal((await schedule()).success, true);
          started = true;
        }
        return { response: prompt.buttons.indexOf('Use this folder') };
      };
      const write = fs.writeFile;
      if (timing === 'after preparing the profile update') {
        t.mock.method(fs, 'writeFile', async (file, ...args) => {
          await write(file, ...args);
          if (started && file.startsWith(`${f.file}.`)) {
            started = false;
            assert.equal((await schedule()).success, true);
          }
        });
      }
      const cold = createStorageHost(f.config);
      assert.equal((await cold.prepareLaunch()).NUCLEUS_DATA_ROOT, target);
      const state = JSON.parse(await fs.readFile(f.file, 'utf8'));
      assert.equal(state.pending, null);
      assert.equal(state.previous.identity, JSON.parse(f.markerBytes).identity);
      cold.closeProgress();
    });
  }
});

test('development cannot schedule a checkout move or set a data override', async t => {
  const f = await fixture(t, { isDev: true });
  assert.deepEqual(await f.host.prepareLaunch(), {});
  const result = await f.host.invoke('schedule', f.target);
  assert.equal(result.success, false);
  assert.match(result.error, /installed app/);
  assert.equal(f.events.includes('copy'), false);
});

test('explicit profile and data overrides bypass marker initialization and recovery', async t => {
  for (const key of ['NUCLEUS_USERDATA_DIR', 'NUCLEUS_DATA_ROOT', 'NUCLEUS_STORAGE_DIR']) {
    const f = await fixture(t, { env: { [key]: 'isolated-override' } });
    assert.deepEqual(await f.host.prepareLaunch(), {});
    assert.equal((await f.host.invoke('schedule', f.target)).success, false);
    await assert.rejects(fs.stat(path.join(f.original, MARKER)), { code: 'ENOENT' });
    assert.equal(f.dialogs.length, 0);
  }
});
