import { useEffect, useState } from 'react'
import { api } from '../../shared/transport/api'
import { cancelJob, refreshJob, useJobList } from '../../shared/jobs/useJobs'
import { finalRenderView } from './finalRenderJob'
import { playSound, playHoverSound } from '../../shared/audio/sounds'
import LookRows from '../lib/LookRows'
import { UNLOCKED } from './clipRenders'
import { EMPTY_LOOK, setProjectPick } from './looks'
import { CAMERA_STYLES, cameraStyle, effectiveCamera } from './camera'
import { clipSpeed } from './timeline'
import '../lib/ModsModal.css'

const CV = '/api/nucleome/combo-video'

// Real-footage final render: the project's default skins (the playlist
// watch's pickers; a clip can override them on the timeline), then the
// backend records missing clips and assembles them under the song.
// The render is a job (core/jobs.py): the popup
// shows the newest one in the window's job store, so reopening it while a
// render runs picks that render up. `onSaveLook(look, cameraStyle)` saves the project with
// these defaults and answers the saved project (or null).
export default function FinalRenderModal({ project, reused = 0, onSaveLook, onClose }) {
  const [options, setOptions] = useState(null)
  const [look, setLook] = useState(project.timeline.look || EMPTY_LOOK)
  // The camera of every clip that sets none of its own (camera.js styles).
  const savedStyle = cameraStyle(project.timeline.camera_style)
  const [style, setStyle] = useState(savedStyle)
  const styleHint = CAMERA_STYLES.find((m) => m.value === style)?.hint
  const ownCamera = project.timeline.entries.filter((e) => e.camera && !Array.isArray(e.camera)).length
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState(null)
  const [jobId, setJobId] = useState(null)
  const { job, busy, done, failed } = finalRenderView(useJobList(), starting, jobId)

  const clips = project.timeline.entries.map((e) => ({
    game_id: e.game_id,
    start_frame: e.start_frame,
    end_frame: e.end_frame,
  }))

  useEffect(() => {
    api.post('/api/nucleome/watch-mods/playlist-options', { clips })
      .then(setOptions)
      .catch(() => setError('Backend unavailable'))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project])

  const start = async () => {
    playSound('start')
    setError(null)
    setStarting(true)
    try {
      const saved = await onSaveLook(look, style)
      if (!saved) throw new Error('Save the project before rendering.')
      const data = await api.post(`${CV}/export/start`, {
        timeline_id: saved.id,
        version: saved.version,
      })
      if (data?.job_id) {
        await refreshJob(data.job_id).catch(() => {})
        setJobId(data.job_id)
      }
    } catch (e) {
      setError(e.message || 'start failed')
    } finally {
      setStarting(false)
    }
  }

  const cancel = () => {
    playSound('boop')
    if (job?.id) cancelJob(job.id).catch(() => {})
  }

  const reveal = (path) => {
    api.post(`${CV}/export/reveal`, { path }).catch(() => {})
  }

  const nClips = clips.length
  const toRecord = Math.max(0, nClips - reused)
  const usesUnlocked = project.timeline.entries.some((entry) => entry.recorder === UNLOCKED
    && clipSpeed(entry) < 1 && !effectiveCamera(entry.camera, style))
  const dolphinReady = options?.playback_ready && options?.vanilla_iso
  return (
    <div className="watchmods-overlay" onClick={busy ? undefined : onClose}>
      <div className="watchmods-modal" role="dialog" aria-modal="true" aria-label="Render for real"
           onClick={(e) => e.stopPropagation()}>
        <div className="watchmods-head">
          <h3>Render for real</h3>
          <button className="watchmods-close" onMouseEnter={playHoverSound}
                  onClick={onClose}>×</button>
        </div>

        {!options && !error && <p className="watchmods-loading">Loading…</p>}
        {error && <p className="watchmods-warn">{error}</p>}

        {options && !busy && !done && (
          <>
            <p className="watchmods-playlist-note">
              {reused
                ? `Records ${toRecord} of ${nClips} clips and reuses ${reused}.`
                : `Records ${nClips} clips.`}{' '}
              These are the project&apos;s skins; a clip can set its own on the timeline.
            </p>
            <label className="watchmods-playlist-note cv-camera-style">
              Camera style{' '}
              <select aria-label="Camera style" value={style} onChange={(e) => setStyle(e.target.value)}>
                {CAMERA_STYLES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
              </select>
            </label>
            <p className="watchmods-playlist-note">
              {style === 'game'
                ? 'Clips without a camera of their own use the game’s camera.'
                : `${styleHint} It applies to every clip without a camera of its own${ownCamera ? ` (${ownCamera} of ${nClips} set their own)` : ''}. Each such clip records in a Dolphin run of its own, which plays its replay from the start: clips late in long games take longer.`}
              {style !== savedStyle && reused ? ' Changing it records those clips again.' : ''}
            </p>
            <LookRows
              characters={options.characters}
              stages={options.stages}
              value={(kind, id) => (kind === 'stage' ? look.stages : look.characters)[id] || ''}
              onChange={(kind, id, v) => setLook((prev) => setProjectPick(prev, kind, id, v))}
            />

            {!options.playback_ready && (
              <p className="watchmods-warn">Slippi playback Dolphin not found.</p>
            )}
            {!options.vanilla_iso && (
              <p className="watchmods-warn">No vanilla ISO found in your Slippi Launcher settings.</p>
            )}
            {usesUnlocked && !dolphinReady && (
              <p className="watchmods-warn">Clips that need Dolphin, including fallbacks, require Slippi playback setup.</p>
            )}
            {failed && <p className="watchmods-warn">{failed}</p>}

            <div className="watchmods-actions">
              <button className="watchmods-start" onMouseEnter={playHoverSound}
                      onClick={start}
                      disabled={(!dolphinReady && !usesUnlocked) || nClips === 0}>
                🎬 Render final video
              </button>
            </div>
          </>
        )}

        {busy && (
          <div className="watchmods-progress">
            <div className="watchmods-spinner" />
            <p className="watchmods-detail">
              {job?.detail || 'Starting…'}
              {job?.params?.clip_total
                ? ` — clip ${job.extra?.clip_done ?? 0}/${job.params.clip_total}` : ''}
            </p>
            <button className="watchmods-link" onMouseEnter={playHoverSound}
                    onClick={cancel}>Cancel</button>
          </div>
        )}

        {done && (
          <div className="watchmods-progress">
            <p className="watchmods-saved">
              Final render saved.{' '}
              <button className="watchmods-link" onClick={() => reveal(job.result?.output)}>
                Show in folder
              </button>
            </p>
            <button className="watchmods-start" onMouseEnter={playHoverSound}
                    onClick={onClose}>Done</button>
          </div>
        )}
      </div>
    </div>
  )
}
