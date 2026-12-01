import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../shared/transport/api'

const AUDIO_PATH = '/api/play/audio'
const VOLUME_SETTLE_MS = 200
const SAVE_RETRY_MS = 150

async function saveAudio(changes) {
  try {
    return await api.patch(AUDIO_PATH, changes)
  } catch (err) {
    if (err.status !== 409) throw err
    await new Promise(resolve => setTimeout(resolve, SAVE_RETRY_MS))
    return api.patch(AUDIO_PATH, changes)
  }
}

export function usePlayHeaderAudio(visible) {
  const [audio, setAudio] = useState(null)
  const [readError, setReadError] = useState('')
  const [writeMessage, setWriteMessage] = useState('')
  const active = useRef(false)
  const revision = useRef(0)
  const queue = useRef(Promise.resolve())
  const pendingWrites = useRef(0)
  const draft = useRef(null)
  const timer = useRef(null)
  const dragging = useRef(false)
  const refreshPending = useRef(false)

  const refreshIfIdle = useCallback(async () => {
    if (!active.current || !refreshPending.current || dragging.current ||
        draft.current !== null || pendingWrites.current) return
    refreshPending.current = false
    const version = ++revision.current
    try {
      const saved = await api.get(AUDIO_PATH)
      if (!active.current || version !== revision.current) return
      if (dragging.current) {
        refreshPending.current = true
        return
      }
      setAudio(saved)
      setReadError('')
    } catch (err) {
      if (active.current && version === revision.current) {
        setReadError(err.message || 'Could not read game audio.')
      }
    }
  }, [])

  const write = useCallback((changes) => {
    const version = ++revision.current
    pendingWrites.current++
    // Writes stay ordered even if the player changes modes or a save needs a retry.
    queue.current = queue.current.then(async () => {
      try {
        const saved = await saveAudio(changes)
        setWriteMessage(saved.warning || '')
        if (active.current && version === revision.current) {
          setAudio(saved)
          setReadError('')
        }
      } catch (err) {
        if (active.current) setWriteMessage(err.message || 'Could not save game audio.')
        refreshPending.current = true
      } finally {
        pendingWrites.current--
        refreshIfIdle()
      }
    })
  }, [refreshIfIdle])

  const commitVolume = useCallback(() => {
    clearTimeout(timer.current)
    if (draft.current === null) return
    write({ volume: draft.current })
    draft.current = null
  }, [write])

  useEffect(() => {
    if (!visible) return
    active.current = true
    const refresh = () => {
      refreshPending.current = true
      refreshIfIdle()
    }
    refresh()
    window.addEventListener('focus', refresh)
    return () => {
      active.current = false
      revision.current++
      dragging.current = false
      window.removeEventListener('focus', refresh)
      commitVolume()
    }
  }, [visible, commitVolume, refreshIfIdle])

  function changeVolume(value) {
    revision.current++
    setWriteMessage('')
    setAudio(previous => ({ ...previous, volume: value }))
    draft.current = value
    clearTimeout(timer.current)
    timer.current = setTimeout(commitVolume, VOLUME_SETTLE_MS)
  }

  function endVolumeDrag() {
    dragging.current = false
    commitVolume()
    refreshIfIdle()
  }

  function toggleMusic() {
    const music_muted = audio.music_muted ? 0 : 1
    setWriteMessage('')
    setAudio(previous => ({ ...previous, music_muted }))
    commitVolume()
    write({ music_muted })
  }

  return { audio, message: writeMessage || readError, changeVolume, toggleMusic,
    beginVolumeDrag: () => { dragging.current = true }, endVolumeDrag }
}
