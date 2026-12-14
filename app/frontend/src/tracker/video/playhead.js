import { useSyncExternalStore } from 'react'

/**
 * The preview's playhead for the few controls that follow it every frame (a
 * camera path's keyframe strip) without redrawing the whole editor: `frame` is
 * the video frame, `view` the light preview's own camera there ({cx, cy, sc};
 * null on real footage or before a frame is drawn).
 */
export function createPlayhead() {
  let value = { frame: 0, view: null }
  const listeners = new Set()
  return {
    get: () => value,
    set(frame, view = null) {
      if (frame === value.frame && view === value.view) return
      value = { frame, view }
      for (const listener of listeners) listener()
    },
    subscribe(listener) {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
  }
}

const IDLE = { get: () => ({ frame: 0, view: null }), subscribe: () => () => {} }

export function usePlayhead(playhead) {
  const source = playhead || IDLE
  return useSyncExternalStore(source.subscribe, source.get)
}
