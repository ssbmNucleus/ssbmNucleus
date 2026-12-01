/**
 * usePlayLaunch - starting games and following the play_launch job (play/launch.py).
 *
 *   const { active, lastByEntry, errors, launch, openGameSettings } = usePlayLaunch(onChanged)
 *
 * active        the running play_launch job (one at a time), or null
 * lastByEntry   each entry's newest ended play_launch job while Play has been open
 * errors        each entry's refused start message and time, cleared on the next try
 * checking      the entry waiting for a managed-client launch check, or null
 * verdict       the latest verified update refusal returned by a launch, or null
 * setError      (entryId, message|null): show another refusal on a card (the entry menu's)
 */
import { useCallback, useRef, useState } from 'react'
import { api } from '../shared/transport/api'
import { useActiveJob, useJobEnd } from '../shared/jobs/useJobs'
import { playSound } from '../shared/audio/sounds'
import { readSlippiPath } from '../shared/config/gamePaths'

export const LAUNCH_KIND = 'play_launch'
export const SETTINGS_KEY = '__settings__'

export function usePlayLaunch(onChanged, managedClient) {
  const active = useActiveJob(LAUNCH_KIND)
  const [lastByEntry, setLastByEntry] = useState({})
  const [errors, setErrors] = useState({})
  const [checking, setChecking] = useState(null)
  const [verdict, setVerdict] = useState(null)
  const requestingLaunch = useRef(false)

  const setError = (key, message) => {
    const error = message ? { message, at: Date.now() / 1000 } : null
    setErrors((current) => ({ ...current, [key]: error }))
  }

  useJobEnd(LAUNCH_KIND, (job) => {
    const key = job.params?.entryId || SETTINGS_KEY
    setLastByEntry((current) => ({ ...current, [key]: job }))
    if (job.params?.settingsWindow && job.status === 'failed') {
      setError(SETTINGS_KEY, job.error || 'The settings window could not open.')
    }
    onChanged?.()
  })

  const launch = useCallback(async (entry, target) => {
    if (requestingLaunch.current) return
    requestingLaunch.current = true
    const checksFeed = managedClient && target === 'mu'
    if (checksFeed) setChecking(entry.id)
    setError(entry.id, null)
    try {
      await api.post(`/api/play/launch/${encodeURIComponent(entry.id)}`, { target, slippiPath: readSlippiPath() })
      if (checksFeed) setVerdict(null)
      playSound('start')
    } catch (err) {
      playSound('back')
      if (err.data?.code === 'client_update_required') {
        setVerdict(err.data)
        onChanged?.()
      } else {
        setError(entry.id, err.message || 'The game could not start.')
      }
    } finally {
      requestingLaunch.current = false
      if (checksFeed) setChecking(null)
    }
  }, [onChanged, managedClient])

  const openGameSettings = useCallback(async () => {
    setError(SETTINGS_KEY, null)
    try {
      await api.post('/api/play/settings-window', {})
      playSound('boop')
    } catch (err) {
      playSound('back')
      setError(SETTINGS_KEY, err.message || 'The settings window could not open.')
    }
  }, [])

  return { active, lastByEntry, errors, checking, verdict, launch, openGameSettings, setError }
}
