/**
 * footage.js — real clip renders as frames for the preview canvas and the
 * light export. One muted <video> per render URL; frame k of a clip shows at
 * (k + 0.5) / 60 s, which the cut (no B-frames, short GOP) makes cheap to seek.
 */
import { backendMediaUrl } from '../../shared/config/config'
import { FPS } from './timeline'

export const frameTime = (local) => (local + 0.5) / FPS

export function createFootage() {
  const videos = new Map()

  function video(url) {
    let element = videos.get(url)
    if (!element) {
      element = document.createElement('video')
      // CORS keeps the canvas readable, so the light export can encode it.
      element.crossOrigin = 'anonymous'
      element.muted = true
      element.playsInline = true
      element.preload = 'auto'
      element.src = backendMediaUrl(url)
      videos.set(url, element)
    }
    return element
  }

  /** Keep the preview's video at the playhead (`local`: the footage frame the
   * clip shows now, at `rate` footage frames a video frame: its speed); true
   * once it shows that frame. */
  function follow(url, local, playing, rate = 1) {
    const element = video(url)
    for (const [other, el] of videos) if (other !== url && !el.paused) el.pause()
    const target = frameTime(local)
    if (playing) {
      if (Math.abs(element.playbackRate - rate) > 1e-6) element.playbackRate = rate
      if (element.paused) element.play().catch(() => {})
      if (!element.seeking && Math.abs(element.currentTime - target) > 0.12) element.currentTime = target
    } else {
      if (!element.paused) element.pause()
      if (!element.seeking && Math.abs(element.currentTime - target) > 0.5 / FPS) element.currentTime = target
    }
    return element.readyState >= 2 && !element.seeking
  }

  /** The video showing exactly footage frame `local` of this render (the export). */
  async function seek(url, local) {
    const element = video(url)
    const target = frameTime(local)
    if (element.readyState >= 2 && !element.seeking && Math.abs(element.currentTime - target) < 0.25 / FPS) {
      return element
    }
    await new Promise((resolve, reject) => {
      const done = () => { cleanup(); resolve() }
      const fail = () => { cleanup(); reject(new Error('Clip footage could not be read')) }
      const cleanup = () => {
        element.removeEventListener('seeked', done)
        element.removeEventListener('error', fail)
      }
      element.addEventListener('seeked', done)
      element.addEventListener('error', fail)
      element.currentTime = target
    })
    return element
  }

  function pauseAll() {
    for (const element of videos.values()) element.pause()
  }

  function dispose() {
    for (const element of videos.values()) {
      element.pause()
      element.removeAttribute('src')
      element.load()
    }
    videos.clear()
  }

  return { video, follow, seek, pauseAll, dispose }
}
