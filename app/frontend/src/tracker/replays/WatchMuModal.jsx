import { useEffect, useRef, useState } from 'react'
import { playSound, playHoverSound } from '../../shared/audio/sounds'
import '../lib/ModsModal.css'

const SPEED_KEY = 'tracker.muReplaySpeed'

export default function WatchMuModal({ speeds, onClose, onStart }) {
  const dialog = useRef(null)
  const [savedSpeed, setSavedSpeed] = useState(() => {
    try { return localStorage.getItem(SPEED_KEY) } catch { return null }
  })
  const speed = speeds.includes(savedSpeed) ? savedSpeed : speeds[0]

  useEffect(() => {
    if (!dialog.current.open) dialog.current.showModal()
  }, [])

  return (
    <dialog ref={dialog} className="watchmods-modal watchmu-modal" aria-labelledby="watchmu-title"
            onClose={onClose} closedby="any">
      <div className="watchmods-head">
        <h3 id="watchmu-title">Watch in Nucleus Unlocked</h3>
        <button type="button" className="watchmods-close" aria-label="Close" onMouseEnter={playHoverSound}
                onClick={() => dialog.current.close()}>×</button>
      </div>
      <form onSubmit={(event) => {
        event.preventDefault()
        playSound('start')
        dialog.current.close()
        onStart(speed)
      }}>
        {speeds.length > 0 && (
          <label className="watchmods-player watchmu-option">
            Speed
            <select value={speed} onChange={(event) => {
              const next = event.target.value
              setSavedSpeed(next)
              try { localStorage.setItem(SPEED_KEY, next) } catch {}
            }}>
              {speeds.map((value) => <option key={value} value={value}>{value}x</option>)}
            </select>
          </label>
        )}
        <button type="submit" className="watchmods-start" onMouseEnter={playHoverSound}>Start</button>
      </form>
    </dialog>
  )
}
