/**
 * mcpComboVideo.js - what the window does for Combo Video when the user's own AI works on it over MCP (backend
 * tracker/video/combo_video/mcp_tools.py and mcp_light.py):
 *
 * - `useMcpComboVideoRenders` (App.jsx, whatever page is open): a quick export the AI asked for is drawn here, by
 *   video/mcpLightExport.js, loaded only when one is asked for and only where Combo Video is in the build.
 * - `useMcpProjectChanged` (the editor): the AI saved a project, so the editor reloads it.
 */
import { useEffect } from 'react'
import { COMBO_VIDEO_ENABLED } from '../shared/config/features'
import { subscribe as subscribeSocket } from '../shared/transport/socket'

export const LIGHT_EVENT = 'mcp_combo_video_light'
export const CHANGED_EVENT = 'mcp_combo_video_changed'

// Through a glob, like the page itself (NucleomeApp.jsx): a build without Combo Video has nothing to load.
const loadRunner = COMBO_VIDEO_ENABLED ? Object.values(import.meta.glob('./video/mcpLightExport.js'))[0] : null
const asked = new Set()

export function useMcpComboVideoRenders(subscribe = subscribeSocket, load = loadRunner) {
  useEffect(() => {
    if (!load) return undefined
    return subscribe({
      [LIGHT_EVENT]: (payload) => {
        if (!payload?.job_id || asked.has(payload.job_id)) return
        asked.add(payload.job_id)
        load().then((runner) => runner.runLightExport(payload)).catch(() => {})
      },
    })
  }, [subscribe, load])
}

export function useMcpProjectChanged(onChanged, subscribe = subscribeSocket) {
  useEffect(() => subscribe({ [CHANGED_EVENT]: (payload) => onChanged(payload || {}) }), [onChanged, subscribe])
}
