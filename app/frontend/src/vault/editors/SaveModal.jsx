import { useState } from 'react'
import { playSound } from '../../shared/audio/sounds'

export default function SaveModal({
  itemLabel = 'skin', skinName, setSkinName, isSaving, saveError, onSave, onClose,
  skinEdit, savedOver, isDirty
}) {
  const [confirmUndo, setConfirmUndo] = useState(false)
  const stage = itemLabel === 'stage'
  const canReplace = !stage && Boolean(skinEdit?.revision)
  const cancel = () => {
    if (isSaving) return
    playSound('back')
    if (confirmUndo) setConfirmUndo(false)
    else onClose()
  }
  const saveNew = () => {
    if (!isSaving && skinName.trim()) onSave('new')
  }

  return (
    <div className="skin-creator-save-overlay" onClick={cancel}
      onKeyDown={e => { if (e.key === 'Escape') cancel() }}>
      <div className="skin-creator-save-modal" role="dialog" aria-modal="true" aria-labelledby="save-title"
        onClick={e => e.stopPropagation()}>
        <h2 id="save-title">{confirmUndo ? 'Undo last save?' : savedOver ? 'Skin saved' : 'Save to Vault'}</h2>
        {confirmUndo ? (
          <p>Restore the previous version of <strong>{skinEdit.name}</strong> and close the editor?
            {isDirty && ' Your unsaved edits will be discarded.'}</p>
        ) : savedOver ? (
          <p>Updated <strong>{skinEdit.name}</strong> in the Vault. You can undo this from Save when you reopen Edit Textures.</p>
        ) : (
          <>
            <label htmlFor="skin-name">{stage ? 'Stage name' : 'New skin name'}</label>
            <input id="skin-name" className="skin-name-input" value={skinName}
              onChange={e => setSkinName(e.target.value)}
              placeholder={stage ? 'Stage name…' : 'Skin name…'}
              disabled={isSaving} autoFocus
              onKeyDown={e => { if (e.key === 'Enter') saveNew() }} />
            <div className="save-modal-buttons">
              <button className="save-cancel" onClick={cancel} disabled={isSaving}>Cancel</button>
              <button className="save-confirm" onClick={saveNew} disabled={isSaving || !skinName.trim()}>
                {stage ? 'Save' : 'Save as new skin'}
              </button>
            </div>
            {!stage && <div className="skin-save-original">
              {canReplace ? <>
                <p>Keep <strong>{skinEdit.name}</strong> in its current slot with its sound pack. Only the last save can be undone.</p>
                <div className="save-modal-buttons">
                  {skinEdit.can_undo && <button className="save-cancel" disabled={isSaving}
                    onClick={() => setConfirmUndo(true)}>Undo last save</button>}
                  <button className="save-cancel save-over" disabled={isSaving}
                    onClick={() => onSave('overwrite')}>Save over this skin</button>
                </div>
              </> : <p>{skinEdit?.reason || 'Vanilla costumes are read-only.'}</p>}
            </div>}
          </>
        )}
        {(confirmUndo || savedOver) && <div className="save-modal-buttons">
          <button className="save-cancel" disabled={isSaving} autoFocus onClick={cancel}>{confirmUndo ? 'Cancel' : 'Done'}</button>
          <button className="save-cancel save-over" disabled={isSaving}
            onClick={() => confirmUndo ? onSave('undo') : setConfirmUndo(true)}>
            {confirmUndo ? 'Restore previous skin' : 'Undo last save'}
          </button>
        </div>}
        {isSaving && <div role="status">{confirmUndo ? 'Restoring…' : 'Saving…'}</div>}
        {saveError && <div className="save-error" role="alert">{saveError}</div>}
      </div>
    </div>
  )
}
