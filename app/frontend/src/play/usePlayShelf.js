/**
 * usePlayShelf - the shelf as the Play page reads it (GET /api/play/shelf), reloaded when
 * the page shows and when a game is added.
 *
 *   const { entries, env, error, reload } = usePlayShelf(visible)
 *
 * env is what every card needs besides its entry: { platform, client, managed, retailIso, slippiPath }
 * (managed: the installed Nucleus game client, play/managed.py status).
 * The Slippi Dolphin folder is the one the rest of Nucleus keeps (its Settings, Files & setup; a card's
 * Set up Dolphin button sets the same one, usePlaySetup).
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../shared/transport/api'
import { useJobEnd } from '../shared/jobs/useJobs'
import { GAME_PATHS_EVENT, useGamePath } from '../shared/config/gamePaths'

export const SHELF_ADD_KIND = 'shelf_add'

export function usePlayShelf(visible = true) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const requestId = useRef(0)
  const iso = useGamePath('iso')
  const slippiPath = useGamePath('slippi')

  const reload = useCallback(async () => {
    const id = ++requestId.current
    try {
      const answer = await api.get('/api/play/shelf')
      if (id !== requestId.current) return null
      setData(answer)
      setError(null)
      return answer
    } catch (err) {
      if (id !== requestId.current) return null
      setError(err.status === 404 ? 'Unlocked is not available in this build.' : (err.message || 'Unlocked could not load.'))
      return null
    }
  }, [])

  useEffect(() => { if (visible) reload() }, [visible, reload])
  useEffect(() => {
    window.addEventListener(GAME_PATHS_EVENT, reload)
    return () => window.removeEventListener(GAME_PATHS_EVENT, reload)
  }, [reload])
  useJobEnd(SHELF_ADD_KIND, () => { reload() })

  const env = {
    platform: data?.platform || { supported: true },
    client: data?.client || { set: false, valid: false },
    managed: data?.managed || null,
    retailIso: iso && (iso === data?.retailIso?.path || iso === data?.retailIso?.missing)
      ? data.retailIso : { set: !!iso, path: iso || null },
    slippiPath,
  }
  return { loaded: !!data, entries: data?.entries || [], env, error, reload }
}
