/**
 * EntryActions - the menu beside a card's Play button. For a project game it can open the
 * project's mods, rename, describe, change the cover or remove the card.
 * Open data folder and Report are once at the top of the page (PlayApp), not on each card.
 * Every change goes through the Play routes, which need the window's key.
 */
import { useRef, useState } from 'react'
import { api } from '../shared/transport/api'
import { backendMediaUrl } from '../shared/config/config'
import { playHoverSound, playSound } from '../shared/audio/sounds'
import { useClickOutside } from '../shared/hooks/useClickOutside'
import { appAlert, appConfirm, appPrompt } from '../shared/ui/appDialogs'
import { COVER_TYPES } from '../shared/jobs/shelfAdd'
import { exportPicture } from '../vault/lib/ExportPicture'
import { findProject } from './openInstall'

export function EntryMenu({ entry, running, onChanged, onCoverChanged, onError, onCheckAndPlay,
  onCheckForUpdates, checkingForUpdates, clientDetails, onInstalledSkins, onEditMods }) {
  const [open, setOpen] = useState(false)
  const [working, setWorking] = useState(false)
  const menuRef = useRef(null)
  const buttonRef = useRef(null)
  const fileRef = useRef(null)
  useClickOutside(menuRef, open, () => setOpen(false))
  const path = `/api/play/shelf/${encodeURIComponent(entry.id)}`

  const act = async (work, { clearError = true } = {}) => {
    setOpen(false)
    setWorking(true)
    if (clearError) onError(entry.id, null)
    try {
      await work()
    } catch (err) {
      playSound('back')
      onError(entry.id, err.message || 'That did not work.')
    } finally {
      setWorking(false)
      // The chosen item is gone with the menu: give the keyboard its place back.
      requestAnimationFrame(() => { if (document.activeElement === document.body) buttonRef.current?.focus() })
    }
  }

  const editMods = () => act(async () => {
    const projectPath = await findProject(entry)
    if (projectPath) onEditMods(projectPath, buttonRef.current)
  })

  const rename = () => act(async () => {
    const name = await appPrompt('The name this game has on the shelf.', {
      title: 'Rename', defaultValue: entry.name, confirmText: 'Rename',
    })
    if (name == null || name.trim() === '' || name.trim() === entry.name) return
    await api.patch(path, { name })
    playSound('boop')
    await onChanged()
  })

  const describe = () => act(async () => {
    const description = await appPrompt('A line or two about this game.', {
      title: 'Description', defaultValue: entry.description || '', confirmText: 'Save',
    })
    if (description == null || description === (entry.description || '')) return
    await api.patch(path, { description })
    playSound('boop')
    await onChanged()
  })

  const chooseCover = () => {
    setOpen(false)
    fileRef.current?.click()
  }

  const uploadCover = (event) => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    act(async () => {
      const form = new FormData()
      form.append('cover', file)
      await api.post(`${path}/cover`, form)
      playSound('boop')
      onCoverChanged(entry.id)
      await onChanged()
    })
  }

  const remove = () => act(async () => {
    const yes = await appConfirm(
      `Remove "${entry.name}" from the shelf? Its installed mods, saves and memory card are deleted. This cannot be undone.`,
      { title: 'Remove game', confirmText: 'Remove' })
    if (!yes) return
    await api.delete(path)
    playSound('back')
    await onChanged()
  })

  const items = []
  if (!entry.builtin && onEditMods) items.push({ label: 'Edit mods', run: editMods })
  if (onInstalledSkins) items.push({ label: 'Installed skins', run: () => { setOpen(false); onInstalledSkins() } })
  // The offer may be stale if the connection went away. This still goes through the launch check.
  if (onCheckAndPlay) items.unshift({ label: 'Check and play', run: () => act(onCheckAndPlay) })
  if (onCheckForUpdates) {
    items.push({ label: 'Check for updates', run: () => act(onCheckForUpdates), disabled: checkingForUpdates })
  }
  if (clientDetails) {
    items.push({ label: 'Client details',
      run: () => act(() => appAlert(clientDetails, { title: 'Client details' }), { clearError: false }) })
  }
  if (!entry.builtin) {
    items.push(
      { label: 'Rename', run: rename },
      { label: 'Edit description', run: describe },
      { label: 'Change cover', run: chooseCover },
    )
    if (entry.hasCover) {
      items.push({ label: 'Export cover', run: () => {
        setOpen(false)
        exportPicture(backendMediaUrl(`${path}/cover`, Date.now()), [entry.name, 'cover'])
      } })
    }
    items.push({ label: 'Remove from shelf', run: remove, danger: true, disabled: running })
  }

  return (
    <>
      {items.length > 0 && (
        <div className="play-menu" ref={menuRef}>
          <button
            ref={buttonRef}
            type="button"
            className="play-quiet play-menu-button"
            aria-label={`More for ${entry.name}`}
            aria-haspopup="menu"
            aria-expanded={open}
            disabled={working}
            onMouseEnter={playHoverSound}
            onClick={() => setOpen(!open)}
          >
            ⋯
          </button>
          {open && (
            <ul className="play-menu-list" role="menu">
              {items.map((item) => (
                <li key={item.label} role="none">
                  <button type="button" role="menuitem" disabled={item.disabled} title={item.title}
                    className={`play-menu-item ${item.danger ? 'play-menu-item--danger' : ''}`} onClick={item.run}>
                    {item.label}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {!entry.builtin && (
        <input ref={fileRef} type="file" accept={COVER_TYPES} hidden onChange={uploadCover} />
      )}
    </>
  )
}
