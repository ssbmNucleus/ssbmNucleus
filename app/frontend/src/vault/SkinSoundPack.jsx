import { useEffect, useRef, useState } from 'react'
import { api } from '../shared/transport/api'
import { getMasterVolume } from '../shared/audio/sounds'
import './SkinSoundPack.css'

const endpoint = '/storage/costumes/sound-pack'
const speaker = (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M3 9h4l5-4v14l-5-4H3zM16 8a6 6 0 0 1 0 8M19 5a10 10 0 0 1 0 14" />
  </svg>
)

export default function SkinSoundPack({ skin, ActionButton, disabled }) {
  const query = { character: skin.character, skinId: skin.id }
  const [status, setStatus] = useState(null)
  const [packs, setPacks] = useState([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [playing, setPlaying] = useState('')
  const [filter, setFilter] = useState('')
  const dialog = useRef(null)
  const input = useRef(null)
  const audio = useRef(null)
  const pack = status?.pack

  function stop() {
    audio.current?.pause()
    if (audio.current?.src) URL.revokeObjectURL(audio.current.src)
    audio.current = null
    setPlaying('')
  }

  useEffect(() => {
    const request = new AbortController()
    api.get(endpoint, { query, signal: request.signal }).then(setStatus).catch(err => {
      if (err.name !== 'AbortError' && err.status !== 404) {
        setStatus({})
        setError(err.message)
      }
    })
    return () => { request.abort(); stop() }
  }, [skin.character, skin.id])

  async function open() {
    setFilter('')
    dialog.current.showModal()
    const path = '/storage/characters/' + encodeURIComponent(skin.character) + '/sound-packs'
    try { setPacks((await api.get(path)).packs) } catch (err) { setError(err.message) }
  }

  async function change(file, id) {
    stop()
    setBusy(true)
    setError('')
    try {
      const body = new FormData()
      if (file) body.append('file', file)
      if (id) body.append('pack', id)
      setStatus(file || id ? await api.post(endpoint, body, { query }) : await api.delete(endpoint, null, { query }))
      setFilter('')
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }

  async function play(clip, source) {
    const key = source + clip
    stop()
    if (playing === key) return
    setError('')
    const player = new Audio()
    player.volume = getMasterVolume()
    audio.current = player
    setPlaying(key)
    try {
      const blob = await api.blob(endpoint, { query: { ...query, source, clip } })
      if (audio.current !== player) return
      player.src = URL.createObjectURL(blob)
      player.onended = () => { if (audio.current === player) stop() }
      await player.play()
    } catch (err) {
      if (audio.current === player) { stop(); setError(err.message) }
    }
  }

  if (!status) return null
  const term = filter.trim().toLowerCase()
  const clips = pack?.clips.filter(clip =>
    [clip.id, clip.name, clip.sample, clip.group, ...clip.scripts].some(value => String(value).toLowerCase().includes(term))
  )
  return (
    <>
      <ActionButton icon={speaker} label={pack ? 'Sound pack ✓' : 'Sound pack'} onClick={open}
        title={pack?.name || 'Add a sound pack to this skin'} disabled={disabled || busy} />
      <dialog ref={dialog} className="skin-sound" aria-label="Sound pack" onClose={stop}>
        <div className="skin-sound-row">
          <h2>Sound pack</h2>
          <button onClick={() => dialog.current.close()}>Done</button>
        </div>
        <p>{skin.character} · {skin.color}</p>
        <div className="skin-sound-card">
          <strong aria-live="polite">{pack?.name || 'No sound pack attached'}</strong>
          <p>{pack ? pack.warning || `${pack.language} · ${pack.clips.length} sounds` : `Choose ${status.bank || 'a fighter .ssm'} or a ZIP with one .ssm. Up to 640 KiB of samples.`}</p>
          <div className="skin-sound-row">
            <input ref={input} hidden type="file" accept=".ssm,.zip" onChange={event => {
              const file = event.target.files[0]
              event.target.value = ''
              if (file) change(file)
            }} />
            <button className="skin-sound-primary" disabled={busy} onClick={() => input.current.click()}>
              {pack ? 'Replace' : 'Add from file'}
            </button>
            {packs.length > 0 && <select aria-label="Use a Vault pack" value="" disabled={busy}
              onChange={event => change(null, event.target.value)}>
              <option value="" disabled>Use a Vault pack</option>
              {packs.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>}
            {pack && <button disabled={busy} onClick={() => change()}>Remove</button>}
          </div>
        </div>
        {error && <p role="alert">{error}</p>}
        {pack && !pack.warning && <>
          <div className="skin-sound-row">
            <strong>Compare sounds</strong>
            <input type="search" aria-label="Find a sound" placeholder="Move, sound or ID" value={filter}
              onChange={event => { stop(); setFilter(event.target.value) }} />
          </div>
          <div className="skin-sound-clips" key={pack.name + term}>
            {!clips.length && <p>No sounds match your search.</p>}
            {['Voices', 'Effects', 'Other sounds'].map(group => {
              const rows = clips.filter(clip => clip.group === group)
              return rows.length > 0 && <section key={group}>
                <h3>{group} · {rows.length}</h3>
                {rows.map(clip => (
                  <div className="skin-sound-row" key={clip.index}>
                    <span>
                      {clip.name}
                      <small title={clip.scripts.length ? 'Sound scripts ' + clip.scripts.join(', ') : undefined}>
                        {clip.id && clip.name !== clip.id && clip.id + ' · '}#{clip.sample}
                      </small>
                    </span>
                    {['Vanilla', 'Pack'].map(label => {
                      const source = label.toLowerCase()
                      const active = playing === source + clip.index
                      return <button key={label} disabled={busy} aria-pressed={active}
                        aria-label={label + ' ' + (clip.id || clip.name)}
                        onClick={() => play(clip.index, source)}>{active ? '■' : '▶'} {label}</button>
                    })}
                  </div>
                ))}
              </section>
            })}
          </div>
        </>}
        <p>For Add Unlocked Game only. Nucleus-built ISOs ignore this pack.</p>
      </dialog>
    </>
  )
}
