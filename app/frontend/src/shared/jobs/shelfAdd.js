/** Submit an open project's Unlocked export with an optional cover image. */
export const COVER_TYPES = 'image/png,image/jpeg,image/gif,image/webp'
// play/shelf.py MAX_COVER_BYTES: checked here too, so a picture is refused when it is chosen,
// not after a long build. The backend still decodes and checks it.
export const MAX_COVER_BYTES = 8 * 1024 * 1024

/** Why a chosen cover picture cannot be used, or null. */
export function coverProblem(file) {
  if (!file) return null
  if (!COVER_TYPES.split(',').includes(file.type)) return 'Choose a PNG, JPEG, GIF or WebP picture.'
  if (file.size > MAX_COVER_BYTES) return 'That picture is too large. The limit is 8 MB.'
  return null
}

/** The add request's body: JSON fields, or a FormData with the cover picture when one was chosen. */
export function shelfAddBody(fields, cover = null) {
  const clean = Object.fromEntries(Object.entries(fields || {}).filter(([, value]) => value != null))
  if (!cover) return clean
  const form = new FormData()
  for (const [key, value] of Object.entries(clean)) form.append(key, String(value))
  form.append('cover', cover)
  return form
}

export function startShelfAdd(fields, { cover = null, post }) {
  return post('/api/play/shelf/add', shelfAddBody(fields, cover))
}
