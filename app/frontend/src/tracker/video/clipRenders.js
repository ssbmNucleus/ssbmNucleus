/**
 * clipRenders.js — what each timeline clip's real render looks like to the editor.
 *
 * The backend (combo_video/clip_cache.py) answers, for the editor's current
 * clips, whether each has real footage for its current trim and skins
 * (`rendered`), a last render that failed (`failed`, kept until the clip
 * renders or the failure is dismissed), footage from before a change
 * (`stale`, with what `changed`), none (`light`) or no replay (`missing`).
 * Render jobs
 * (`combo_video_clip_render`, core/jobs.py) say what is running or queued.
 * These pure functions merge the two into one badge per clip, and decide which
 * clips the preview and the light export draw from real footage.
 */
import { ACTIVE } from '../../shared/jobs/jobStore.js'
import { cameraStyle, effectiveCamera } from './camera.js'
import { clipSpeed } from './timeline.js'

export const CLIP_RENDER_KIND = 'combo_video_clip_render'
export const UNLOCKED = 'unlocked'

const timing = (entry) => JSON.stringify([clipSpeed(entry), entry.warp || []])

/** What the status of a clip was computed from: a status for another trim,
 * look or camera (its own, or the project's style) is not used until the next
 * one arrives. */
export function clipSignature(entry, projectLook, style = 'game') {
  const slow = clipSpeed(entry) < 1
  return JSON.stringify([entry.game_id, entry.start_frame, entry.end_frame,
    entry.look || {}, projectLook || {}, effectiveCamera(entry.camera, cameraStyle(style)),
    slow, entry.recorder === UNLOCKED && slow ? timing(entry) : null])
}

export function slowMotionControl(entry, available, state) {
  const checked = entry.recorder === UNLOCKED
  if (clipSpeed(entry) >= 1 || (!available && !checked)) return null
  const reason = state?.unlockedBlock !== undefined ? state.unlockedBlock
    : state?.kind === 'missing' ? state.reason : 'Checking recording options…'
  return { checked, reason }
}

function clipJobs(jobs, projectId, clipId) {
  return jobs.filter((job) => job.kind === CLIP_RENDER_KIND
    && job.params?.timeline_id === projectId && job.params?.clip_id === clipId)
}

/**
 * One clip's badge: { kind, pct?, reason?, bytes?, url?, changed? } where kind is
 * rendering | queued | rendered | stale | failed | light | missing | checking.
 * `status` is the backend's answer for this clip with the `sig` it was asked
 * for; `jobs` the window's job records (newest first).
 */
export function clipRenderState(entry, status, jobs, projectId, projectLook, style = 'game') {
  const current = status?.sig === clipSignature(entry, projectLook, style)
  const recording = current && Object.hasOwn(status, 'unlocked_block') ? { unlockedBlock: status.unlocked_block } : {}
  const mine = projectId == null ? [] : clipJobs(jobs, projectId, entry.id)
  const running = mine.find((job) => ACTIVE.has(job.status))
  if (running) {
    if (running.extra?.queued) return { kind: 'queued', job: running, ...recording }
    return { kind: 'rendering', job: running, ...recording,
      pct: typeof running.progress === 'number' ? Math.round(running.progress * 100) : 0 }
  }
  if (!current) return { kind: 'checking' }
  if (status.state === 'missing') return { kind: 'missing', reason: 'The replay is no longer in Tracker.' }
  if (status.state === 'rendered') {
    return { kind: 'rendered', bytes: status.bytes, url: status.url, key: status.key, ...recording,
      ...(status.recorder ? { recorder: status.recorder } : {}), ...(status.fallback ? { fallback: status.fallback } : {}) }
  }
  if (status.state === 'failed') {
    const reason = status.error || 'The render failed.'
    return { kind: 'failed', ...recording, reason: status.failed_here === false
      ? `${reason} (That render used another trim or other skins.)` : reason,
    ...(status.url ? { bytes: status.bytes, url: status.url } : {}) }
  }
  if (status.state === 'stale') {
    return { kind: 'stale', bytes: status.bytes, url: status.url, changed: status.changed || [], ...recording }
  }
  return { kind: 'light', ...recording }
}

export function clipMedia(entry, url, recorder) {
  return recorder === UNLOCKED ? { url, timing: timing(entry) } : url
}

/** Unlocked footage already plays at the edit's speed. An export may have
 * just recalculated the beat nudges, invalidating that recording. */
export function clipFootage(entry, media) {
  if (typeof media === 'string') return { url: media, atSpeed: false }
  return media && media.timing === timing(entry) ? { url: media.url, atSpeed: true } : {}
}

/** The clips the preview and the light export draw from real footage: only
 * footage for the clip's current trim and skins. A stale render is not used. */
export function realFootage(entries, states) {
  const out = {}
  for (const entry of entries) {
    const state = states[entry.id]
    if (state?.kind === 'rendered' && state.url) out[entry.id] = clipMedia(entry, state.url, state.recorder)
  }
  return out
}

/** How many clips Render for real will reuse instead of recording again. */
export function reusedCount(entries, states) {
  return entries.filter((entry) => states[entry.id]?.kind === 'rendered' && !states[entry.id].fallback).length
}

const CHANGE_WORDS = {
  trim: 'trim', skins: 'skins', 'stage skin': 'stage skin', replay: 'replay file',
  camera: 'camera', options: 'options', renderer: 'renderer',
}

export function staleReason(changed = []) {
  const words = changed.map((change) => CHANGE_WORDS[change] || change)
  if (!words.length) return 'Changed since it was rendered.'
  const list = words.length > 1 ? `${words.slice(0, -1).join(', ')} and ${words.at(-1)}` : words[0]
  return `The ${list} changed since it was rendered.`
}

export function formatBytes(bytes) {
  if (!bytes) return '0 MB'
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  if (bytes < 1024 ** 3) return `${(bytes / 1024 / 1024).toFixed(bytes < 10 * 1024 * 1024 ? 1 : 0)} MB`
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`
}

/** The short label on a timeline clip. */
export function badgeLabel(state) {
  switch (state.kind) {
    case 'rendering': return `Rendering ${state.pct}%`
    case 'queued': return 'Queued'
    case 'rendered': return state.fallback ? 'Dolphin fallback' : 'Rendered'
    case 'stale': return 'Stale'
    case 'failed': return 'Failed'
    case 'missing': return 'Missing'
    case 'checking': return '…'
    default: return 'Light'
  }
}
