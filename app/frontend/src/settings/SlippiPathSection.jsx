import { useEffect, useState } from 'react'
import { playSound, playHoverSound } from '../shared/audio/sounds'
import { api } from '../shared/transport/api'
import { restoreAlternateGamePath, saveGamePath, useGamePath } from '../shared/config/gamePaths'

export default function SlippiPathSection({ active = true }) {
  const slippiDolphinPath = useGamePath('slippi')
  const [verification, setVerification] = useState(null)
  const [notice, setNotice] = useState(null)
  const [operation, setOperation] = useState('')
  const [retry, setRetry] = useState(0)
  const result = verification?.path === slippiDolphinPath ? verification : null
  const slippiVerified = result?.valid ?? null
  const verifyingSlippi = !!slippiDolphinPath && !result
  const showNotice = (text, type, path = slippiDolphinPath) => setNotice({ text, type, path })

  useEffect(() => {
    if (!active || !slippiDolphinPath) return
    const request = new AbortController()
    setVerification(null)
    api.post('/settings/slippi-path/verify', { slippiPath: slippiDolphinPath }, { signal: request.signal })
      .then(data => {
        if (!request.signal.aborted) setVerification({ ...data, path: slippiDolphinPath })
      })
      .catch(error => {
        if (!request.signal.aborted) {
          setVerification({ path: slippiDolphinPath, valid: false, error: error.message, missing: error.data?.missing })
        }
      })
    return () => request.abort()
  }, [active, slippiDolphinPath, retry])

  const chooseSlippi = async (find = false) => {
    setOperation(find ? 'find' : 'browse')
    setNotice(null)
    try {
      if (find) {
        if (await restoreAlternateGamePath('slippi')) return
        const detected = await api.get('/setup/auto-detect').catch(() => null)
        if (detected?.slippiPath) {
          const saved = await saveGamePath('slippi', detected.slippiPath).catch(() => null)
          if (saved?.valid) {
            setRetry(current => current + 1)
            return
          }
        }
      }
      if (!window.electron?.selectDirectory) throw new Error('Choosing a folder needs the SSBM Nucleus app.')
      const path = await window.electron.selectDirectory()
      if (!path) return
      const saved = await saveGamePath('slippi', path)
      if (!saved?.valid) throw new Error(saved?.error || 'Invalid path. Please select the Slippi netplay folder.')
      setRetry(current => current + 1)
      showNotice('Valid Slippi Dolphin path!', 'success', saved.path ?? path)
    } catch (error) {
      showNotice(error.message, 'error')
    } finally {
      setOperation('')
    }
  }

  const clearSlippi = async () => {
    setOperation('clear')
    setNotice(null)
    try {
      await saveGamePath('slippi', '')
      showNotice('Slippi Dolphin path cleared', 'success', '')
    } catch (error) {
      showNotice(error.message, 'error')
    } finally {
      setOperation('')
    }
  }

  const slippiMessage = notice?.path === slippiDolphinPath ? notice : result?.error && { text: result.error, type: 'error' }
  return (
    <section className="settings-section">
      <h3>Slippi Dolphin</h3>
      <p className="section-description">
        Set the path to your Slippi Dolphin netplay folder for Dolphin playback and texture packs.
        <br />
        <span className="path-hint">
          {navigator.platform?.startsWith('Win')
            ? 'Example: C:\\Users\\[you]\\AppData\\Roaming\\Slippi Launcher\\netplay'
            : 'Example: ~/.config/Slippi Launcher/netplay'}
        </span>
      </p>

      <div className="iso-path-container">
        {slippiDolphinPath ? (
          <div className={`iso-path-display ${result?.missing ? 'missing' : slippiVerified === true ? 'verified' : slippiVerified === false ? 'invalid' : ''}`}>
            <span className="iso-status-icon">
              {verifyingSlippi ? '...' : slippiVerified === true ? '✓' : slippiVerified === false ? '✕' : '?'}
            </span>
            <span className="iso-path-text" title={slippiDolphinPath}>{slippiDolphinPath}</span>
            <button
              className="iso-clear-button"
              onMouseEnter={playHoverSound}
              onClick={() => { playSound('boop'); clearSlippi(); }}
              title="Clear Slippi path" disabled={!!operation}
            >
              ×
            </button>
          </div>
        ) : (
          <div className="iso-path-empty">No Slippi Dolphin path set</div>
        )}
        <button
          className="iso-browse-button"
          onMouseEnter={playHoverSound}
          onClick={() => { playSound('boop'); chooseSlippi(); }}
          disabled={verifyingSlippi || !!operation}
        >
          {verifyingSlippi || operation === 'browse' ? 'Verifying...' : slippiDolphinPath && slippiVerified !== false ? 'Change' : 'Browse'}
        </button>
        {(!slippiDolphinPath || slippiVerified === false) && (
          <button className="iso-browse-button" onMouseEnter={playHoverSound}
            disabled={verifyingSlippi || !!operation} onClick={() => { playSound('boop'); chooseSlippi(true) }}>
            {operation === 'find' ? 'Looking…' : 'Find Slippi Dolphin'}
          </button>
        )}
      </div>

      {slippiVerified && slippiDolphinPath && (
        <div className="derived-paths">
          <div className="derived-path">
            <span className="derived-label">Dump:</span>
            <span className="derived-value">{slippiDolphinPath}/User/Dump/Textures/GALE01</span>
          </div>
          <div className="derived-path">
            <span className="derived-label">Load:</span>
            <span className="derived-value">{slippiDolphinPath}/User/Load/Textures/GALE01</span>
          </div>
        </div>
      )}

      {slippiMessage?.text && (
        <div className={`message ${slippiMessage.type}`}>
          {slippiMessage.text}
        </div>
      )}
    </section>
  )
}
