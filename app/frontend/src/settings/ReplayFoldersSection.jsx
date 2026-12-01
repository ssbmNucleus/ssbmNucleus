import { useEffect, useState } from 'react'
import { refreshJob, useLatestJob } from '../shared/jobs/useJobs'
import { passView } from '../shared/jobs/passView'
import { api } from '../shared/transport/api'
import { appChoice, appPrompt } from '../shared/ui/appDialogs'

const API = '/api/nucleome/replays'

export default function ReplayFoldersSection({ active }) {
  const [folders, setFolders] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const scan = passView(useLatestJob('replay_scan'))

  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    api.get(`${API}/folders`, { signal: controller.signal })
      .then(data => { setFolders(data.folders); setError(null) })
      .catch(err => { if (!controller.signal.aborted) setError(err.message) })
    return () => controller.abort()
  }, [active, scan.endedAt])

  async function edit(action, path, keepGames) {
    const data = await api.post(`${API}/folders`, { action, path, keep_games: keepGames })
    setFolders(data.folders)
    if (data.job_id) refreshJob(data.job_id).catch(() => {})
  }

  async function perform(operation) {
    setBusy(true)
    setError(null)
    try {
      await operation()
    } catch (err) {
      setError(err.message)
      if (err.data?.job_id) refreshJob(err.data.job_id).catch(() => {})
    } finally {
      setBusy(false)
    }
  }

  const add = () => perform(async () => {
    const path = window.electron?.selectDirectory
      ? await window.electron.selectDirectory()
      : await appPrompt('Enter the full path to the folder containing your replays.', {
        title: 'Add replay folder', confirmText: 'Add folder',
      })
    if (path) await edit('add', path)
  })
  const remove = folder => perform(async () => {
    const forget = await appChoice(
      'Forget games removes this folder’s games, combos, and related history from Tracker. '
      + 'Your replay files stay on disk. If another listed folder also includes these files, '
      + 'Tracker can add them again on a future scan.',
      { title: 'Remove replay folder?', alternateText: 'Keep games', confirmText: 'Forget games' },
    )
    if (forget !== undefined) await edit('remove', folder.path, !forget)
  })
  const rescan = () => perform(async () => {
    const data = await api.post(`${API}/scan`, {})
    refreshJob(data.job_id).catch(() => {})
  })

  const disabled = busy || scan.running || (folders === null && !error)
  return (
    <section className="settings-section">
      <h3>Replay folders</h3>
      <p className="section-description">
        Tracker scans these folders and their subfolders. Separate copies of a replay count as separate games.
      </p>
      {folders === null && !error && <p role="status">Loading replay folders…</p>}
      {folders && <ul className="replay-folder-list">
        {folders.map(folder => (
          <li className="replay-folder-row" key={folder.path}>
            <div className="replay-folder-details">
              <span className="replay-folder-name">{folder.name}
                {folder.source !== 'added' && <span className="replay-folder-automatic">Automatic</span>}
              </span>
              <span className="replay-folder-path">{folder.path}</span>
            </div>
            {!folder.available && <span className="replay-folder-missing">Missing</span>}
            {folder.source === 'added' && (
              <button type="button" className="btn-secondary" disabled={disabled}
                aria-label={`Remove ${folder.path}`} onClick={() => remove(folder)}>Remove</button>
            )}
          </li>
        ))}
      </ul>}
      <div className="replay-folder-actions">
        <button type="button" className="btn-primary" disabled={disabled} onClick={add}>Add folder…</button>
        <button type="button" className="btn-secondary" disabled={disabled || !folders?.length}
          onClick={rescan}>Scan replays</button>
      </div>
      {scan.running && <p role="status" className="replay-folder-status">
        Scanning replays…
        {scan.total > 0 && ` ${scan.done.toLocaleString()} / ${scan.total.toLocaleString()}`}
      </p>}
      {(error || scan.error) && <p role="alert" className="message error">{error || scan.error}</p>}
      {!scan.running && scan.warning && <p role="status" className="replay-folder-warning">{scan.warning}</p>}
    </section>
  )
}
