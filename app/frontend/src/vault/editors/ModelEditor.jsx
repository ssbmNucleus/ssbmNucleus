import { useEffect, useState } from 'react'
import { api } from '../../shared/transport/api'
import { appConfirm } from '../../shared/ui/appDialogs'
import EmbeddedModelViewer from '../../shared/viewer/EmbeddedModelViewer'
import ModelPreview from './ModelPreview'
import './ModelEditor.css'

const original = { scale: 1, move: [0, 0, 0], hidden: false, swap: false }

export default function ModelEditor(props) {
  const [member, setMember] = useState('Popo')
  return <ModelSession key={member} {...props} member={props.character === 'Ice Climbers' ? member : undefined}
    onMember={setMember} />
}

function ModelSession({ character, skinId, member, onMember, onPaint, onClose, onRefresh, canReview }) {
  const [base, setBase] = useState(null)
  const [selected, select] = useState(0)
  const [together, setTogether] = useState(false)
  const [highlight, setHighlight] = useState(true)
  const [donor, setDonor] = useState(null)
  const [edits, setEdits] = useState({})
  const [name, setName] = useState('')
  const [busy, setBusy] = useState('Opening costume…')
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(null)
  const [review, setReview] = useState(false)
  const edit = edits[selected] || original
  const dirty = Object.keys(edits).length > 0 && !saved
  const hasSwap = Object.values(edits).some(e => e.swap)
  const current = base?.parts[selected]
  const mainParts = base?.parts.filter(p => p.positions.length && p.variant !== 'low-poly') || []
  const linked = new Set(mainParts.flatMap(p => p.copies || []))
  const separate = base?.parts.filter(p => p.positions.length && p.variant === 'low-poly' && !linked.has(p.index)) || []
  const sharing = base?.parts.filter(p => p.positions.length && !linked.has(p.index) && p.texture === current.texture && p.texture != null) || []
  const group = together && sharing.length > 1 ? sharing.map(p => p.index) : [selected]
  const matches = i => donor?.parts[i]?.positions.length && donor.parts[i].name === base.parts[i].name && donor.parts.length === base.parts.length
  const canSwap = group.every(matches)

  useEffect(() => {
    let current = true
    api.post('/model-editor/open', { character, skinId, member }).then(data => {
      if (!current) return
      setBase(data)
      setName(data.name.slice(0, 54) + ' remix')
      select(data.parts.find(p => p.positions.length && !p.variant).index)
    }).catch(e => current && setError(e.message)).finally(() => current && setBusy(''))
    return () => { current = false }
  }, [character, skinId, member])

  useEffect(() => {
    document.getElementById('model-part-' + selected)?.scrollIntoView({ block: 'nearest' })
  }, [selected, base])

  async function leave(action) {
    if (!dirty || await appConfirm('Discard the model changes?', { confirmText: 'Discard' })) action()
  }

  function change(patch) {
    setSaved(null)
    setError('')
    const next = { ...edits }
    for (const index of group) {
      const value = next[index] = { ...original, ...edits[index], ...patch, index }
      if (!value.hidden && !value.swap && value.scale === 1 && !value.move.some(Boolean)) delete next[index]
    }
    setEdits(next)
  }

  async function loadDonor(id) {
    setError('')
    setDonor(null)
    if (!id) return
    setBusy('Opening donor…')
    try {
      const data = await api.post('/model-editor/open', { character, skinId: id, member })
      setDonor({ ...data, id })
    } catch (e) { setError(e.message) }
    finally { setBusy('') }
  }

  async function save() {
    setBusy('Saving with Blender and generating portrait…')
    setError('')
    try {
      const result = await api.post('/model-editor/save', {
        name: name.trim(), character, skinId, member, revision: base.revision,
        donorId: donor?.id, donorRevision: donor?.revision, edits: Object.values(edits),
      })
      setSaved({ id: result.skin_id, name: name.trim() })
      onRefresh?.()
    } catch (e) { setError(e.message) }
    finally { setBusy('') }
  }

  const partButton = p => <button key={p.index} id={'model-part-' + p.index}
    aria-pressed={group.includes(p.index)} title={p.name} onClick={() => select(p.index)}>
    {base.images[p.image] && <img src={'data:image/png;base64,' + base.images[p.image]} alt="" />}
    <div>{p.label} · {p.index}
      <small>{p.variant || (p.copies ? 'Linked low detail' : p.positions.length / 9 + ' faces')}</small>
    </div>
    <small>{edits[p.index]?.hidden ? 'Hidden' : edits[p.index]?.swap ? 'Swapped' : edits[p.index] && 'Edited'}</small>
  </button>

  return <div className="skin-creator-overlay model-editor">
    <header className="skin-creator-header">
      <div className="skin-creator-title">
        <h1>Skin Creator</h1><span className="skin-creator-character">{character}</span>
        {base && <span className="skin-creator-costume" title={base.name}>{base.name}</span>}
        {dirty && <span className="skin-creator-dirty">*</span>}
      </div>
      <div className="model-tabs">
        {onPaint && <button disabled={!!busy} onClick={() => leave(onPaint)}>Paint</button>}
        <span>Model</span>
      </div>
      <div className="skin-creator-header-buttons">
        <button className="skin-creator-close" disabled={!!busy} onClick={() => leave(onClose)}>Close</button>
      </div>
    </header>
    {base && <main>
      <aside>
        {member && <label className="model-member">Edit
          <select value={member} disabled={!!busy} onChange={e => {
            const next = e.target.value
            leave(() => onMember(next))
          }}>
            <option>Popo</option><option>Nana</option>
          </select>
          <small>Saves both climbers</small>
        </label>}
        <h2>Parts <small>{mainParts.length} main</small></h2>
        <div className="model-list">
          {mainParts.map(partButton)}
          {!!separate.length && <details>
            <summary>Other low detail ({separate.length})</summary>
            {separate.map(partButton)}
          </details>}
        </div>
      </aside>
      <ModelPreview {...{ base, donor, selected, edits, highlighted: highlight ? group : [] }} onSelect={select} />
      <aside>
        <h2>{current.label} · {selected}<button onClick={() => change(original)} disabled={!group.some(i => edits[i]) || !!busy}>Reset</button></h2>
        {current.copies && <small>Low detail {current.copies.join(', ')} follows this part.</small>}
        {current.variant && <p>This {current.variant} part appears here while selected.</p>}
        {!base.visibilityKnown && <p>Visibility data missing. Alternate parts may overlap.</p>}
        <fieldset disabled={!!busy}>
          <label><input type="checkbox" checked={highlight} onChange={e => setHighlight(e.target.checked)} /> Highlight selection</label>
          {sharing.length > 1 && <label><input type="checkbox" checked={together} onChange={e => setTogether(e.target.checked)} /> Edit all {sharing.length} parts with this texture</label>}
          <label><input type="checkbox" checked={edit.hidden} onChange={e => change({ hidden: e.target.checked })} /> Hide part</label>
          <h3>Transform</h3>
          {['Scale', 'X', 'Y', 'Z'].map((label, i) => {
            const value = i ? edit.move[i-1] : edit.scale
            return <label className="model-slider" key={label}>
              {label}
              <input type="range" min={i ? -5 : .1} max={i ? 5 : 3} step=".05" value={value}
                onChange={e => change(i ? { move: edit.move.with(i-1, Number(e.target.value)) } : { scale: Number(e.target.value) })} />
              <output>{i ? value.toFixed(2) : Math.round(value * 100) + '%'}</output>
            </label>
          })}
          <h3>Swap from {character}</h3>
          <select aria-label="Donor skin" disabled={hasSwap} value={donor?.id || ''} onChange={e => loadDonor(e.target.value)}>
            <option value="">Choose a Vault skin</option>
            {base.donors.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <label><input type="checkbox" checked={edit.swap} disabled={!canSwap}
            onChange={e => change({ swap: e.target.checked })} /> Use matching part</label>
          <small>{donor && !canSwap ? 'This skin has a different part layout.' : hasSwap
            ? 'Undo all swaps to choose a different skin.'
            : 'Swaps copy the shape, texture and bone weights. Other parts keep their texture.'}</small>
          <h3>New Vault skin</h3>
          <input aria-label="New skin name" value={name} maxLength={64} onChange={e => { setName(e.target.value); setSaved(null) }} />
          <button className="skin-creator-save model-save" disabled={!dirty || !name.trim()} onClick={save}>Save as new skin</button>
        </fieldset>
        {saved && <p role="status">Saved “{saved.name}” to the Vault.
          {canReview && <button onClick={() => setReview(true)}>View saved skin</button>}
        </p>}
      </aside>
    </main>}
    {(busy || error) && <div className="model-notice" role={busy ? 'status' : 'alert'}>
      {busy || error}
      {!busy && base && <button onClick={() => setError('')}>Dismiss</button>}
    </div>}
    {review && <EmbeddedModelViewer inline character={character} skinId={saved.id} title={saved.name} onClose={() => setReview(false)} />}
  </div>
}
