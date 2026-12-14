import { clipFrames, editTime } from './timeline'

/** The saved clips of the project, compact, with the one way to find more:
 * Add combo opens the search (AddComboDialog). */
export default function ClipBin({ clips, onOpenSearch, onRemove, onPlace }) {
  return (
    <section className="cv-bin cv-panel" aria-label="Clip bin">
      <button type="button" className="cv-button cv-add-combo" onClick={onOpenSearch}>
        <span aria-hidden="true">+</span> Add combo
      </button>
      <div className="cv-section-head">
        <h2>Clip bin</h2>
        <span>{clips.length} saved</span>
      </div>
      <div className="cv-bin-items">
        {clips.length ? clips.map((clip) => (
          <div key={clip.id} className="cv-bin-row">
            <span>
              <strong title={clip.name}>{clip.name}</strong>
              <small>{editTime(clipFrames(clip))} · Frames {clip.start_frame} to {clip.end_frame}</small>
            </span>
            <button type="button" className="cv-button" onClick={() => onPlace(clip)}
                    aria-label={`Add ${clip.name} to the timeline`}>+ Timeline</button>
            <button type="button" className="cv-button cv-icon" aria-label={`Remove ${clip.name} from bin`}
                    onClick={() => onRemove(clip.id)}>×</button>
          </div>
        )) : <p className="cv-muted">Combos you keep for later wait here. Use Add combo to find them.</p>}
      </div>
    </section>
  )
}
