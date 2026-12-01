import { usePlayHeaderAudio } from './usePlayHeaderAudio'
import './PlayHeaderAudio.css'

export default function PlayHeaderAudio({ visible }) {
  const { audio, message, changeVolume, toggleMusic, beginVolumeDrag, endVolumeDrag } = usePlayHeaderAudio(visible)

  if (!visible) return null

  return (
    <div className="play-header-audio" role="group" aria-label="Game audio">
      <label className="play-header-volume">
        Volume
        <input type="range" min="0" max="100" value={audio?.volume ?? 0} disabled={!audio}
          aria-valuetext={audio ? `${audio.volume}%` : undefined}
          onChange={event => changeVolume(event.currentTarget.valueAsNumber)}
          onPointerDown={event => {
            if (event.button !== 0 || !event.isPrimary) return
            event.currentTarget.setPointerCapture(event.pointerId)
            beginVolumeDrag()
          }}
          onLostPointerCapture={endVolumeDrag} />
        <span aria-hidden="true">{audio ? `${audio.volume}%` : '—'}</span>
      </label>
      <button type="button" className="play-header-music" role="switch" disabled={!audio}
        aria-label="Music" aria-description={audio ? `Music level ${audio.music}%` : undefined}
        aria-checked={audio?.music_muted === 0} onClick={toggleMusic}>
        Music{audio && ` ${audio.music}%`} <span aria-hidden="true" />
      </button>
      {message && <span className="play-header-audio-error" role="status">{message}</span>}
    </div>
  )
}
