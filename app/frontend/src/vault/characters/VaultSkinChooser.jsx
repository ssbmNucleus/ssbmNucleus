import { playSound, playHoverSound } from '../../shared/audio/sounds'
import { skinKey } from './skinChooserSelection'
import '../ModeButtons.css'
import '../BulkCapture.css'

export default function VaultSkinChooser({ groups, selection, presets = [],
  emptyMessage = 'No costumes in your vault.', disabled = false, status,
  onCancel, cancelDisabled = false, actionLabel, onConfirm,
}) {
  const { selected, setMany, clear } = selection
  const entries = groups.flatMap(([, items]) => items)
  const chosen = entries.filter(entry => selected.has(skinKey(entry)))
  const select = (items, checked) => { playSound('boop'); setMany(items, checked) }

  return (
    <>
      <div className="bulk-capture-toolbar">
        {presets.map(({ label, title, items }) => (
          <button key={label} type="button" className="mode-btn" onMouseEnter={playHoverSound}
            title={title} disabled={disabled} onClick={() => select(items, true)}>
            {label} ({items.length})
          </button>
        ))}
        <button type="button" className="mode-btn" onMouseEnter={playHoverSound}
          disabled={disabled} onClick={() => select(entries, true)}>
          Select all ({entries.length})
        </button>
        <button type="button" className="mode-btn" onMouseEnter={playHoverSound}
          disabled={disabled} onClick={() => { playSound('boop'); clear() }}>Clear</button>
        <span className="bulk-capture-count" aria-live="polite">{chosen.length} selected</span>
      </div>

      <div className="bulk-capture-body">
        {groups.length === 0
          ? <p className="bulk-capture-muted">{emptyMessage}</p>
          : groups.map(([name, items]) => {
            const allSelected = items.every(entry => selected.has(skinKey(entry)))
            return (
              <div key={name} className="bulk-capture-stage">
                <div className="bulk-capture-stage-head">
                  <strong>{name}</strong>
                  <span className="bulk-capture-muted">({items.length})</span>
                  <button type="button" className="mode-btn" disabled={disabled}
                    aria-label={allSelected ? `Deselect all ${name} skins` : `Select all ${name} skins`}
                    onClick={() => select(items, !allSelected)}>
                    {allSelected ? 'None' : 'All'}
                  </button>
                </div>
                <div className="bulk-capture-grid">
                  {items.map(entry => {
                    const key = skinKey(entry)
                    const checked = selected.has(key)
                    return (
                      <button key={key} type="button" role="checkbox" aria-checked={checked} disabled={disabled}
                        onClick={() => select([entry], !checked)} onMouseEnter={playHoverSound}
                        className={`bulk-capture-card bulk-capture-skin${checked ? ' selected' : ''}`}>
                        <span className="bulk-capture-thumb">
                          {entry.portraitUrl
                            ? <img src={entry.portraitUrl} alt="" loading="lazy" />
                            : <span className="noshot">no CSP</span>}
                        </span>
                        <span className="bulk-capture-card-label">
                          <span><span aria-hidden="true">{checked ? '☑ ' : '☐ '}</span>{entry.name}</span>
                        </span>
                      </button>
                    )
                  })}
                </div>
              </div>
            )
          })}
      </div>

      <div className="bulk-capture-footer">
        {status && <p className="bulk-capture-status" role="status">{status}</p>}
        <button type="button" className="mode-btn" disabled={cancelDisabled} onClick={onCancel}>Cancel</button>
        <button type="button" className="mode-btn mode-btn-primary" disabled={disabled || chosen.length === 0}
          onMouseEnter={playHoverSound} onClick={() => onConfirm(chosen)}
          style={{ opacity: disabled || chosen.length === 0 ? 0.5 : 1 }}>
          {actionLabel(chosen.length)}
        </button>
      </div>
    </>
  )
}
