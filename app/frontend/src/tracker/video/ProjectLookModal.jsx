import { useEffect, useState } from 'react'
import { api } from '../../shared/transport/api'
import { playHoverSound } from '../../shared/audio/sounds'
import LookRows from '../lib/LookRows'
import { EMPTY_LOOK, setProjectPick } from './looks'
import '../lib/ModsModal.css'

/** The project's default skins for real renders, one per character and
 * stage on the timeline (the Combos tab's playlist pickers). Clips inherit
 * them unless they set their own. Changes apply as they are picked. */
export default function ProjectLookModal({ entries, look, onLook, onClose }) {
  const [options, setOptions] = useState(null)
  const [error, setError] = useState('')
  const clips = entries.map(({ game_id, start_frame, end_frame }) => ({ game_id, start_frame, end_frame }))
  const asked = JSON.stringify(clips)

  useEffect(() => {
    api.post('/api/nucleome/watch-mods/playlist-options', { clips })
      .then(setOptions)
      .catch(() => setError('Backend unavailable'))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asked])

  const current = look || EMPTY_LOOK
  return (
    <div className="watchmods-overlay" onClick={onClose}>
      <div className="watchmods-modal" role="dialog" aria-modal="true" aria-label="Project skins"
           onClick={(e) => e.stopPropagation()}>
        <div className="watchmods-head">
          <h3>Project skins</h3>
          <button className="watchmods-close" onMouseEnter={playHoverSound} onClick={onClose}>×</button>
        </div>
        <p className="watchmods-playlist-note">
          Real renders dress every clip in these, unless the clip sets its own on the timeline.
          The light preview cannot show skins.
        </p>
        {!options && !error && <p className="watchmods-loading">Loading…</p>}
        {error && <p className="watchmods-warn">{error}</p>}
        {options && (
          <LookRows
            characters={options.characters}
            stages={options.stages}
            value={(kind, id) => (kind === 'stage' ? current.stages : current.characters)[id] || ''}
            onChange={(kind, id, value) => onLook(setProjectPick(current, kind, id, value))}
          />
        )}
        <div className="watchmods-actions">
          <button className="watchmods-start" onMouseEnter={playHoverSound} onClick={onClose}>Done</button>
        </div>
      </div>
    </div>
  )
}
