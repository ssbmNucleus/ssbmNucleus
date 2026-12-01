import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useUpdateStatus } from '../settings/useUpdateStatus'
import { playHoverSound, playSound } from '../shared/audio/sounds'
import { api } from '../shared/transport/api'
import { excludedFilesLine, fileSize } from '../shared/ui/reportAttachments'
import { gameSessionNotice, needsGamePreview, PLAY_REPORT_TITLE, REPORT_TYPES } from './gameReportForm'
import './PlayReportDialog.css'

export default function PlayReportDialog({ entries, cardId, onClose, onShelfChanged }) {
  const dialogRef = useRef(null)
  const titleId = useId()
  const [type, setType] = useState('problem')
  const [description, setDescription] = useState('')
  const [contact, setContact] = useState('')
  const [includeGame, setIncludeGame] = useState(false)
  const [fixedCard, setFixedCard] = useState(cardId)
  const [picked, setPicked] = useState('')
  const [appVersion, setAppVersion] = useState(undefined)
  const [previewRequest, setPreviewRequest] = useState(null)
  const [refresh, setRefresh] = useState(0)
  const [error, setError] = useState(null)
  const [sending, setSending] = useState(false)
  const [result, setResult] = useState(null)
  const [gate, setGate] = useState(null)
  const [downloading, setDownloading] = useState(false)
  const [progress, setProgress] = useState(0)
  const updateCleanup = useRef(null)
  const { update } = useUpdateStatus()
  const pendingUpdate = update || gate

  const entryId = fixedCard || picked || null
  const requestedGame = needsGamePreview(type, includeGame)
  const body = useMemo(() => appVersion === undefined ? null : ({
    description,
    contact,
    app_version: appVersion,
    playReport: type,
    gameSession: requestedGame ? { entryId } : undefined,
  }), [appVersion, contact, description, entryId, requestedGame, type])
  const currentPreview = previewRequest?.body === body && previewRequest?.refresh === refresh
    ? previewRequest : null
  const preview = currentPreview?.data
  const previewError = currentPreview?.error

  const stopUpdateProgress = useCallback(() => {
    updateCleanup.current?.()
    updateCleanup.current = null
  }, [])

  useEffect(() => stopUpdateProgress, [stopUpdateProgress])

  useEffect(() => {
    const dialog = dialogRef.current
    dialog.showModal()
    return () => dialog.close()
  }, [])

  useEffect(() => {
    let open = true
    async function readVersion() {
      const version = await window.electron?.getAppVersion?.().catch(() => null)
      if (open) setAppVersion(version || null)
    }
    readVersion()
    return () => { open = false }
  }, [])

  useEffect(() => {
    if (!body || pendingUpdate || result) return undefined
    let closed = false
    let previewId
    const discard = () => {
      if (previewId) api.delete('/bugreport/preview', { previewId }).catch(() => {})
    }
    const timer = setTimeout(async () => {
      try {
        const data = await api.post('/bugreport/preview', body)
        previewId = data.previewId
        if (closed) discard()
        else setPreviewRequest({ body, refresh, data })
      } catch (err) {
        if (closed) return
        if (err.status === 404 && err.data?.code === 'game_card_missing' && body.gameSession?.entryId) {
          setError(err.message)
          setPicked('')
          setFixedCard(null)
          onShelfChanged?.()
        } else {
          setPreviewRequest({ body, refresh, error: err.message || 'The report preview could not load.' })
        }
      }
    }, 250)
    return () => {
      closed = true
      clearTimeout(timer)
      // If a request is already running, discard its ZIP when it answers.
      discard()
    }
  }, [body, onShelfChanged, pendingUpdate, refresh, result])

  const close = () => {
    if (sending) return
    dialogRef.current.close()
    playSound('back')
    onClose()
  }

  const handleSend = async (event) => {
    event.preventDefault()
    if (pendingUpdate || result || !description.trim() || sending || !preview) return
    setSending(true)
    setError(null)
    try {
      const data = await api.post('/bugreport', { previewId: preview.previewId })
      playSound('start')
      setResult(data.id)
    } catch (err) {
      if (err.status === 426) {
        setGate({ latest: err.data?.latest })
      } else {
        setError(err.status === 429 ? 'Too many reports right now. Please try again in a minute.'
          : err.status === 0 ? 'No connection. Check your internet and try again.'
            : err.message || 'Sending failed.')
        // Send consumes the ZIP even if the upload fails. Review a fresh one before retrying.
        setRefresh(value => value + 1)
      }
    } finally {
      setSending(false)
    }
  }

  const installUpdate = async () => {
    setDownloading(true)
    setProgress(0)
    setError(null)
    playSound('start')
    updateCleanup.current = window.electron.onUpdateProgress?.(({ received, total }) => {
      setProgress(total > 0 ? Math.round((received / total) * 100) : 0)
    })
    try {
      const response = await window.electron.installUpdate()
      if (!response.success) throw new Error(response.error || 'Update failed.')
    } catch (err) {
      setError(err.message)
      setDownloading(false)
    } finally {
      stopUpdateProgress()
    }
  }

  return (
    <dialog ref={dialogRef} className="play-report-dialog" aria-labelledby={titleId}
      onCancel={(event) => { event.preventDefault(); close() }}
      onClick={event => { if (event.target === event.currentTarget) close() }}>
      <form className="play-report-form" onSubmit={handleSend}>
        <h2 id={titleId}>{PLAY_REPORT_TITLE}</h2>

        {pendingUpdate ? (
          <>
            <p className="play-banner">
              A newer version{pendingUpdate.version || pendingUpdate.latest
                ? ` (v${pendingUpdate.version || pendingUpdate.latest})` : ''} is available.
              Update first, then report if the problem still happens.
            </p>
            {update && window.electron?.installUpdate ? (
              <button type="button" className="btn-primary play-report-update" disabled={downloading}
                onMouseEnter={playHoverSound} onClick={installUpdate}>
                {downloading ? `Downloading… ${progress}%` : `Update to v${update.version}`}
              </button>
            ) : <p className="play-report-hint">Install the update from Nucleus → Settings → Updates.</p>}
          </>
        ) : result ? (
          <div role="status" className="play-banner">
            Report sent. Thank you!
            <p className="play-report-reference">Reference: {result.slice(0, 8)}</p>
          </div>
        ) : (
          <>
            <fieldset className="play-report-types" disabled={sending}>
              <legend>Report type</legend>
              <div>
                {REPORT_TYPES.map(({ id, label }) => (
                  <label key={id}>
                    <input type="radio" name={`${titleId}-type`} value={id} checked={type === id}
                      onChange={() => setType(id)} />
                    {label}
                  </label>
                ))}
              </div>
            </fieldset>
            <label className="play-report-field">
              <span>Note (required)</span>
              <textarea required rows={2} maxLength={4000} value={description} disabled={sending}
                placeholder={type === 'idea' ? 'Describe your idea' : 'Describe what happened'}
                onChange={event => setDescription(event.target.value)} aria-describedby={`${titleId}-note`} />
              <span className="play-report-hint" id={`${titleId}-note`}>Tokens and personal file paths are removed from your note.</span>
            </label>
            <label className="play-report-field">
              <span>Contact (optional)</span>
              <input type="text" value={contact} maxLength={200} disabled={sending}
                placeholder="Discord or email" onChange={event => setContact(event.target.value)} />
            </label>
            {type === 'idea' && (
              <label className="play-report-option">
                <input type="checkbox" checked={includeGame} disabled={sending}
                  onChange={event => setIncludeGame(event.target.checked)} />
                Include my last game's log
              </label>
            )}
            {requestedGame && (
              <div className="play-report-session">
                {!fixedCard && (
                  <label className="play-report-field">
                    <span>Game</span>
                    <select value={picked} disabled={sending} onChange={event => setPicked(event.target.value)}>
                      <option value="">Last game played</option>
                      {entries.map(entry => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
                    </select>
                  </label>
                )}
                {preview?.gameSession && <p role="status">{gameSessionNotice(preview.gameSession)}</p>}
              </div>
            )}
            <section className="play-report-attachments" aria-labelledby={`${titleId}-files`} aria-busy={!preview && !previewError}>
              <h3 id={`${titleId}-files`}>What is sent</h3>
              {preview ? <ReportContents preview={preview} /> : (
                <p role="status">{previewError || 'Checking what will be sent…'}</p>
              )}
              {previewError && (
                <button type="button" className="btn-secondary" onClick={() => setRefresh(value => value + 1)}>Retry</button>
              )}
            </section>
            <p className="play-report-hint">Your report goes privately to the developer.
              If signed in, your Discord name goes with it.</p>
          </>
        )}
        {error && <p className="play-report-error" role="alert">{error}</p>}

        <div className="play-report-actions">
          <button type="button" className="btn-secondary" disabled={sending}
            onMouseEnter={playHoverSound} onClick={close}>
            {result ? 'Done' : 'Close'}
          </button>
          {!pendingUpdate && !result && (
            <button type="submit" className="btn-primary" disabled={sending || !description.trim() || !preview}
              onMouseEnter={playHoverSound}>
              {sending ? 'Sending…' : 'Send Report'}
            </button>
          )}
        </div>
      </form>
    </dialog>
  )
}

function ReportContents({ preview }) {
  const { files, fields, submitted, notSent } = preview
  const time = new Date(submitted).toLocaleString([], { dateStyle: 'medium', timeStyle: 'medium' })
  const kind = fields.kind === 'suggestion' ? 'Idea' : 'Problem'
  const note = fields.description ? 'Your note' : 'Note (required)'
  return (
    <>
      <p>{note}{fields.contact ? ' and contact details' : ''} · {kind}</p>
      <p>App version {fields.app_version} · Platform {fields.platform} · <time dateTime={submitted}>{time}</time></p>
      <ul>
        {files.map(file => (
          <li key={file.name}>
            <span>{file.name}</span>
            <span title={`${file.size.toLocaleString()} bytes`}>
              {file.truncated ? 'last ' : ''}{file.size < 1024 ? `${file.size} B` : fileSize(file.size)}
            </span>
          </li>
        ))}
      </ul>
      <p>ZIP {fileSize(fields.zip_size)}{fields.truncated ? ' · Some logs were cut or left out to fit' : ''}</p>
      {notSent.length > 0 && <p>{excludedFilesLine(notSent)}</p>}
    </>
  )
}
