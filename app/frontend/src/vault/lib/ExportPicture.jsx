import { playSound, playHoverSound } from '../../shared/audio/sounds'
import { downloadImage, imageFilename } from './imageDownload.js'

/** Save one picture out to a file. `parts` are the words of its file name. */
export async function exportPicture(src, parts) {
  playSound('boop')
  try {
    await downloadImage(src, imageFilename(parts, src))
  } catch (err) {
    playSound('error')
    alert(`Export error: ${err.message}`)
  }
}

/** The Export that sits beside a picture's Replace. It saves the picture as it is now. */
export default function ExportPicture({ src, parts, what = 'picture', label = 'Export', className = 'mod-card-btn', style }) {
  if (!src) return null
  return (
    <button
      type="button"
      className={className}
      style={style}
      onMouseEnter={playHoverSound}
      onClick={(e) => { e.stopPropagation(); exportPicture(src, parts) }}
      title={`Save this ${what} out as an image file`}
    >
      {label}
    </button>
  )
}
