/** The Games shortcuts choose the same saved disc and Dolphin folder as Settings. */
import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../shared/transport/api'
import { playSound } from '../shared/audio/sounds'
import { isoWasCleared, loadGamePaths, readIsoPath, saveGamePath } from '../shared/config/gamePaths'

const NEEDS_APP = 'Choosing a file needs the SSBM Nucleus app.'

export function usePlaySetup({ ready = false, needsIso = false, onChanged } = {}) {
  const [busy, setBusy] = useState({ iso: null, slippi: null })
  const [error, setError] = useState(null)
  const looked = useRef(false)
  const working = useRef(false)

  /** Ask the backend to look for the ISO. -> whether one is in use now. */
  const look = useCallback(async (automatic = false) => {
    try {
      await loadGamePaths()
      if (automatic && isoWasCleared()) return false
      const expectedPath = readIsoPath()
      const detected = await api.get('/setup/auto-detect')
      if (detected.slippiPath) {
        saveGamePath('slippi', detected.slippiPath, { onlyIfUnset: true }).catch(() => {})
      }
      if (!detected.isoPath) return false
      return (await saveGamePath('iso', detected.isoPath, { expectedPath }))?.valid === true
    } catch {
      return false   // nothing found is not an error: the button opens the file picker
    }
  }, [])

  // Once, the first time the page shows without an ISO.
  useEffect(() => {
    if (!ready || !needsIso || looked.current || working.current || isoWasCleared()) return
    looked.current = true
    working.current = true
    setBusy((current) => ({ ...current, iso: 'looking' }))
    look(true).then((found) => {
      if (found) playSound('boop')
    }).finally(() => {
      working.current = false
      setBusy((current) => ({ ...current, iso: null }))
      onChanged?.()
    })
  }, [ready, needsIso, look, onChanged])

  const chooseIso = useCallback(async () => {
    if (working.current) return
    working.current = true
    looked.current = true
    setError(null)
    try {
      setBusy((current) => ({ ...current, iso: 'looking' }))
      if (await look()) { playSound('boop'); return }
      setBusy((current) => ({ ...current, iso: null }))
      if (!window.electron?.openIsoDialog) { setError(NEEDS_APP); return }
      const path = await window.electron.openIsoDialog()
      if (!path) return
      setBusy((current) => ({ ...current, iso: 'checking' }))
      const answer = await saveGamePath('iso', path)
      if (!answer?.valid) throw new Error(answer?.message || 'That ISO could not be used.')
      playSound('boop')
    } catch (err) {
      playSound('back')
      setError(err.message || 'That ISO could not be used.')
    } finally {
      working.current = false
      setBusy((current) => ({ ...current, iso: null }))
      onChanged?.()
    }
  }, [look, onChanged])

  const chooseSlippi = useCallback(async () => {
    if (!window.electron?.selectDirectory) { setError('Choosing a folder needs the SSBM Nucleus app.'); return }
    setError(null)
    try {
      const folder = await window.electron.selectDirectory()
      if (!folder) return
      setBusy((current) => ({ ...current, slippi: 'checking' }))
      const answer = await saveGamePath('slippi', folder)
      if (!answer.valid) throw new Error(answer.error || 'That is not a Slippi Dolphin folder. Choose the Slippi netplay folder.')
      playSound('boop')
    } catch (err) {
      playSound('back')
      setError(err.message || 'That folder could not be used.')
    } finally {
      setBusy((current) => ({ ...current, slippi: null }))
      onChanged?.()
    }
  }, [onChanged])

  return { busy, error, chooseIso, chooseSlippi }
}
