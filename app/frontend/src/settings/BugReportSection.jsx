/**
 * BugReportSection - Settings entry point for the Bug Report modal.
 *
 * Deliberately thin (the CreditsSection pattern): the form lives in
 * BugReportModal so Settings stays a grid of short cards.
 */
import { useState } from 'react'
import { playSound, playHoverSound } from '../shared/audio/sounds'
import { PLAY_ENABLED } from '../shared/config/features'
import { PLAY_REPORT_TITLE } from '../play/gameReportForm'
import BugReportModal from './BugReportModal'

export default function BugReportSection() {
  const [show, setShow] = useState(false)

  return (
    <section className="settings-section">
      <h3>Bug Report</h3>
      {PLAY_ENABLED && (
        <p className="section-description">
          For problems with the SSBM Nucleus app. For a problem in a game, use <strong>{PLAY_REPORT_TITLE}</strong> in Unlocked.
        </p>
      )}
      <button
        className="credits-open-button bugreport-open-button"
        onMouseEnter={playHoverSound}
        onClick={() => { playSound('start'); setShow(true) }}
      >
        Report a Bug
      </button>

      <BugReportModal show={show} onClose={() => setShow(false)} />
    </section>
  )
}
