import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { backendMediaUrl } from '../../shared/config/config'
import { cancelJob, refreshJob } from '../../shared/jobs/useJobs'
import { api } from '../../shared/transport/api'
import { appConfirm } from '../../shared/ui/appDialogs'
import AddComboDialog, { EMPTY_SEARCH } from './AddComboDialog'
import ClipBin from './ClipBin'
import ComboVideoPreview from './ComboVideoPreview'
import ExportPanel from './ExportPanel'
import ProjectLookModal from './ProjectLookModal'
import SongPicker from './SongPicker'
import TimelineView from './TimelineView'
import { formatBytes, realFootage, reusedCount, UNLOCKED } from './clipRenders'
import { EMPTY_LOOK } from './looks'
import {
  DEFAULT_MUSIC, cutAfterHit, duplicateClip, layoutTimeline, moveClip, newClip, trimClip, withEffects, withSpeed,
  withTransition,
} from './timeline'
import { useBeatSync } from './useBeatSync'
import { useMcpProjectChanged } from '../mcpComboVideo'
import { createPlayhead } from './playhead'
import { useCameraPaths } from './useCameraPaths'
import { useClipRenders } from './useClipRenders'
import './ComboVideoPage.css'

const CV = '/api/nucleome/combo-video'
const SESSION_KEY = 'nucleome.combovideo.session'

function emptyProject() {
  return { name: 'Untitled video', song_id: null,
    timeline: { entries: [], bin: [], music: DEFAULT_MUSIC, look: EMPTY_LOOK } }
}

function lastProject() {
  try { return JSON.parse(localStorage.getItem(SESSION_KEY))?.timeline_id } catch { return null }
}

function rememberProject(id) {
  try { localStorage.setItem(SESSION_KEY, JSON.stringify({ timeline_id: id })) } catch { /* optional */ }
}

export default function ComboVideoPage() {
  const [project, setProject] = useState(emptyProject)
  const [projects, setProjects] = useState([])
  const [songs, setSongs] = useState([])
  const [selected, setSelected] = useState(null)
  const [seek, setSeek] = useState({ frame: 0 })
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(true)
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState('')
  // The Add combo dialog keeps its filters and page while the editor is open.
  const [search, setSearch] = useState(EMPTY_SEARCH)
  const [searchOpen, setSearchOpen] = useState(false)
  const [lookOpen, setLookOpen] = useState(false)
  const { timeline, song_id: songId } = project
  const look = timeline.look || EMPTY_LOOK
  const cameraStyle = timeline.camera_style || 'game'
  const effects = timeline.effects || 'off'
  const { states: renders, disk, freezeAt, impacts, unlockedAvailable, refresh: refreshRenders } =
    useClipRenders(project.id, timeline.entries, look, cameraStyle, effects)
  const freezeKey = JSON.stringify([freezeAt, impacts])
  // Each path clip's camera table (the backend's, the one its real render plays) and the preview's playhead.
  const paths = useCameraPaths(timeline.entries)
  const playhead = useMemo(() => createPlayhead(), [])
  const layout = useMemo(() => layoutTimeline(timeline.entries, freezeAt, impacts, effects, paths),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [timeline.entries, freezeKey, effects, paths])
  // Sync hits to the beat: the warps a save would keep, shown as the clips change (beat_sync.py). The quick
  // export waits for the plan of the clips as they are when it starts, the one Render for real uses.
  const syncNow = useBeatSync(project, setProject)
  const exportLayout = useCallback(async () => (timeline.beat_sync && songId != null
    ? layoutTimeline(await syncNow(), freezeAt, impacts, effects, paths) : layout),
  [timeline.beat_sync, songId, syncNow, freezeAt, impacts, effects, paths, layout])
  const footageKey = JSON.stringify(realFootage(layout.entries, renders))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const footage = useMemo(() => JSON.parse(footageKey), [footageKey])
  const closeSearch = useCallback(() => setSearchOpen(false), [])

  useEffect(() => {
    let mounted = true
    Promise.allSettled([
      api.get(`${CV}/timelines`).then(({ timelines }) => { if (mounted) setProjects(timelines) }),
      api.get(`${CV}/songs`).then(({ songs }) => { if (mounted) setSongs(songs) }),
      lastProject() ? api.get(`${CV}/timelines/${lastProject()}`).then((saved) => {
        if (mounted) {
          setProject({ ...saved, name: saved.name || 'Untitled video' })
          setSelected(saved.timeline.entries[0]?.id ?? null)
        }
      }).catch((err) => {
        if (err.status === 404) rememberProject(null)
        else throw err
      }) : Promise.resolve(),
    ]).then((results) => {
      if (!mounted) return
      setBusy(false)
      const failure = results.find((result) => result.status === 'rejected')
      if (failure) setError(failure.reason.message)
    })
    return () => { mounted = false }
  }, [])

  // The user's AI changed a project over MCP (backend combo_video/mcp_tools.py): reload the one open here, or
  // ask first when it has unsaved changes of its own.
  useMcpProjectChanged(useCallback(async ({ timeline_id: id, version }) => {
    api.get(`${CV}/timelines`).then(({ timelines }) => setProjects(timelines)).catch(() => {})
    api.get(`${CV}/songs`).then(({ songs: listed }) => setSongs(listed)).catch(() => {})
    if (id !== project.id || version === project.version) return
    if (dirty && !await appConfirm('Your AI changed this project. Load its version and drop your unsaved changes?',
      { confirmText: 'Load' })) return
    try {
      const saved = await api.get(`${CV}/timelines/${id}`)
      setProject({ ...saved, name: saved.name || 'Untitled video' })
      setDirty(false)
    } catch (e) {
      setError(e.message)
    }
  }, [project.id, project.version, dirty]))

  function change(values) {
    setProject({ ...project, ...values })
    setDirty(true)
  }

  function edit(values) {
    change({ timeline: { ...timeline, ...values } })
  }

  async function open(id) {
    // The app's own dialog (window.confirm always answers no in the app).
    if (dirty && !await appConfirm('Discard unsaved changes?', { confirmText: 'Discard' })) return
    setBusy(true)
    setError('')
    try {
      const saved = id ? await api.get(`${CV}/timelines/${id}`) : emptyProject()
      setProject({ ...saved, name: saved.name || 'Untitled video' })
      setSelected(saved.timeline.entries[0]?.id ?? null)
      setSeek({ frame: 0 })
      setDirty(false)
      rememberProject(saved.id ?? null)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  /** Save the project, or `next` (the project with a change not yet in state). */
  async function save(next = null) {
    if (project.id && !dirty && !next) return project
    const target = next || project
    setBusy(true)
    setError('')
    try {
      const body = { name: target.name, song_id: target.song_id, timeline: target.timeline,
        base_version: project.version }
      const saved = project.id
        ? await api.put(`${CV}/timelines/${project.id}`, body)
        : await api.post(`${CV}/timelines`, body)
      setProject(saved)
      setProjects((rows) => [saved, ...rows.filter((row) => row.id !== saved.id)])
      setDirty(false)
      rememberProject(saved.id)
      return saved
    } catch (e) {
      setError(e.message)
      return null
    } finally {
      setBusy(false)
    }
  }

  async function upload(file) {
    setUploading(true)
    setError('')
    try {
      const form = new FormData()
      form.append('file', file)
      const { song } = await api.post(`${CV}/songs`, form)
      setSongs((previous) => [song, ...previous])
      setProject((current) => ({ ...current, song_id: song.id }))
      setDirty(true)
    } catch (e) {
      setError(e.message)
    } finally {
      setUploading(false)
    }
  }

  function seekTo(entries, id, edge = 'start_frame') {
    setSelected(id)
    const { entries: positioned } = layoutTimeline(entries)
    const entry = positioned.find((item) => item.id === id)
    // the Out edge is the clip's last frame in the video (after its freeze)
    setSeek({ frame: !entry ? 0 : edge === 'end_frame' ? entry.offset + entry.frames - 1 : entry.offset })
  }

  function selectClip(id, edge) {
    seekTo(timeline.entries, id, edge)
  }

  function placeClip(source) {
    const clip = newClip(source)
    const entries = [...timeline.entries, clip]
    edit({ entries })
    seekTo(entries, clip.id)
  }

  async function renderClip(id) {
    setError('')
    // Save first: the render is kept with the project at this trim and these
    // skins, and a reopened project must still name them.
    const owner = await save()
    if (!owner) return
    const clip = owner.timeline.entries.find((entry) => entry.id === id)
    try {
      const answer = await api.post(`${CV}/clip-renders`,
        { timeline_id: owner.id, clip, look, camera_style: cameraStyle })
      if (answer.job_id) await refreshJob(answer.job_id).catch(() => {})
      else refreshRenders()
    } catch (e) {
      setError(e.message)
    }
  }

  async function deleteRender(id) {
    const state = renders[id]
    const size = state?.bytes ? ` (${formatBytes(state.bytes)})` : ''
    if (!project.id || !await appConfirm(`Delete this clip's real render${size}? Render it again to get it back.`,
      { title: 'Delete render', confirmText: 'Delete render' })) return
    try {
      const key = state?.kind === 'rendered' ? state.key : ''
      const answer = await api.delete(`${CV}/timelines/${project.id}/clip-renders/${encodeURIComponent(id)}`,
        undefined, { query: key ? { key } : undefined })
      if (answer.shared) setError('Another clip uses the same footage, so it stays on disk.')
    } catch (e) {
      setError(e.message)
    } finally {
      refreshRenders()
    }
  }

  async function dismissRender(id) {
    if (!project.id) return
    try {
      await api.delete(`${CV}/timelines/${project.id}/clip-renders/${encodeURIComponent(id)}/failure`)
    } catch (e) {
      setError(e.message)
    } finally {
      refreshRenders()
    }
  }

  function setClip(id, change) {
    edit({ entries: timeline.entries.map((clip) => (clip.id === id ? change(clip) : clip)) })
  }

  /** End clips `after` replay frames after their last hit (the backend reads it from the replay, hits.py). Only
   * the newest request's answer is used, and only on clips whose replay and trim are still the ones it read. */
  const cutAsk = useRef(0)
  async function cutAfter(ids, after) {
    setError('')
    const targets = timeline.entries.filter((clip) => ids.includes(clip.id))
    if (!targets.length) return
    const ask = ++cutAsk.current
    const asked = Object.fromEntries(targets.map((clip) => [clip.id,
      `${clip.game_id}:${clip.start_frame}:${clip.end_frame}`]))
    try {
      const { clips: found } = await api.post(`${CV}/clip-hits`, { clips: targets })
      if (ask !== cutAsk.current) return
      const missed = []
      setProject((current) => ({ ...current, timeline: { ...current.timeline,
        entries: current.timeline.entries.map((clip) => {
          if (!ids.includes(clip.id)) return clip
          if (asked[clip.id] !== `${clip.game_id}:${clip.start_frame}:${clip.end_frame}`) return clip
          const lastHit = found?.[clip.id]?.last_hit
          if (!Number.isInteger(lastHit)) {
            missed.push(clip.name)
            return clip
          }
          return cutAfterHit(clip, lastHit, after)
        }) } }))
      setDirty(true)
      if (missed.length) setError(`No hit on the opponent to cut after in: ${missed.join(', ')}.`)
    } catch (e) {
      if (ask === cutAsk.current) setError(e.message)
    }
  }

  function setClipCamera(id, camera) {
    edit({ entries: timeline.entries.map((clip) => (clip.id === id ? { ...clip, camera } : clip)) })
  }

  function setClipLook(id, clipLook) {
    edit({ entries: timeline.entries.map((clip) => {
      if (clip.id !== id) return clip
      const { look: _old, ...rest } = clip
      return clipLook ? { ...rest, look: clipLook } : rest
    }) })
  }

  function trim(id, edge, value) {
    cutAsk.current += 1          // a last-hit lookup still on its way is older than this trim
    const current = timeline.entries.find((clip) => clip.id === id)
    const trimmed = trimClip(current, edge, value)
    const entries = timeline.entries.map((clip) => clip.id === id ? trimmed : clip)
    if (trimmed[edge] !== current[edge]) edit({ entries })
    seekTo(entries, id, edge)
  }

  return (
    <div className="cv-page">
      <fieldset disabled={busy || uploading} className="cv-workspace">
        <header className="cv-top">
          <div className="cv-heading">
            <h1>Combo Video</h1>
            <span className="cv-muted">{dirty ? 'Unsaved changes' : project.id ? 'Saved' : 'New project'}</span>
          </div>
          <div className="cv-projects">
            <input aria-label="Project name" value={project.name} maxLength={120}
                   onChange={(e) => change({ name: e.target.value })} />
            <select aria-label="Open project" value={project.id ?? ''}
                    onChange={(e) => open(e.target.value ? Number(e.target.value) : null)}>
              <option value="">{project.id ? 'New project' : 'Open project…'}</option>
              {projects.map((item) => <option key={item.id} value={item.id}>{item.name || 'Untitled video'}</option>)}
            </select>
            <button type="button" className="cv-button" onClick={() => open(null)}>New</button>
            <button type="button" className="cv-button cv-save" disabled={!project.name.trim() || (!dirty && !!project.id)}
                    onClick={() => save()}>Save project</button>
          </div>
          <ExportPanel layout={layout} prepareLayout={exportLayout} songId={songId} music={timeline.music}
                       name={project.name} onPrepareFinal={() => save()} footage={footage}
                       reused={reusedCount(timeline.entries, renders)}
                       onSaveLook={(next, style) => save({ ...project, timeline: {
                         ...timeline, look: next, camera_style: style ?? cameraStyle } })} />
        </header>
        {error && <p role="alert" className="cv-error">{error}</p>}
        <div className="cv-stage-grid">
          <ClipBin clips={timeline.bin}
                   onOpenSearch={() => setSearchOpen(true)}
                   onRemove={(id) => edit({ bin: timeline.bin.filter((clip) => clip.id !== id) })}
                   onPlace={placeClip} />
          <ComboVideoPreview layout={layout} music={timeline.music} seek={seek} footage={footage} playhead={playhead}
                             audioUrl={songId ? backendMediaUrl(`${CV}/songs/${songId}/audio`) : null} />
        </div>
        <TimelineView layout={layout} selected={selected} onSelect={selectClip} onTrim={trim}
          renders={renders} disk={disk} saved={!!project.id} projectLook={look} cameraStyle={cameraStyle}
          onRender={renderClip} onCancelRender={(job) => job && cancelJob(job.id).catch(() => {})}
          onDeleteRender={deleteRender} onDismissRender={dismissRender} onClipLook={setClipLook}
          onClipCamera={setClipCamera} playhead={playhead} onSeek={(frame) => setSeek({ frame })}
          projectEffects={effects}
          onProjectEffects={(value) => edit({ effects: value })}
          onSpeed={(id, speed) => setClip(id, (clip) => withSpeed(clip, speed))}
          unlockedAvailable={unlockedAvailable}
          onRecorder={(id, enabled) => setClip(id, ({ recorder: _recorder, ...clip }) =>
            enabled ? { ...clip, recorder: UNLOCKED } : clip)}
          onEffects={(id, value) => setClip(id, (clip) => withEffects(clip, value))}
          onCutAfterHit={(id, after) => cutAfter([id], after)}
          onCutAll={(after) => cutAfter(timeline.entries.map((clip) => clip.id), after)}
          onCutOff={(id) => setClip(id, ({ cut_after_hit: _cut, ...rest }) => rest)}
          onProjectSkins={() => setLookOpen(true)}
          onMove={(id, index) => {
            const entries = moveClip(timeline.entries, id, index)
            if (entries !== timeline.entries) edit({ entries })
            seekTo(entries, id)
          }}
          onTransition={(id, transition) => edit({ entries: timeline.entries.map(
            (clip) => clip.id === id ? withTransition(clip, transition) : clip) })}
          onDuplicate={(id) => {
            const index = timeline.entries.findIndex((clip) => clip.id === id)
            const entries = duplicateClip(timeline.entries, id)
            edit({ entries })
            seekTo(entries, entries[index + 1].id)
          }}
          onRemove={(id) => {
            const index = timeline.entries.findIndex((clip) => clip.id === id)
            const entries = timeline.entries.filter((clip) => clip.id !== id)
            edit({ entries })
            seekTo(entries, entries[Math.min(index, entries.length - 1)]?.id)
          }}
          music={<SongPicker songs={songs} songId={songId} music={timeline.music} uploading={uploading}
            beatSync={!!timeline.beat_sync} onBeatSync={(on) => edit({ beat_sync: on })}
            synced={timeline.entries.filter((clip) => clip.warp).length}
            onSelect={(song_id) => change({ song_id })} onUpload={upload}
            onMusic={(key, value, max) => edit({
              music: { ...timeline.music, [key]: Math.max(0, Math.min(max, Number(value))) },
            })} />} />
        {searchOpen && (
          <AddComboDialog search={search} onSearch={setSearch} onClose={closeSearch}
            onAddToBin={(clip) => edit({ bin: [...timeline.bin, newClip(clip)] })}
            onAddToTimeline={placeClip} />
        )}
        {lookOpen && (
          <ProjectLookModal entries={timeline.entries} look={look}
                            onLook={(next) => edit({ look: next })} onClose={() => setLookOpen(false)} />
        )}
      </fieldset>
    </div>
  )
}
