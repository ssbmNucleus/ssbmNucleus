import { useState } from 'react'

export const skinKey = ({ character, skinId }) => JSON.stringify([character, skinId])

export function useSkinChooserSelection() {
  const [selected, setSelected] = useState(() => new Set())

  const setMany = (entries, checked) => setSelected(current => {
    const next = new Set(current)
    for (const entry of entries) {
      if (checked) next.add(skinKey(entry))
      else next.delete(skinKey(entry))
    }
    return next
  })

  return { selected, setMany, clear: () => setSelected(new Set()) }
}
