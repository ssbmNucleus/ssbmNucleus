import { useState } from 'react'
import { playSound } from '../../shared/audio/sounds'

export function usePortraitRetake({ request, onApplied, onError = message => alert(message), isCurrent = () => true }) {
  const [generatingCsp, setGeneratingCsp] = useState(false)
  const [pendingGeneratedCsp, setPendingGeneratedCsp] = useState(null)

  const handleRetakeCsp = async (pose) => {
    const picked = pose === null || typeof pose === 'string'
    setGeneratingCsp(true)
    try {
      const data = await request(picked ? { poseName: pose } : {})
      if (!isCurrent()) return
      setPendingGeneratedCsp({ ...data, ...(picked ? { pose } : {}) })
      playSound('boop')
    } catch (err) {
      if (!isCurrent()) return
      playSound('error')
      onError(`Portrait render error: ${err.message}`)
    } finally {
      if (isCurrent()) setGeneratingCsp(false)
    }
  }

  const confirmGeneratedCsp = async () => {
    if (!pendingGeneratedCsp) return
    const { dataUri, revision } = pendingGeneratedCsp
    setGeneratingCsp(true)
    try {
      const data = await request({
        apply: true, imageData: dataUri, revision,
        ...('pose' in pendingGeneratedCsp ? { poseName: pendingGeneratedCsp.pose } : {}),
      })
      if (!isCurrent()) return
      setPendingGeneratedCsp(null)
      await onApplied(data, dataUri)
      playSound('camera')
    } catch (err) {
      if (!isCurrent()) return
      playSound('error')
      onError(`Portrait save error: ${err.message}`)
    } finally {
      if (isCurrent()) setGeneratingCsp(false)
    }
  }

  return {
    generatingCsp, pendingGeneratedCsp, handleRetakeCsp, confirmGeneratedCsp,
    discardGeneratedCsp: () => { setPendingGeneratedCsp(null); playSound('back') },
    resetPortraitRetake: () => { setPendingGeneratedCsp(null); setGeneratingCsp(false) },
  }
}
