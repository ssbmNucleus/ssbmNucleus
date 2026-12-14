// The pictures Watch Lite's damage HUD draws (litePaint.paintMeleeHud): the
// game's own digit, percent-sign and series-emblem textures, which the
// backend reads from the user's disc (tracker/video/sprites.py, the sprites
// manifest's "hud" section), and the players' stock icons. Everything is
// fetched as blobs, so drawing it never taints an export canvas. Missing
// pieces are left out: paintMeleeHud draws vector digits instead.
import { api } from '../../shared/transport/api'
import { emblemFor, tintTexels } from './liteHud'

let hudPromise = null
// The manifest's HUD section and the raw texels of every glyph, once per
// session; a failure is forgotten so the next clip asks again.
function hudTexels() {
  if (!hudPromise) {
    hudPromise = (async () => {
      const manifest = await api.get('/api/nucleome/sprites')
      const hud = manifest && manifest.hud
      if (!hud || !Array.isArray(hud.digits) || hud.digits.length !== 10) return null
      const [digits, percent] = await Promise.all([
        Promise.all(hud.digits.map(texels)),
        texels(hud.percent),
      ])
      return { digits, percent, emblemNames: hud.emblems || [], emblems: {} }
    })().catch(() => { hudPromise = null; return null })
  }
  return hudPromise
}

async function texels(name) {
  const blob = await api.blob(`/api/nucleome/sprites/${encodeURIComponent(name)}`)
  const bmp = await createImageBitmap(blob, { premultiplyAlpha: 'none', colorSpaceConversion: 'none' })
  const c = document.createElement('canvas')
  c.width = bmp.width; c.height = bmp.height
  const g = c.getContext('2d', { willReadFrequently: true })
  g.drawImage(bmp, 0, 0)
  return { w: bmp.width, h: bmp.height, data: g.getImageData(0, 0, bmp.width, bmp.height).data }
}

async function stockIcon(char, costume) {
  const blob = await api.blob(`/api/nucleome/stock/${encodeURIComponent(char)}/${encodeURIComponent(costume)}`)
  return createImageBitmap(blob)
}

// Everything one clip's HUD needs: the glyphs, its characters' emblems and
// stock icons (Zelda and Sheik both, when a player transforms).
export async function loadHudArt(bundle) {
  const chars = new Set(), stocks = new Set()
  bundle.meta.players.forEach((p, i) => {
    const costume = p.costume ?? 0
    const forms = bundle.frames.form && bundle.frames.form[i] ? [18, 19] : [p.char]
    for (const c of forms) { chars.add(c); stocks.add(`${c}-${costume}`) }
  })
  const art = { glyphs: null, emblems: {}, stocks: {}, cache: new Map() }
  const glyphs = await hudTexels()
  if (glyphs) {
    art.glyphs = glyphs
    await Promise.all([...new Set([...chars].map(emblemFor))].map(async (e) => {
      if (!glyphs.emblems[e] && glyphs.emblemNames[e]) {
        glyphs.emblems[e] = await texels(glyphs.emblemNames[e]).catch(() => null)
      }
      if (glyphs.emblems[e]) art.emblems[e] = glyphs.emblems[e]
    }))
  }
  await Promise.all([...stocks].map(async (key) => {
    const [char, costume] = key.split('-')
    try { art.stocks[key] = await stockIcon(char, costume) } catch { /* no icon: a pip stands in */ }
  }))
  return art
}

// A glyph tinted the way the game colours it, as a small canvas, cached per
// colour (a percent's colour only changes when the damage does).
export function tintedGlyph(art, key, tex, rgb, alpha = 1, rim = undefined) {
  const id = `${key}|${rgb.join(',')}|${alpha}|${rim || ''}`
  let c = art.cache.get(id)
  if (c) return c
  if (art.cache.size > 400) art.cache.clear()
  c = document.createElement('canvas')
  c.width = tex.w; c.height = tex.h
  const g = c.getContext('2d')
  const img = g.createImageData(tex.w, tex.h)
  tintTexels(tex.data, rgb, alpha, img.data, rim)
  g.putImageData(img, 0, 0)
  art.cache.set(id, c)
  return c
}
