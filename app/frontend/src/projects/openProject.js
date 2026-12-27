import { api } from '../shared/transport/api'
import { setProjectGeneration } from '../shared/transport/projectGeneration'
import { rememberProject } from './projectCatalog'

/** Open a project file and remember it for the project picker. Throws with the backend's reason. */
export async function openProject(projectPath) {
  const data = await api.post('/project/open', { projectPath })
  setProjectGeneration(data.generation)
  rememberProject(projectPath, data.project.name, data.project)
}
