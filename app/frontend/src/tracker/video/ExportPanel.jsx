import { useCallback, useState } from 'react'
import { api } from '../../shared/transport/api'
import { playSound, playHoverSound } from '../../shared/audio/sounds'
import { mp4ExportSupported, renderLiteMp4 } from './mp4Export'
import FinalRenderModal from './FinalRenderModal'
import { muxClips } from './timeline'

const CV = '/api/nucleome/combo-video'

// Export row: the quick light MP4 (a WebCodecs render of the preview: Watch
// Lite drawings, and real footage for the clips rendered on their own), and
// the real-Dolphin final render beside it.
export default function ExportPanel({
  songId, layout, prepareLayout, music, name, footage, reused, onPrepareFinal, onSaveLook,
}) {
  const [lite, setLite] = useState(null) // null | {pct, phase} | {done, path} | {error}
  const [final, setFinal] = useState(null)

  const exportLite = useCallback(async () => {
    if (!layout.total || (lite && lite.pct != null)) return
    playSound('boop')
    setLite({ pct: 0, phase: 'encode' })
    try {
      // With Sync hits to the beat on, the plan for the clips as they are now (not a debounced one still on
      // its way), the same one Render for real saves.
      const exported = prepareLayout ? await prepareLayout() : layout
      const { blob, codecKind } = await renderLiteMp4({
        layout: exported,
        footage,
        onProgress: (p) => setLite(p),
      })
      setLite({ pct: 100, phase: 'mux' })
      const form = new FormData()
      form.append('video', blob, 'video.mp4')
      if (songId != null) form.append('song_id', String(songId))
      form.append('frames', String(exported.total))
      form.append('music', JSON.stringify(music))
      form.append('name', name)
      form.append('codec', codecKind)
      form.append('clips', JSON.stringify(muxClips(exported)))
      const data = await api.post(`${CV}/export/mux`, form)
      setLite({ done: true, path: data.path })
    } catch (e) {
      setLite({ error: e.message || 'mux failed' })
    }
  }, [layout, prepareLayout, footage, music, name, songId, lite])

  const reveal = useCallback(async (path) => {
    playSound('boop')
    try {
      await api.post(`${CV}/export/reveal`, { path })
    } catch { /* folder gone */ }
  }, [])

  const busy = lite && lite.pct != null && !lite.done
  const label = busy
    ? (lite.phase === 'mux' ? 'Adding music…'
      : lite.phase === 'finalize' ? 'Finishing…' : `Exporting… ${lite.pct}%`)
    : 'Quick export (light)'

  return (
    <div className="cv-export">
      {mp4ExportSupported() ? (
        <button className="cv-button" disabled={busy || !layout.total}
                onMouseEnter={playHoverSound} onClick={exportLite}
                title="Render the preview to an MP4 with the song mixed in (fast, in-app). Clips rendered on their own use their real footage.">
          {label}
        </button>
      ) : (
        <span className="cv-export-note">video export not supported on this system</span>
      )}
      <button className="cv-button cv-export-final" onMouseEnter={playHoverSound}
              disabled={!layout.total || !name.trim()}
              onClick={async () => {
                playSound('boop')
                const saved = await onPrepareFinal()
                if (saved) setFinal(saved)
              }}
              title="Record missing footage and assemble the final video">
        Render for real…
      </button>
      {final && (
        <FinalRenderModal project={final} reused={reused} onSaveLook={onSaveLook}
                          onClose={() => setFinal(null)} />
      )}
      {lite?.done && (
        <span className="cv-export-done">
          Saved ✓
          <button className="cv-export-reveal" onMouseEnter={playHoverSound}
                  onClick={() => reveal(lite.path)}>
            Reveal in folder
          </button>
        </span>
      )}
      {lite?.error && <span className="cv-export-err">{lite.error}</span>}
    </div>
  )
}
