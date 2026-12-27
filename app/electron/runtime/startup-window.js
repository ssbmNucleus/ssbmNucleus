'use strict';

// The small window behind backend-startup.js. It is the only window at this
// point, and it has no backend: everything it shows is sent to it.
const path = require('node:path');

function createStartupWindow({ BrowserWindow, ipcMain, dialog, iconPath, onAction }) {
  let window = null;
  let state = null;

  const send = () => { if (window && !window.isDestroyed()) window.webContents.send('startup:state', state); };
  ipcMain.on('startup:action', (event, action) => {
    if (window && !window.isDestroyed() && event.sender === window.webContents) onAction(action);
  });

  function open() {
    const opened = new BrowserWindow({
      width: 560, height: 340, title: 'SSBM Nucleus', icon: iconPath, show: false,
      resizable: false, maximizable: false, autoHideMenuBar: true, backgroundColor: '#0d1929',
      webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true,
        preload: path.join(__dirname, 'startup-preload.js') },
    });
    window = opened;
    opened.webContents.on('did-finish-load', () => { send(); if (window === opened) opened.show(); });
    opened.on('closed', () => {
      if (window !== opened) return;   // closed by close(), not by the player
      window = null;
      onAction('quit');
    });
    opened.loadFile(path.join(__dirname, 'startup.html')).catch((error) => {
      if (window !== opened) return;
      console.error('[Backend] Startup window failed:', error.message);
      close();
      if (state.view !== 'failed') return;   // still starting: carry on without the window
      dialog.showErrorBox(state.title, `${state.message}\n${state.line}\n\n${state.step}`);
      onAction('quit');
    });
  }

  function show(next) {
    const failed = next.view !== state?.view && next.view !== 'starting';
    state = next;
    if (!window) return open();
    send();
    if (failed) window.show();
  }

  function close() {
    const closing = window;
    window = null;
    if (closing && !closing.isDestroyed()) closing.destroy();
  }

  return { show, close };
}

module.exports = { createStartupWindow };
