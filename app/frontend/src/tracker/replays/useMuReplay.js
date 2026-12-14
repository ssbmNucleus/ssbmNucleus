import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../shared/transport/api'
import { useJob } from '../../shared/jobs/useJobs'
import { appAlert } from '../../shared/ui/appDialogs'

/**
 * useMuReplay - "Watch in Nucleus Unlocked" for a Tracker replay row (Play builds only).
 *
 * GET /api/play/replay reports availability and supported speed choices. POST
 * /api/play/replay {path, speed?} starts the game's replay viewer as a play_launch job; the backend
 * takes only a replay Tracker indexed. When the viewer ends badly (it could not open the
 * replay, crashed), the job's message is shown.
 *
 * Returns null when Play is off (the action is not offered), else
 * { available, reason, speeds, checkingPath, watch(game, speed), refresh() }.
 */
const QUIET = new Set(['quit', 'started', 'unwatched'])

export function endedBadly(record) {
  if (!record) return null
  if (record.status === 'failed') return record.error || 'Nucleus Unlocked could not play that replay.'
  if (record.status === 'done' && record.result && !QUIET.has(record.result.outcome)) {
    return record.result.message || 'Nucleus Unlocked could not play that replay.'
  }
  return null
}

export function useMuReplay(enabled) {
  const [status, setStatus] = useState(null)
  const [jobId, setJobId] = useState(null)
  const [checkingPath, setCheckingPath] = useState(null)
  const starting = useRef(false)
  const told = useRef(null)
  const job = useJob(jobId)

  const refresh = useCallback(() => {
    if (!enabled) return
    api.get('/api/play/replay')
      .then((data) => setStatus({
        available: Boolean(data.available), reason: data.reason || null, speeds: data.replay_speeds || [],
      }))
      .catch(() => setStatus(null))          // Play is not in this backend: nothing to offer
  }, [enabled])

  useEffect(() => { refresh() }, [refresh])

  useEffect(() => {
    const problem = endedBadly(job)
    if (problem && told.current !== jobId) {
      told.current = jobId
      appAlert(problem)
    }
  }, [job, jobId])

  const watch = useCallback(async (game, speed) => {
    if (starting.current) return
    starting.current = true
    setCheckingPath(game.path)
    try {
      const body = { path: game.path }
      if (status?.speeds.includes(speed)) body.speed = speed
      const data = await api.post('/api/play/replay', body)
      setJobId(data.job_id || null)
    } catch (err) {
      appAlert(err.message || 'Nucleus Unlocked could not play that replay.')
      refresh()
    } finally {
      starting.current = false
      setCheckingPath(null)
    }
  }, [refresh, status])

  if (!enabled || !status) return null
  return { ...status, checkingPath, watch, refresh }
}
