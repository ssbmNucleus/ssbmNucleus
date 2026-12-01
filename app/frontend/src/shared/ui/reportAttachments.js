/** Attachment wording shared with the game's crash report confirmation. */
export function fileSize(bytes) {
  const size = Number(bytes)
  if (!Number.isFinite(size) || size <= 0) return '0 KB'
  if (size < 1024 * 1024) return `${Math.max(1, Math.round(size / 1024))} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

const FILE_NOTES = {
  'melee_port_crash.txt': 'the crash report the game wrote',
  'melee_port.log': "the game's log",
  'melee_port_console.txt': 'what the game printed while it ran',
}

export function gameFileLines(files = []) {
  return files.map((file) => {
    const note = FILE_NOTES[file.name]
    const size = file.truncated ? `its last ${fileSize(file.size)}` : fileSize(file.size)
    return `${file.name} (${size})${note ? `: ${note}` : ''}`
  })
}

export function excludedFilesLine(files = []) {
  return files.length ? `Not sent: ${files.join(', ')}.` : ''
}
