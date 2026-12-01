import { playHoverSound } from '../audio/sounds'
import { modeOptions } from './modeCycle'
import './ModeSwitch.css'

// The header's mode switch: every mode this build has, side by side beside the wordmark, with the
// one on screen highlighted in its own accent (Nucleus cyan, Tracker green, Unlocked purple). A
// click goes straight to that mode. The wordmark's own click still goes to the next mode
// (BrandWordmark.jsx), but that never told anyone there were other modes: this does.
// A build with one mode renders nothing.
export default function ModeSwitch({ mode, cycle, onSelect }) {
  const options = modeOptions(cycle, mode)
  if (options.length < 2) return null
  return (
    <nav className="mode-switch" aria-label="App mode">
      {options.map((option) => (
        <button
          key={option.id}
          type="button"
          className={`mode-switch-option mode-switch-option--${option.id}${option.current ? ' active' : ''}`}
          aria-current={option.current ? 'page' : undefined}
          title={option.current ? `You are in ${option.name}` : `Switch to ${option.name}`}
          onMouseEnter={playHoverSound}
          onClick={() => { if (!option.current) onSelect(option.id) }}
        >
          {option.name}
        </button>
      ))}
    </nav>
  )
}
