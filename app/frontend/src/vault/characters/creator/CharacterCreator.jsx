import { useEffect, useState } from 'react'
import { playSound } from '../../../shared/audio/sounds'
import { api } from '../../../shared/transport/api'
import { backendMediaUrl } from '../../../shared/config/config'
import './creator.css'

const sections = ['Model & costumes', 'Bones & animations', 'Moves & hitboxes', 'Effects & sounds',
  'Portraits & icons', 'Test checklist', 'Save & share']
const movesTab = 2
const shareTab = sections.length - 1
const size = bytes => (bytes / 1024).toLocaleString('en-US', { maximumFractionDigits: 1 }) + ' KB'
const boneName = key => key.replace(/([a-z])([A-Z])/g, '$1 $2').replace(/^./, c => c.toUpperCase())
const image = (url, label) => url ? <img src={backendMediaUrl(url)} alt={label} /> : <span>Missing</span>

function Rows({ headings, rows }) {
  return <div className="rows"><table>
    <thead><tr>{headings.map(h => <th key={h}>{h}</th>)}</tr></thead>
    <tbody>{rows.map((row, i) => <tr key={i}>{row.map((value, j) => <td key={j}>{value ?? '—'}</td>)}</tr>)}</tbody>
  </table>{!rows.length && <p>No entries found.</p>}</div>
}

function Facts({ entries }) {
  return <dl>{entries.map(([label, value]) => <div key={label}>
    <dt>{label}</dt><dd>{value ?? '—'}</dd>
  </div>)}</dl>
}

function Inspect({ tab, data, detail }) {
  const [search, setSearch] = useState('')
  const filter = <input type="search" placeholder="Find a motion" aria-label="Find a motion"
    value={search} onChange={e => setSearch(e.target.value)} />
  const matches = name => name.toLowerCase().includes(search.toLowerCase())
  const { costumes, files } = detail
  const { motions, bones, cues } = data
  const effectFile = files?.effectFile
  const art = tab === 4
  if (tab === 0 || art) return <>
    <p>{art ? 'Saved artwork for each bundled costume. Use Vault → Costume Edit for replacements and retakes.'
      : 'These costumes share the same moves. Editing a hit affects every costume.'}</p>
    <div className="costumes">{costumes.map(c => <article key={c.index}>
      <div className="portrait">{image(c.csp_url, c.name + ' portrait')}</div>
      <div className="caption"><div><b>{c.name}</b><small>{art ? 'Stock icon' : c.dat}</small></div>
        {art && image(c.stock_url, c.name + ' stock')}</div>
    </article>)}</div>
    {art ? <div className="box"><h3>Character select & results</h3>
      <div className="banners">{Object.entries(detail.zip_assets).map(([key, asset]) =>
        <div key={key}>{image(asset.url, key)}<small>{key.replaceAll('_', ' ')} · {asset.width} × {asset.height}</small></div>)}</div>
    </div> : <Facts entries={[[ 'Fighter data', data.member ], ['Model family', detail.based_on],
      ['Series', detail.series_name], ['Wall jump', detail.can_wall_jump ? 'Enabled' : 'Disabled'],
      ['Added skins', detail.added_skins.length], ['Animation file', data.animation]]} />}
  </>
  if (tab === 1) return <>
    <p>Find the joint number for a hitbox or look up an animation by name.</p>
    <div className="split">
      <div><h3>{bones.boneCount ?? 'Mapped'} bones</h3>
        <Rows headings={['Joint', 'Index']} rows={Object.entries(bones)
          .filter(([key, id]) => !['trimmedSize', 'boneCount'].includes(key) && Number.isInteger(id) && id !== 255)
          .map(([key, id]) => [boneName(key), id])} /></div>
      <div><h3>{motions.length} named motions {filter}</h3>
        <Rows headings={['Action', 'Motion', 'Clip size']} rows={motions.filter(m => matches(m.name))
          .map(m => [m.action, m.name, size(m.size)])} /></div>
    </div>
  </>
  if (tab === 3) return <>
    <p>Effect and sound cues listed directly in each motion’s script.</p>
    <Facts entries={[['Effect file', typeof effectFile === 'string' ? effectFile : effectFile?.fileName], ['Sound bank', detail.sound_bank],
      ['Bundled sound pack', detail.has_sound_pack ? 'Present' : 'Missing']]} />
    <h3>{cues.length} script cues {filter}</h3>
    <Rows headings={['Motion', 'Frame', 'Cue', 'ID', 'Bone']} rows={cues.filter(c => matches(c.motion))
      .map(c => [c.motion, c.frame, c.type, c.id, c.bone])} />
  </>
  return <>
    <p>Check which costume slots have portraits and stock icons before testing.</p>
    <div className="box"><h3>Test in game from the Vault</h3>
      <p>Save your edits, return to Custom Characters and click {detail.name}’s picture.
        Select Test in Game at the top of the fighter page.</p>
      <Facts entries={[['Fighter', detail.name], ['Gameplay root', data.root], ['Bundled slots', costumes.length]]} />
    </div>
    <h3>Available costumes</h3>
    <Rows headings={['Slot', 'Costume', 'Model', 'Portrait', 'Stock icon']} rows={costumes.map(c =>
      [c.index + 1, c.name, c.dat, c.csp_url ? 'Present' : 'Missing', c.stock_url ? 'Present' : 'Missing'])} />
  </>
}

function Moves({ data, edits, setEdits }) {
  const [moveId, setMove] = useState(data.moves.find(m => m.parts.some(p => p.hits.length))?.id)
  const [partId, setPart] = useState(null)
  const [ordinal, setOrdinal] = useState(0)
  const move = data.moves.find(m => m.id === moveId) || data.moves[0]
  if (!move) return <p>No standard moves were recognized in this package.</p>
  const part = move.parts.find(p => p.part === (partId ?? move.default_part)) || move.parts[0]
  const hit = part.hits[ordinal]
  const last = Math.max(12, ...part.hits.map(h => h.frame_end ?? h.frame_start))
  const select = id => { setMove(id); setPart(null); setOrdinal(0) }
  function change(field, text) {
    const id = hit.key + field.key
    const next = { ...edits }
    const value = text === '' ? null : Number(text)
    if (value === hit[field.key]) delete next[id]
    else next[id] = { action: part.action, hitbox: ordinal, field: field.key, value,
      label: [move.label, part.part, 'Hit ' + (ordinal + 1), field.label].join(' · '),
      before: hit[field.key], invalid: !Number.isInteger(value) || value < field.min || value > field.max }
    setEdits(next)
  }
  return <div className="moves">
    <div className="moveList">{data.moves.map(m =>
      <button key={m.id} aria-pressed={m.id === move.id} onClick={() => select(m.id)}>{m.label}
        <small>{m.parts.reduce((n, p) => n + p.hits.length, 0)}</small></button>)}</div>
    <div className="inspector">
      <h3>{move.label} <select aria-label="Move part" value={part.part} onChange={e => {setPart(e.target.value); setOrdinal(0)}}>
        {move.parts.map(p => <option key={p.part} value={p.part}>{p.part.replaceAll('_', ' ')} · {p.motion}</option>)}
      </select></h3>
      {!hit ? <p>No direct hitbox on this part. Throws, loops and subroutines aren’t expanded.</p> : <>
        <div className="timeline"><small>Script frames (starting at 1)</small>
          {part.hits.map(h => <button key={h.key} aria-pressed={ordinal === h.ordinal} onClick={() => setOrdinal(h.ordinal)}>
            Hit {h.ordinal + 1}<span className="track"><i style={{
              left: (h.frame_start - 1) / last * 100 + '%',
              width: (1 + (h.frame_end ?? h.frame_start) - h.frame_start) / last * 100 + '%' }} /></span>
            <b>{h.frame_start} – {h.frame_end ?? '?'}</b>
          </button>)}
        </div>
        <h3>Hit {ordinal + 1} <small>Action {part.action} · Bone {hit.bone} · ID {hit.id}</small></h3>
        <div className="fields">{data.fields.map(f => {
          const edit = edits[hit.key + f.key]
          return <label key={f.key} className={edit ? 'changed' : ''}>{f.label}
            <input aria-label={f.label} type="number" min={f.min} max={f.max} required
              value={edit ? edit.value ?? '' : hit[f.key]} onChange={e => change(f, e.target.value)} />
            {edit && <small>{edit.invalid ? 'Use ' + f.min + ' to ' + f.max : 'Was ' + edit.before}</small>}
          </label>
        })}</div>
        <p>Size and offsets use 256 units per game unit. Shared scripts change together.</p>
      </>}
    </div>
  </div>
}

export default function CharacterCreator({ initialSlug, importing, characters, onBack }) {
  const [list, setList] = useState(() => characters.filter(c => !c.climbers))
  const [slug, setSlug] = useState(initialSlug || list[0]?.slug || '')
  const [loaded, setLoaded] = useState(null)
  const [tab, setTab] = useState(importing ? shareTab : movesTab)
  const [reload, setReload] = useState(0)
  const [edits, setEdits] = useState({})
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const changes = Object.values(edits)
  const path = '/custom-characters/' + encodeURIComponent(slug)
  const { data, detail } = loaded || {}

  useEffect(() => {
    if (!slug) return
    let active = true
    setLoaded(null)
    setError('')
    api.get(path + '/creator').then(async info => {
      if (!active) return
      const result = await api.get(path + '/detail')
      if (!active) return
      setLoaded({ data: info, detail: result.detail })
      setName(result.detail.name + ' Remix')
    }).catch(e => {
      if (active) setError(e.status === 500 ? 'Cannot open this fighter. Check that the ZIP includes readable fighter data.' : e.message)
    })
    return () => { active = false }
  }, [slug, reload])
  useEffect(() => {
    if (!changes.length) return
    const warn = e => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [changes.length])

  async function downloadFighter() {
    setError('')
    setExporting(true)
    try {
      const zip = await api.blob(path + '/export')
      const link = document.createElement('a')
      const url = URL.createObjectURL(zip)
      link.href = url
      link.download = slug + '.zip'
      document.body.appendChild(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 60000)
    } catch (e) { setError(e.message) }
    finally { setExporting(false) }
  }

  async function save(mode, file) {
    setError('')
    setBusy(true)
    setNotice('')
    try {
      let result
      if (file) {
        if (!file.name.toLowerCase().endsWith('.zip')) throw new Error('Choose a fighter ZIP.')
        const form = new FormData()
        form.append('file', file)
        form.append('mod_type', 'fighter_zip')
        result = await api.post('/import/file', form)
        if (result.type !== 'custom_character') throw new Error('Choose a full fighter ZIP. Skins alone have no moves to edit.')
      } else {
        result = await api.post(path + '/creator', { mode, name, revision: data.revision, changes })
      }
      const fighter = result.character
      playSound('boop')
      setEdits({})
      setLoaded(null)
      if (mode === 'overwrite' || mode === 'undo') {
        setReload(n => n + 1)
        setNotice(mode === 'undo' ? 'Restored ' + fighter.name + ' from backup.'
          : 'Saved ' + fighter.name + ' in the Vault. Undo is available until the fighter package changes again.')
      } else {
        setList(old => [...old, fighter])
        setSlug(fighter.slug)
        setNotice((file ? 'Imported ' : 'Saved ') + fighter.name + ' as ' + fighter.slug + '. Original kept.')
        if (file) setTab(movesTab)
      }
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }

  const importBox = <div className="box"><h3>Import into the Vault</h3>
    <p>Choose a Nucleus character export or a fighter ZIP. The Vault importer adds it as a separate entry.</p>
    <input type="file" aria-label="Import fighter ZIP" accept=".zip" disabled={busy || exporting}
      onChange={e => { if (e.target.files[0]) save('import', e.target.files[0]); e.target.value = '' }} />
  </div>

  const invalid = busy || changes.length > 256 || changes.some(e => e.invalid)
  const share = <div className="share">
    {importing && !changes.length && importBox}
    {changes.length ? <div className="box">
      <h3>Review changes</h3>
      {changes.length > 256 && <p role="alert">Save up to 256 field changes at a time.</p>}
      <Rows headings={['Move & field', 'Before', 'After']} rows={changes.map(e => [e.label, e.before, e.invalid ? 'Invalid' : e.value])} />
      <div className="actions">
        <button className="primary" disabled={invalid} onClick={() => save('overwrite')}>Save over this fighter</button>
        <button className="mode-btn" disabled={busy} onClick={() => {setEdits({}); setError(''); setTab(movesTab)}}>Discard changes</button>
      </div>
      <p>Save {detail.name} in the same Vault slot with one automatic backup. This replaces the previous backup. Installed copies stay unchanged.</p>
      <div className="actions"><input aria-label="New fighter name" maxLength={48} value={name} onChange={e => setName(e.target.value)} />
        <button className="secondary" disabled={invalid || !name.trim() || name.trim() === detail.name}
          onClick={() => save('copy')}>Save as new fighter</button>
      </div>
      <p>A separate copy keeps the original intact. Banners keep their existing lettering.</p>
    </div> : <>
      {data?.can_undo && <div className="box">
        <h3>Backup for {detail.name}</h3>
        <button className="secondary" disabled={busy || exporting} onClick={() => save('undo')}>Undo last save</button>
      </div>}
      {data && <div className="box"><h3>Export {detail.name}</h3>
        <p>One Nucleus ZIP with the fighter, costumes, artwork, audio and Vault settings.</p>
        <button className="primary" disabled={exporting} onClick={downloadFighter}>
          {exporting ? 'Preparing ZIP…' : 'Download ' + slug + '.zip'}
        </button>
      </div>}
      {!importing && importBox}
      {data && <><h3>Inside fighter.zip</h3><Rows headings={['Package file', 'Unpacked size']}
        rows={data.files.map(f => [f.name, size(f.size)])} /></>}
    </>}
  </div>

  return <div className="creator">
    <header>
      <button className="back-button" disabled={busy || !!changes.length}
        onClick={() => { playSound('back'); onBack() }}>← Custom Characters</button>
      <b>Character Creator</b>
      {tab !== shareTab && <button className="primary" disabled={busy} onClick={() => setTab(shareTab)}>
        {changes.length ? 'Review changes (' + changes.length + ')' : 'Save & share'}
      </button>}
    </header>
    <div className="workspace">
      <aside>
        <div className="identity">{detail?.has_css_icon && image(detail.icon_url, '')}
          <div><small>Vault fighter</small><select aria-label="Vault fighter" value={slug} disabled={!list.length || busy || exporting || !!changes.length}
            onChange={e => {setNotice(''); setSlug(e.target.value)}}>
            {!list.length && <option value="">No fighters</option>}
            {list.map(c => <option value={c.slug} key={c.slug}>{c.name} · {c.slug}</option>)}
          </select></div>
        </div>
        <nav>{sections.map((section, i) =>
          <button key={section} disabled={busy || (!loaded && i !== shareTab)} aria-current={i === tab ? 'page' : undefined}
            onClick={() => setTab(i)}>{section}{i !== movesTab && i !== shareTab && <span>View only</span>}</button>)}</nav>
        <p>{changes.length ? 'Review and save or discard changes before leaving.' : 'Save over this fighter with one undo, or make a separate copy.'}</p>
      </aside>
      <section>
        <small>{slug || 'Custom characters'} / {tab === shareTab ? 'Package' : tab === movesTab ? 'Editor' : 'View only'}</small>
        <h1>{sections[tab]}</h1>
        {error && <p role="alert">{error}</p>}
        {notice && !changes.length && !error && <p role="status">{notice}</p>}
        {busy ? <p>Updating the Vault…</p> : tab === shareTab ? share : !loaded
          ? error ? null : <p>{slug ? 'Waiting for fighter data.' : 'Open Save & share to import a fighter ZIP.'}</p>
          : tab !== movesTab && <Inspect tab={tab} key={tab} data={data} detail={detail} />}
        {loaded && !busy && <div hidden={tab !== movesTab}>
          <Moves data={data} edits={edits} setEdits={setEdits} key={slug} />
        </div>}
      </section>
    </div>
  </div>
}
