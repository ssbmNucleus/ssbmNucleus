import './LeftOutMods.css'

export default function LeftOutMods({ items, collapsed = false, heading = 'Left out' }) {
  if (!items?.length) return null
  const list = (
    <ul>
      {items.map(({ name, reason }, index) => (
        <li key={index}><strong>{name}</strong> · {reason}</li>
      ))}
    </ul>
  )
  return collapsed ? (
    <details className="left-out-mods">
      <summary>{heading} ({items.length})</summary>
      {list}
    </details>
  ) : (
    <section className="left-out-mods" aria-label={heading}>
      <h4>{heading} ({items.length})</h4>
      {list}
    </section>
  )
}
