import { useEffect, useMemo, useState } from 'react'
import { ACTIVE } from '../../shared/jobs/jobStore.js'
import { api } from '../../shared/transport/api'
import { useJobList } from '../../shared/jobs/useJobs'
import { CLIP_RENDER_KIND, clipRenderState, clipSignature } from './clipRenders'

const CV = '/api/nucleome/combo-video'
const FINAL_RENDER_KIND = 'combo_video_render'

/** Each timeline clip's real-render badge (clipRenders.js) for the editor's
 * current clips, asked again after every edit that can change a clip's key
 * and when a clip render or a final render ends; plus the disk they use, the
 * replay frame each freeze holds (`freezeAt`: clip id -> frame) and the hits
 * each clip's impact effects land on (`impacts`: clip id -> [{frame, strength}],
 * for clips whose effects are on: their own or the project's `effects`). */
export function useClipRenders(projectId, entries, look, cameraStyle = 'game', effects = 'off') {
  const jobs = useJobList()
  const [status, setStatus] = useState({})
  const [disk, setDisk] = useState(null)
  const [unlockedAvailable, setUnlockedAvailable] = useState(false)
  const [tick, setTick] = useState(0)
  const asked = JSON.stringify([projectId, look, cameraStyle, effects, entries.map((entry) =>
    [entry.id, clipSignature(entry, look, cameraStyle), entry.effects])])
  // Every render that has ended, by id: one more (renders end in any order,
  // several can run or wait at once) asks again.
  const ended = jobs.filter((job) => (job.kind === CLIP_RENDER_KIND || job.kind === FINAL_RENDER_KIND)
    && !ACTIVE.has(job.status)).map((job) => `${job.id}:${job.status}`).sort().join(',')

  useEffect(() => {
    if (!entries.length) {
      setStatus({})
      return undefined
    }
    const sigs = Object.fromEntries(entries.map((entry) => [entry.id, clipSignature(entry, look, cameraStyle)]))
    const controller = new AbortController()
    const timer = setTimeout(() => {
      api.post(`${CV}/clip-renders/status`, {
        timeline_id: projectId ?? null,
        timeline: { entries, look, camera_style: cameraStyle, effects },
      }, { signal: controller.signal }).then(({ clips, disk: used, unlocked_available: available }) => {
        setStatus(Object.fromEntries(Object.entries(clips).map(([id, info]) => [id, { ...info, sig: sigs[id] }])))
        setDisk(used)
        if (typeof available === 'boolean') setUnlockedAvailable(available)
      }).catch(() => {})
    }, 150)
    return () => { clearTimeout(timer); controller.abort() }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asked, ended, tick])

  const again = () => setTick((value) => value + 1)

  const states = useMemo(() => Object.fromEntries(entries.map((entry) =>
    [entry.id, clipRenderState(entry, status[entry.id], jobs, projectId, look, cameraStyle)])),
  [entries, status, jobs, projectId, look, cameraStyle])
  const freezeAt = useMemo(() => Object.fromEntries(Object.entries(status)
    .filter(([, info]) => Number.isInteger(info?.freeze_at)).map(([id, info]) => [id, info.freeze_at])),
  [status])
  const impacts = useMemo(() => Object.fromEntries(Object.entries(status)
    .filter(([, info]) => Array.isArray(info?.impacts)).map(([id, info]) => [id, info.impacts])),
  [status])
  return { states, disk, freezeAt, impacts, unlockedAvailable, refresh: again }
}
