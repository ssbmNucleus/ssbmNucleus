import { useEffect, useRef, useState } from 'react'
import { api } from '../../shared/transport/api'

const SONG_ACCEPT = '.mp3,.wav,.ogg,.m4a,.flac'
const CV = '/api/nucleome/combo-video'

export default function SongPicker({
  songs, songId, music, onUpload, onSelect, onMusic, uploading, beatSync = false, onBeatSync, synced = 0,
}) {
  const file = useRef(null)
  // The song's tempo (its beats are found once when it is added: combo_video/beats.py).
  const [beats, setBeats] = useState(null)
  useEffect(() => {
    let mounted = true
    setBeats(null)
    if (songId != null) {
      api.get(`${CV}/songs/${songId}/beats`).then((answer) => { if (mounted) setBeats(answer) })
        .catch(() => { if (mounted) setBeats({ error: true }) })
    }
    return () => { mounted = false }
  }, [songId])
  return (
    <div className="cv-music">
      <label className="cv-song-select">Song
        <select value={songId ?? ''} onChange={(e) => onSelect(e.target.value ? Number(e.target.value) : null)}>
          <option value="">No song</option>
          {songs.map((song) => <option key={song.id} value={song.id}>{song.name}</option>)}
        </select>
      </label>
      <button type="button" className="cv-button" disabled={uploading} onClick={() => file.current.click()}>
        {uploading ? 'Adding…' : 'Add song…'}
      </button>
      <input ref={file} type="file" accept={SONG_ACCEPT} hidden aria-label="Choose song file"
             onChange={(e) => {
               if (e.target.files[0]) onUpload(e.target.files[0])
               e.target.value = ''
             }} />
      <label title="Skip this many seconds at the beginning of the song">Song offset (s)
        <input type="number" min="0" max="604800" step="0.001" disabled={!songId}
               value={music.offset} onChange={(e) => onMusic('offset', e.target.value, 604800)} />
      </label>
      <label>Volume (%)
        <input type="number" min="0" max="100" step="1" disabled={!songId}
               value={music.volume} onChange={(e) => onMusic('volume', e.target.value, 100)} />
      </label>
      <label title="Fade the song out over the last seconds of the video">Fade out (s)
        <input type="number" min="0" max="604800" step="0.001" disabled={!songId}
               value={music.fade_out} onChange={(e) => onMusic('fade_out', e.target.value, 604800)} />
      </label>
      <label className="cv-beat-sync"
             title="Nudge each clip's speed between its hits (0.85× to 1.15×) so its hits land on the song's beats">
        <input type="checkbox" checked={beatSync} disabled={!songId || beats?.error}
               onChange={(e) => onBeatSync(e.target.checked)} />
        Sync hits to the beat
        {beats?.tempo ? <small> · {Math.round(beats.tempo)} BPM</small> : null}
        {beatSync && songId ? <small> · {synced} clip{synced === 1 ? '' : 's'} nudged</small> : null}
        {beats?.error ? <small> · beats not found</small> : null}
      </label>
    </div>
  )
}
