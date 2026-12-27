/**
 * openInstall - how a card on the Games page gets to Nucleus's Install page. The other direction is
 * 'nucleus:open-play'; App.jsx switches the mode for both and hands MexPanel what to open.
 *
 *   openInstall({ projectPath })   open this project ("Edit mods")
 *   openInstall({ addGame: true }) pick or create the project to add ("Add a game")
 */
import { api } from '../shared/transport/api'
import { appConfirm } from '../shared/ui/appDialogs'
import { mergeProjectCollections, readStoredProjects } from '../projects/projectCatalog'

export const openInstall = (detail) => window.dispatchEvent(new CustomEvent('nucleus:open-install', { detail }))

/**
 * The project file a card's game was exported from: looked for among the projects the picker lists,
 * then asked for. A file that is another project is refused and asked for again. null: canceled.
 */
export async function findProject(entry) {
  const look = async (known) => (
    await api.post(`/api/play/shelf/${encodeURIComponent(entry.id)}/project`, { known })
  ).projectPath
  const managed = await api.get('/project/list').catch(() => null)
  let path = await look(mergeProjectCollections(readStoredProjects(), managed?.projects || []).map((project) => project.path))
  let title = 'Project not found'
  let message = `Nucleus can't find the project "${entry.name}" was made from.\n\n`
    + 'If you moved it, choose its .mexproj file. If you deleted it, the game still plays, but its mods can no longer be edited.'
  while (!path) {
    if (!await appConfirm(message, { title, confirmText: 'Choose project', confirmStyle: 'primary', focusConfirm: true })) return null
    if (!window.electron?.openProjectDialog) throw new Error('Choosing a file needs the SSBM Nucleus app.')
    const chosen = await window.electron.openProjectDialog()
    if (!chosen) return null
    path = await look([chosen])
    title = 'That is a different project'
    message = `"${entry.name}" was not made from the project you chose, so it was not opened.\n\nChoose the project this game came from.`
  }
  return path
}
