const { ipcRenderer } = require('electron');

let state = null;
const by = id => document.getElementById(id);

function render() {
  if (!state || !by('title')) return;
  const { view, stage, line, logPath, copied } = state;
  const failed = view === 'failed';
  const slow = view === 'slow';
  document.body.className = view;
  by('title').textContent = failed ? state.title : slow ? 'Nucleus is still starting' : 'Starting Nucleus';
  by('message').textContent = failed ? state.message
    : slow ? 'It is still running, but taking longer than usual. An antivirus scan can cause this, most often after an install or update.' : stage;
  by('line').textContent = failed ? line : '';
  by('step').textContent = failed ? state.step : slow ? 'You can keep waiting, or press Retry to start over.' : '';
  by('saved').textContent = failed && !logPath ? 'The log could not be saved. You can still copy it.' : '';
  by('copy').textContent = copied ? 'Log copied' : 'Copy log';
  by('wait').hidden = !slow;
  by('retry').hidden = view === 'starting';
  by('copy').hidden = view === 'starting';
  by('log').hidden = !failed || !logPath;
  by('retry').className = failed ? 'primary' : '';
  tick();
}

function tick() {
  if (!state || !by('time')) return;
  const seconds = Math.max(0, Math.round((Date.now() - state.since) / 1000));
  by('time').textContent = state.view === 'failed' ? ''
    : `${state.view === 'slow' ? `${state.stage} ` : ''}${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
}

ipcRenderer.on('startup:state', (_event, next) => { state = next; render(); });
window.addEventListener('DOMContentLoaded', () => {
  for (const id of ['wait', 'retry', 'copy', 'log', 'quit'])
    by(id).addEventListener('click', () => ipcRenderer.send('startup:action', id));
  render();
  setInterval(tick, 1000);
});
