import { useEffect, useState } from 'react'
import { playHoverSound, playSound } from '../shared/audio/sounds'
import { getStartggSlug, setStartggSlug, parseSlug, fetchStartggProfile, clearStartggCache } from '../tracker/tournaments/startgg'
import './AccountSection.css'

// A tournament-bracket glyph for start.gg
const StartggIcon = props => (
  <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>
    <path d="M8 4H5v16h3M16 4h3v16h-3" />
  </svg>
)

export default function StartggSection() {
  const [startgg, setStartgg] = useState(getStartggSlug())
  const [startggInput, setStartggInput] = useState('')
  const [startggProfile, setStartggProfile] = useState(null)
  const [startggAvatarFailed, setStartggAvatarFailed] = useState(false)

  const connectStartgg = event => {
    event.preventDefault()
    const slug = parseSlug(startggInput)
    if (!slug) return
    setStartggSlug(slug)
    setStartgg(slug)
    setStartggInput('')
    playSound('start')
  }

  // Resolve the connected start.gg slug to a gamertag + PFP (backend holds the token).
  useEffect(() => {
    if (!startgg) { setStartggProfile(null); return undefined }
    let live = true
    setStartggAvatarFailed(false)
    fetchStartggProfile(startgg).then(p => { if (live) setStartggProfile(p) })
    return () => { live = false }
  }, [startgg])

  return (
    <section className="settings-section account-section">
      <h3>Tournament profile</h3>
      <div className="account-provider account-startgg-provider">
        <span className="account-provider-label"><StartggIcon /> start.gg</span>
        {startgg ? (
          <div className="account-signed-in">
            <div className="account-avatar account-startgg-avatar">
              {startggProfile?.image && !startggAvatarFailed ? (
                <img src={startggProfile.image} alt="" onError={() => setStartggAvatarFailed(true)} />
              ) : (
                (startggProfile?.gamer_tag || startgg)[0].toUpperCase()
              )}
            </div>
            <div className="account-identity">
              <strong>{startggProfile?.gamer_tag || startgg}</strong>
              {/* deliberately no real name here — gamer tag + PFP only */}
              <span className="account-patreon-sub">start.gg profile</span>
            </div>
            <button
              type="button"
              className="account-signout"
              onMouseEnter={playHoverSound}
              onClick={() => { playSound('back'); clearStartggCache(startgg); setStartggSlug(''); setStartgg(''); setStartggProfile(null) }}
            >
              Disconnect
            </button>
          </div>
        ) : (
          <form className="account-form account-startgg-form" onSubmit={connectStartgg}>
            <input
              value={startggInput}
              onChange={event => setStartggInput(event.target.value)}
              placeholder="Your start.gg profile URL or slug"
              autoComplete="off"
            />
            <button
              type="submit"
              className="account-startgg-btn"
              disabled={!startggInput.trim()}
              onMouseEnter={playHoverSound}
            >
              <StartggIcon /> Connect start.gg
            </button>
          </form>
        )}
      </div>
    </section>
  )
}
