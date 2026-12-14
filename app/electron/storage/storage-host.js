'use strict';

const path = require('node:path');
const { StorageLocationManager, createMigrationRunner, createLeaseRunner, defaultDataRoot,
  librarySummary } = require('./storage-location');
const { backendLaunch } = require('../runtime/backend-launch');

function wrapFolderPath(root) {
  // Native Windows dialogs shorten long path strings with an ellipsis.
  // Break the path at separators so the confirmation can show every part.
  const columns = 44;
  const lines = [];
  let remaining = [...root];
  while (remaining.length > columns) {
    const separator = remaining.lastIndexOf(path.sep, columns - 1);
    const split = separator > 1 ? separator + 1 : columns;
    lines.push(remaining.slice(0, split).join(''));
    remaining = remaining.slice(split);
  }
  lines.push(remaining.join(''));
  return lines.join('\n');
}

function createStorageHost({ app, dialog, BrowserWindow, isDev, appRoot, resourcesPath, env = process.env,
  defaultRoot, migrate, acquireLease }) {
  let progressWindow = null;
  let preparing = false;
  let lastProgress = null;
  const override = ['NUCLEUS_STORAGE_DIR', 'NUCLEUS_DATA_ROOT', 'NUCLEUS_USERDATA_DIR'].find(key => env[key]);
  const launchWorker = () => ({ ...backendLaunch({ isDev, appRoot, resourcesPath }), env });
  const manager = new StorageLocationManager({
    bootstrapDir: app.getPath('userData'),
    defaultRoot: defaultRoot || env.NUCLEUS_DATA_ROOT || (isDev ? appRoot : defaultDataRoot({ env })),
    disabledReason: isDev ? 'Data relocation is available in the installed app.'
      : override ? `Data relocation is unavailable while ${override} overrides the application profile.` : null,
    migrate: async options => {
      await openProgress();
      return (migrate || createMigrationRunner(launchWorker()))(options);
    },
    acquireLease: acquireLease || (root => createLeaseRunner(launchWorker())(root)),
    onProgress: progress => {
      lastProgress = progress;
      if (progressWindow && !progressWindow.isDestroyed()) progressWindow.webContents.send('storage:progress', progress);
    },
  });

  async function openProgress() {
    if (progressWindow && !progressWindow.isDestroyed()) return;
    progressWindow = new BrowserWindow({
      width: 540, height: 240, title: 'Moving Nucleus data', resizable: false,
      minimizable: true, maximizable: false, closable: false, show: false,
      autoHideMenuBar: true,
      webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true,
        preload: path.join(__dirname, 'storage-progress-preload.js') },
    });
    await progressWindow.loadFile(path.join(__dirname, 'storage-progress.html'));
    if (lastProgress) progressWindow.webContents.send('storage:progress', lastProgress);
    progressWindow.show();
    progressWindow.setProgressBar(2); // Indeterminate while scanning/verifying.
  }

  function closeProgress() {
    if (progressWindow && !progressWindow.isDestroyed()) progressWindow.destroy();
    progressWindow = null;
  }

  async function prepareLaunch() {
    preparing = true;
    try {
      for (;;) {
        try {
          return await manager.prepareLaunch();
        } catch (error) {
          const status = await manager.status().catch(() => null);
          const recovery = status?.pending ? 'Cancel move and open original'
            : status?.previousRoot ? 'Use previous data folder' : null;
          const interrupted = status?.pending && status.pending.phase !== 'scheduled';
          const candidate = interrupted ? null : await manager.activeRecovery().catch(() => null);
          const useFolder = 'Use this folder';
          const buttons = [...(interrupted ? [] : ['Retry']), ...(candidate ? [useFolder] : []),
            ...(recovery ? [recovery] : []), 'Quit'];
          const useFolderDetail = 'Nucleus will remember this folder and open the library here.';
          const recoveryDetail = interrupted
            ? 'Cancel this move to reopen the original library. You can then schedule a new move to an empty folder. The partial copy is retained.'
            : 'Reconnect the drive or fix the folder access, then retry. No new library will be created elsewhere.';
          const result = await dialog.showMessageBox({
            type: 'error', title: 'Nucleus data is unavailable',
            message: 'Nucleus could not open the selected data location.',
            detail: (candidate
              ? `The library at ${candidate.root} has a different identity than the saved location.\n\n${useFolderDetail}`
              : `${error.message}\n\n${recoveryDetail}`)
              + (status?.previousRoot && !status.pending
                ? '\nUsing the previous folder reopens the retained copy; changes made since the move are not merged back.' : ''),
            buttons, defaultId: 0, cancelId: buttons.length - 1, noLink: true,
          });
          if (result.response === buttons.length - 1) return null;
          if (candidate && result.response === buttons.indexOf(useFolder)) {
            const { lastUsed, skinCount, projectCount } = await librarySummary(candidate.root);
            const lastUsedText = lastUsed
              ? `Last used ${new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(lastUsed)}`
              : 'Last used date unavailable';
            const skins = skinCount === null ? 'Vault skin count unavailable'
              : `${skinCount} ${skinCount === 1 ? 'skin' : 'skins'} in the Vault`;
            const projects = projectCount === null ? 'Project count unavailable'
              : `${projectCount} ${projectCount === 1 ? 'project' : 'projects'}`;
            const confirm = await dialog.showMessageBox({
              type: 'warning', title: 'Confirm Nucleus data folder', message: 'Use this data folder?',
              detail: `${wrapFolderPath(candidate.root)}\n\n${lastUsedText}\n${skins}\n${projects}\n\n${useFolderDetail}`,
              buttons: ['Cancel', useFolder], defaultId: 0, cancelId: 0, noLink: true,
            });
            if (confirm.response === 1) {
              try { await manager.useActiveFolder(candidate); }
              catch (recoveryError) { dialog.showErrorBox('Data recovery failed', recoveryError.message); }
            }
          } else if (recovery && result.response === buttons.indexOf(recovery)) {
            try { if (status.pending) await manager.cancel(); else await manager.rollback(); }
            catch (recoveryError) { dialog.showErrorBox('Data recovery failed', recoveryError.message); }
          }
        }
      }
    } finally { preparing = false; }
  }

  // These endpoints schedule/cancel only. No active backend is copied or restarted.
  async function invoke(action, value, parent) {
    try {
      if (action === 'choose') {
        const result = await dialog.showOpenDialog(parent, { title: 'Choose the drive or parent folder for Nucleus data',
          properties: ['openDirectory', 'createDirectory'] });
        return { success: true, canceled: result.canceled, path: result.canceled ? null : result.filePaths[0] };
      }
      const result = action === 'schedule' ? await manager.schedule(value)
        : action === 'cancel' ? await manager.cancel() : await manager.status();
      return { success: true, ...result };
    } catch (error) { return { success: false, error: error.message }; }
  }

  return { prepareLaunch, closeProgress, invoke, get preparing() { return preparing; } };
}

module.exports = { createStorageHost };
