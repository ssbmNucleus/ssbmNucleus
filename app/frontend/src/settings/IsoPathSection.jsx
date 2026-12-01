import { useEffect, useState } from 'react'
import { playSound, playHoverSound } from '../shared/audio/sounds'
import { api } from '../shared/transport/api'
import { restoreAlternateGamePath, saveGamePath, useGamePath } from '../shared/config/gamePaths'
import { classifyIsoVerification, classifyIsoVerificationFailure } from './isoVerification'

export default function IsoPathSection({ active = true }) {
  const vanillaIsoPath = useGamePath('iso')
  const [verification, setVerification] = useState(null)
  const [operation, setOperation] = useState('')
  const [notice, setNotice] = useState(null)
  const [retry, setRetry] = useState(0)
  const result = verification?.path === vanillaIsoPath ? verification : null
  const verifyingIso = !!vanillaIsoPath && !result
  const isoVerified = result?.status === 'valid' ? true : result?.status === 'invalid' ? false : null
  const showNotice = (text, type, path = vanillaIsoPath) => setNotice({ text, type, path })

  useEffect(() => {
    if (!active || !vanillaIsoPath) return
    const request = new AbortController()
    setVerification(null)
    api.post('/verify-iso', { isoPath: vanillaIsoPath }, { signal: request.signal })
      .then(classifyIsoVerification)
      .then(outcome => {
        if (!request.signal.aborted) setVerification({ ...outcome, path: vanillaIsoPath })
      })
      .catch(error => {
        if (!request.signal.aborted) {
          setVerification({ ...classifyIsoVerificationFailure(error), path: vanillaIsoPath, missing: error.status === 404 })
        }
      })
    return () => request.abort()
  }, [active, vanillaIsoPath, retry])

  const chooseIso = async (find = false) => {
    setOperation(find ? 'find' : 'browse')
    setNotice(null)
    try {
      if (find) {
        if (await restoreAlternateGamePath('iso')) return
        const detected = await api.get('/setup/auto-detect').catch(() => null)
        if (detected?.slippiPath) {
          saveGamePath('slippi', detected.slippiPath, { onlyIfUnset: true }).catch(() => {})
        }
        if (detected?.isoPath) {
          const saved = await saveGamePath('iso', detected.isoPath).catch(() => null)
          if (saved?.valid) {
            setRetry(current => current + 1)
            return
          }
        }
        if (detected?.isoProblem) showNotice(detected.isoProblem.message, 'error')
      }
      if (!window.electron?.openIsoDialog) throw new Error('Choosing a file needs the SSBM Nucleus app.')
      const path = await window.electron.openIsoDialog()
      if (!path) return
      const outcome = classifyIsoVerification(await saveGamePath('iso', path))
      if (outcome.status === 'valid') setRetry(current => current + 1)
      else showNotice(outcome.message, 'error')
    } catch (error) {
      showNotice(classifyIsoVerificationFailure(error).message, 'warning')
    } finally {
      setOperation('')
    }
  }

  const clearIso = async () => {
    setOperation('clear')
    try {
      await saveGamePath('iso', '')
      showNotice('Vanilla ISO path cleared', 'success', '')
    } catch (error) {
      showNotice(error.message, 'error')
    } finally {
      setOperation('')
    }
  }

  const busy = verifyingIso || !!operation
  const verificationUnavailable = result?.status === 'unavailable'
  const isoMessage = notice?.path === vanillaIsoPath ? notice : result && {
    text: result.message,
    type: verificationUnavailable ? 'warning' : isoVerified ? 'success' : 'error',
  }
  return (
    <section className="settings-section">
      <h3>Vanilla ISO</h3>
      <p className="section-description">
        Choose your original NTSC 1.02 Melee ISO for Unlocked, project builds and xdelta patches.
      </p>

      <div className="iso-path-container">
        {vanillaIsoPath ? (
          <div className={`iso-path-display ${result?.missing ? 'missing' : isoVerified === true ? 'verified' : isoVerified === false ? 'invalid' : ''}`}>
            <span className="iso-status-icon">
              {verifyingIso ? '...' : isoVerified === true ? '✓' : isoVerified === false ? '✕' : '?'}
            </span>
            <span className="iso-path-text" title={vanillaIsoPath}>{vanillaIsoPath}</span>
            <button
              className="iso-clear-button"
              onMouseEnter={playHoverSound}
              onClick={() => { playSound('boop'); clearIso(); }}
              title="Clear ISO path"
              disabled={busy}
            >
              ×
            </button>
          </div>
        ) : (
          <div className="iso-path-empty">No ISO path set</div>
        )}
        <button
          className="iso-browse-button"
          onMouseEnter={playHoverSound}
          onClick={() => { playSound('boop'); chooseIso(); }}
          disabled={busy}
        >
          {verifyingIso || operation === 'browse' ? 'Verifying...' : vanillaIsoPath && !result?.missing ? 'Change' : 'Browse'}
        </button>
        {(!vanillaIsoPath || result?.missing) && (
          <button className="iso-browse-button" onMouseEnter={playHoverSound} disabled={busy}
            onClick={() => { playSound('boop'); chooseIso(true) }}>
            {operation === 'find' ? 'Looking…' : 'Find ISO'}
          </button>
        )}
      </div>

      {isoMessage?.text && (
        <div className={`message ${isoMessage.type}`}>
          {isoMessage.text}
          {verificationUnavailable && vanillaIsoPath && (
            <button
              className="iso-browse-button"
              onClick={() => { setNotice(null); setRetry(current => current + 1) }}
              disabled={busy}
            >
              Retry verification
            </button>
          )}
        </div>
      )}
    </section>
  )
}
