import { useEffect, useId, useRef, useState } from 'react'
import { backendMediaUrl } from '../shared/config/config'
import { api } from '../shared/transport/api'
import { CloseIcon } from '../shared/ui/Icons'
import PortraitRetake from '../vault/PortraitRetake'
import PoseManagerModal from '../vault/characters/poses/PoseManagerModal'
import { usePortraitRetake } from '../vault/hooks/usePortraitRetake'
import './InstalledSkins.css'

function portraitPath(path, skin) {
  return `${path}/${encodeURIComponent(skin.id)}/portrait`
}

function portraitUrl(path, skin) {
  return skin.portrait ? backendMediaUrl(portraitPath(path, skin), skin.portrait) : null
}

export default function InstalledSkins({ entry, onClose }) {
  const path = `/api/play/shelf/${encodeURIComponent(entry.id)}/skins`
  const dialog = useRef(null)
  const title = useId()
  const [skins, setSkins] = useState(null)
  const [selected, setSelected] = useState(null)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)
  const [posesOpen, setPosesOpen] = useState(false)
  const [openingModel, setOpeningModel] = useState(false)
  const [model, setModel] = useState(null)
  const skin = skins?.find(row => row.id === selected)
  const retake = usePortraitRetake({
    request: ({ apply, ...data }) => {
      setError(null)
      setNotice(null)
      return api.post(portraitPath(path, skin), { action: apply ? 'apply' : 'preview', ...data })
    },
    onApplied: ({ portrait, poseName }) => {
      setSkins(rows => rows.map(row => row.id === selected ? { ...row, portrait, poseName } : row))
      setNotice('Portrait saved. It will appear on character select the next time you start the game.')
    },
    onError: setError,
  })
  const {
    generatingCsp, pendingGeneratedCsp, handleRetakeCsp, confirmGeneratedCsp,
    discardGeneratedCsp, resetPortraitRetake,
  } = retake
  const busy = generatingCsp || openingModel

  useEffect(() => {
    const controller = new AbortController()
    api.get(path, { signal: controller.signal })
      .then(data => setSkins(data.skins))
      .catch(err => { if (err.name !== 'AbortError') setError(err.message) })
    return () => controller.abort()
  }, [path])

  useEffect(() => {
    const element = dialog.current
    if (!model) element.showModal()
    return () => element.close()
  }, [model])

  const chooseSkin = (id) => {
    resetPortraitRetake()
    setPosesOpen(false)
    setError(null)
    setNotice(null)
    setSelected(id)
  }

  const openPoseEditor = async () => {
    setOpeningModel(true)
    setError(null)
    try {
      const { success, ...viewerPaths } = await api.post(portraitPath(path, skin), { action: 'model' })
      setModel({ value: skin.id, label: skin.name, viewerPaths })
    } catch (err) {
      setError(err.message)
    } finally {
      setOpeningModel(false)
    }
  }

  return (
    <>
      <dialog ref={dialog} className="play-installed-skins" aria-labelledby={title}
        onCancel={event => {
          event.preventDefault()
          if (posesOpen) setPosesOpen(false)
          else if (!busy) onClose()
        }}>
        <header className="play-skins-header">
          <div><h2 id={title}>Installed skins</h2><p>{entry.name}</p></div>
          <button type="button" className="play-quiet" onClick={onClose} disabled={busy} aria-label="Close installed skins">
            <CloseIcon />
          </button>
        </header>
        <div className="play-skins-body">
          {skins === null && !error && <p role="status">Loading installed skins…</p>}
          {skins?.length === 0 && <p>There are no installed skins in this game yet.</p>}
          {skins?.length > 0 && (
            <ul className="play-skins-list" aria-label="Installed skins">
              {skins.map(row => (
                <li key={row.id} className={row.id === selected ? 'play-skin-selected' : undefined}>
                  {row.portrait
                    ? <img src={portraitUrl(path, row)} alt="" onError={event => { event.currentTarget.hidden = true }} />
                    : <span className="play-skin-placeholder" aria-hidden="true">{row.character[0]}</span>}
                  <div className="play-skin-info">
                    <strong>{row.name}</strong>
                    <span>{row.character}{row.slot ? ` · ${row.slot}` : ''}{row.active ? ' · Active' : ''}</span>
                  </div>
                  <button type="button" className="btn-secondary" disabled={busy}
                    aria-pressed={row.id === selected} onClick={() => chooseSkin(row.id)}>Retake portrait</button>
                </li>
              ))}
            </ul>
          )}
          {skin && (
            <section className="play-skin-retake" aria-label={`Portrait for ${skin.name}`}>
              <h3>{skin.name}</h3>
              <div className="edit-modal-csp-stage">
                <PortraitRetake costume={{ ...skin, color: skin.name }} cspSrc={portraitUrl(path, skin)}
                  generatingCsp={generatingCsp} pendingGeneratedCsp={pendingGeneratedCsp}
                  onRetakeCsp={handleRetakeCsp} onConfirmGeneratedCsp={confirmGeneratedCsp}
                  onDiscardGeneratedCsp={discardGeneratedCsp}
                  posesOpen={posesOpen} setPosesOpen={setPosesOpen} anyBusy={busy}
                  onNewPose={window.electron?.viewerStart ? openPoseEditor : null} alwaysShowActions />
              </div>
              {openingModel && <p role="status">Opening pose editor…</p>}
              {notice && <p className="play-skin-notice" role="status">{notice}</p>}
            </section>
          )}
        </div>
        {error && <p className="play-skin-error" role="alert">{error}</p>}
      </dialog>
      {model && (
        <PoseManagerModal show character={skin.character} displayName={`${skin.character} · ${skin.name}`}
          portalHost={dialog.current?.closest('.app-content')}
          models={[model]} createWith={model.value} onClose={() => setModel(null)}
          onSelectPose={pose => { setModel(null); handleRetakeCsp(pose.isOriginal ? null : pose.name) }} />
      )}
    </>
  )
}
