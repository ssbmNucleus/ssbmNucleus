import { playHoverSound } from '../shared/audio/sounds'

/** The last card of the grid: one button that opens the project picker on the Install page. */
export default function AddGameCard({ onAdd }) {
  return (
    <button type="button" className="play-add-card" onMouseEnter={playHoverSound}
      onClick={(event) => onAdd(event.currentTarget)}>
      <span className="play-add-plus" aria-hidden="true">+</span>
      <span className="play-add-title">Add a game</span>
      <span className="play-add-line">Turn one of your projects into its own game.</span>
    </button>
  )
}
