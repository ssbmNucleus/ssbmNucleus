function settingsPanelId(prefix, id) {
  return prefix + '-' + encodeURIComponent(id)
}

export default function SettingsTabList({ items, selected, select, prefix, label, vertical = false }) {
  const handleKey = event => {
    const index = items.findIndex(item => item.id === selected)
    const next = event.key === (vertical ? 'ArrowDown' : 'ArrowRight') ? (index + 1) % items.length
      : event.key === (vertical ? 'ArrowUp' : 'ArrowLeft') ? (index + items.length - 1) % items.length
      : event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : null
    if (next === null) return
    event.preventDefault()
    select(items[next].id)
    event.currentTarget.parentElement.querySelectorAll('[role="tab"]')[next]?.focus()
  }

  return (
    <div className={vertical ? 'settings-navigation' : 'settings-subnavigation'} role="tablist" aria-label={label}
      aria-orientation={vertical ? 'vertical' : 'horizontal'}>
      {items.map(item => (
        <button key={item.id} type="button" role="tab" className="settings-category-button"
          id={settingsPanelId(prefix, item.id) + '-tab'} aria-controls={settingsPanelId(prefix, item.id)}
          aria-selected={selected === item.id} tabIndex={selected === item.id ? 0 : -1}
          onClick={() => select(item.id)} onKeyDown={handleKey}>
          {item.label}
        </button>
      ))}
    </div>
  )
}
