/**
 * mcpLightExport.js - the window's side of a quick (light) Combo Video export the user's own AI asked for over MCP
 * (backend combo_video/mcp_light.py). Only the window can draw the light export (Watch Lite drawings, WebCodecs),
 * so the backend asks it (`mcp_combo_video_light` on the socket, heard by ../mcpComboVideo.js) and waits.
 *
 * The same steps as the editor's own Quick export (ExportPanel.jsx): draw the saved project, real footage for the
 * clips rendered at their current trim and skins, then `/export/mux` for the song and the transitions the window
 * does not draw. Along the way the window claims the export (one window draws it), reports progress, and hands
 * back the file or why it failed. A Cancel in the jobs list (or by the AI) answers `stop`, and the drawing stops.
 */
import { fetchPathTables } from './camera.js'
import { clipMedia } from './clipRenders.js'
import { layoutTimeline, muxClips } from './timeline.js'

const CV = '/api/nucleome/combo-video'
const PROGRESS_MS = 1000
const PHASES = new Set(['encode', 'mux', 'finalize'])
const STOPPED = 'stopped'

/** The clips that draw from real footage (rendered at their current trim, skins and camera, as in the editor),
 * the replay frame each freeze holds and the hits impact effects land on.
 * -> { footage, freezeAt: {id: frame}, impacts: {id: [{frame, strength}]} } */
async function footageFor(api, project) {
  const { entries, look, camera_style: cameraStyle, effects } = project.timeline
  try {
    const { clips } = await api.post(`${CV}/clip-renders/status`, {
      timeline_id: project.id, timeline: { entries, look, camera_style: cameraStyle, effects },
    })
    const footage = {}, freezeAt = {}, impacts = {}
    for (const entry of entries) {
      const { id } = entry
      const info = clips?.[id]
      if (info?.state === 'rendered' && info.url) footage[id] = clipMedia(entry, info.url, info.recorder)
      if (Number.isInteger(info?.freeze_at)) freezeAt[id] = info.freeze_at
      if (Array.isArray(info?.impacts)) impacts[id] = info.impacts
    }
    return { footage, freezeAt, impacts }
  } catch {
    return { footage: {}, freezeAt: {}, impacts: {} }  // drawings only, a freeze holding its clip's last frame
  }
}

/** Draw, mux and hand back one export. -> 'done' | 'taken' | 'stopped' | 'failed'. `deps` replace the app's
 * transport and encoder in tests. */
export async function runLightExport({ job_id: jobId, timeline_id: timelineId }, deps = {}) {
  const api = deps.api || (await import('../../shared/transport/api.js')).api
  const render = deps.render || (await import('./mp4Export.js')).renderLiteMp4
  const report = (body) => api.post(`${CV}/mcp-light/${encodeURIComponent(jobId)}`, body)
  try {
    await report({ state: 'claim' })
  } catch {
    return 'taken'  // another window has it, or it already ended
  }
  let stopped = false
  const listen = (answer) => { if (answer?.stop) stopped = true }
  try {
    const project = await api.get(`${CV}/timelines/${timelineId}`)
    const { footage, freezeAt, impacts } = await footageFor(api, project)
    const paths = await fetchPathTables(api, project.timeline.entries)      // a path clip's camera, as in the editor
    const layout = layoutTimeline(project.timeline.entries, freezeAt, impacts, project.timeline.effects, paths)
    if (!layout.total) throw new Error('The project has no clips.')
    let last = 0
    const { blob, codecKind } = await render({
      layout, footage,
      onProgress: (p) => {
        if (stopped) throw new Error(STOPPED)
        const now = Date.now()
        if (typeof p?.pct !== 'number' || now - last < PROGRESS_MS) return
        last = now
        report({ state: 'progress', pct: Math.max(0, Math.min(100, p.pct)),
          phase: PHASES.has(p.phase) ? p.phase : 'encode' })
          .then(listen).catch((e) => listen(e?.data))
      },
    })
    if (stopped) return STOPPED
    listen(await report({ state: 'progress', pct: 100, phase: 'mux' }))
    if (stopped) return STOPPED
    const form = new FormData()
    form.append('video', blob, 'video.mp4')
    if (project.song_id != null) form.append('song_id', String(project.song_id))
    form.append('frames', String(layout.total))
    form.append('music', JSON.stringify(project.timeline.music))
    form.append('name', project.name || 'Combo video')
    form.append('codec', codecKind)
    form.append('clips', JSON.stringify(muxClips(layout)))
    const data = await api.post(`${CV}/export/mux`, form)
    await report({ state: 'done', path: data.path })
    return 'done'
  } catch (e) {
    if (stopped || e?.data?.stop) return STOPPED
    await report({ state: 'error', error: e?.message || String(e) }).catch(() => {})
    return 'failed'
  }
}
