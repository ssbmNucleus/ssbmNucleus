import { useEffect, useRef, useState } from 'react'
import { api } from '../../shared/transport/api'
import { backendMediaUrl } from '../../shared/config/config'
import { playSound } from '../../shared/audio/sounds'
import { cancelJob, useJob } from '../../shared/jobs/useJobs'
import { jobOutcome } from '../../shared/jobs/jobOutcome'
import VaultSkinChooser from './VaultSkinChooser'
import { skinKey, useSkinChooserSelection } from './skinChooserSelection'

const endpoint = '/storage/costumes/export-selection'

export default function SkinExportDialog({ onClose }) {
  const dialog = useRef(null)
  const [groups, setGroups] = useState(null)
  const selection = useSkinChooserSelection()
  const [exporting, setExporting] = useState(false)
  const [request, setRequest] = useState(null)
  const [stopping, setStopping] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const job = useJob(request?.id)

  useEffect(() => {
    dialog.current?.showModal()
    let active = true
    api.get(endpoint).then(data => {
      if (!active) return
      // The export catalog supplies eligible skins, including one entry per Ice Climbers pair.
      setGroups([...data.characters].sort((a, b) => a.name.localeCompare(b.name))
        .map(({ key, name, skins }) => [name, skins.map(skin => ({
          character: key, characterName: name, skinId: skin.id, name: skin.name,
          portraitUrl: skin.portrait ? backendMediaUrl(skin.portrait) : null,
        }))]))
    }).catch(err => {
      if (active) setError(`Could not load Vault skins. ${err.message}`)
    })
    return () => { active = false }
  }, [])

  useEffect(() => {
    const outcome = jobOutcome(job)
    if (!request || !outcome) return

    setRequest(null)
    setExporting(false)
    setStopping(false)
    if (!outcome.ok) {
      setError(job.status === 'cancelled' ? 'Skin export cancelled.' : `Skin export failed. ${outcome.error}`)
      return
    }

    const data = outcome.result
    if (data.filename && !request.destination) {
      const link = document.createElement('a')
      link.href = backendMediaUrl(api.url(`/storage/backup/download/${data.filename}`))
      link.download = data.filename
      document.body.appendChild(link)
      link.click()
      link.remove()
    }
    const skipped = data.skipped.map(item => {
      const key = skinKey({ character: item.character, skinId: item.id })
      const label = request.labels.get(key) || item
      return { key, label: `${label.characterName} · ${label.name}`, reason: item.reason }
    })
    setError('')
    setResult({ ...data, skipped })
    if (data.exported) playSound('start')
  }, [job, request])

  const close = () => {
    dialog.current?.close()
    onClose()
  }

  const exportSkins = async (choices) => {
    setExporting(true)
    setError('')
    try {
      const chooseDestination = window.electron?.saveVaultBackupDialog
      const destination = await chooseDestination?.('skins')
      if (chooseDestination && !destination) {
        setExporting(false)
        return
      }

      const skins = choices.map(({ character, skinId }) => ({ character, skinId }))
      const { job_id } = await api.post(endpoint, { skins, destination })
      const labels = new Map(choices.map(choice => [skinKey(choice), choice]))
      setRequest({ id: job_id, destination, labels })
    } catch (err) {
      setError(`Skin export failed. ${err.message}`)
      setExporting(false)
    }
  }

  const stopExport = async () => {
    setStopping(true)
    try {
      const { stopping: accepted } = await cancelJob(request.id)
      if (!accepted) setStopping(false)
    } catch (err) {
      setError(`Could not cancel the skin export. ${err.message}`)
      setStopping(false)
    }
  }

  const saving = job?.extra?.saving
  const status = exporting && (stopping && !saving ? 'Stopping…'
    : job?.detail || `Exporting skins… 0 of ${selection.selected.size}`)
  const emptyMessage = groups ? 'There are no skins in your Vault to export.'
    : error ? '' : 'Loading Vault skins…'

  return (
    <dialog ref={dialog} className="bulk-capture-overlay bulk-capture-dialog" aria-labelledby="skin-export-title"
      onCancel={event => { event.preventDefault(); if (!exporting) close() }}
      onClick={event => { if (!exporting && event.target === event.currentTarget) close() }}>
      <div className="bulk-capture-modal bulk-capture-modal--csp">
        <div className="bulk-capture-header">
          <h2 id="skin-export-title">Export skins</h2>
          <button className="bulk-capture-close" type="button" onClick={close} title="Close" disabled={exporting}>✕</button>
        </div>
        {error && <div className="bulk-capture-error" role="alert">{error}</div>}
        {result ? (
          <>
            <div className="bulk-capture-body bulk-capture-result" role="status">
              <p>{result.exported ? `${result.exported} ${result.exported === 1 ? 'skin' : 'skins'} exported.`
                : 'No skins could be exported.'}</p>
              {result.path && <p>{result.path}</p>}
              {result.skipped.length > 0 && (
                <div className="bulk-capture-diagnostics">
                  <strong>Skipped {result.skipped.length} {result.skipped.length === 1 ? 'skin' : 'skins'}</strong>
                  <ul>
                    {result.skipped.map(({ key, label, reason }) => (
                      <li key={key}><strong>{label}</strong><em>{reason}</em></li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
            <div className="bulk-capture-footer">
              <button type="button" className="mode-btn" onClick={close}>Close</button>
            </div>
          </>
        ) : (
          <VaultSkinChooser groups={groups || []} selection={selection} emptyMessage={emptyMessage}
            disabled={exporting || !groups} status={status}
            onCancel={request ? stopExport : close}
            cancelDisabled={stopping || saving || (exporting && !request)}
            actionLabel={() => 'Export'} onConfirm={exportSkins} />
        )}
      </div>
    </dialog>
  )
}
