// Vector stand-ins for Melee's damage glyphs, for when the game's own
// textures are not available (no vanilla disc recorded yet). Each glyph is
// drawn in the texture's own box (32x36 texels for a digit, 32x24 for the
// percent sign) with the real glyphs' proportions (IfAll DmgNum): an
// 8.5-texel body in the damage colour inside a 3-texel black rim. Strokes
// run along each stroke's centre line; the 1 is a filled slab, as in the game.

const BODY = 8.5, RIM = 3
const TAU = Math.PI * 2

// [kind, path]: 'round' / 'square' centre-line strokes ('square' ends reach
// half a body past their end points), 'fill' outlines
const DIGITS = {
  0: [['round', (g) => { g.ellipse(16, 17.6, 7.9, 10.2, 0, 0, TAU) }]],
  1: [['fill', (g) => {
    g.moveTo(14.4, 4.2); g.lineTo(22.6, 4.2); g.lineTo(22.6, 31.4); g.lineTo(14.4, 31.4)
    g.lineTo(14.4, 16.2); g.lineTo(4.4, 16.2); g.lineTo(4.4, 9.4); g.closePath()
  }]],
  2: [
    ['round', (g) => {
      g.moveTo(8, 13.4); g.bezierCurveTo(8, 6.4, 24.2, 5.8, 24, 13)
      g.bezierCurveTo(23.8, 18.4, 15.4, 20.6, 8.8, 27.2)
    }],
    ['square', (g) => { g.moveTo(8.2, 27.2); g.lineTo(8.2, 27.4); g.lineTo(23.6, 27.4) }],
  ],
  3: [['round', (g) => {
    g.moveTo(8, 11.2); g.bezierCurveTo(10.6, 6, 24, 5.6, 23.8, 11.8)
    g.bezierCurveTo(23.6, 16.2, 18.6, 17.4, 14.4, 17.4)
    g.moveTo(14.4, 17.4); g.bezierCurveTo(20.6, 17.4, 24.8, 19.6, 24.8, 23.4)
    g.bezierCurveTo(24.8, 30, 10.8, 30.6, 7.6, 25.2)
  }]],
  4: [['square', (g) => {
    g.moveTo(20.6, 27.2); g.lineTo(20.6, 8.4); g.lineTo(7.4, 22.4); g.lineTo(24.2, 22.4)
  }]],
  5: [
    ['square', (g) => { g.moveTo(21.2, 8.4); g.lineTo(10.6, 8.4); g.lineTo(9.6, 16.8) }],
    ['round', (g) => { g.moveTo(9.6, 16.8); g.bezierCurveTo(14, 13.6, 25, 13.8, 25, 21.6); g.bezierCurveTo(25, 30, 11, 30.6, 7.4, 25.6) }],
  ],
  6: [['round', (g) => {
    g.moveTo(23.4, 10); g.bezierCurveTo(16, 4.6, 7.8, 9.4, 7.8, 20.4)
    g.moveTo(24.6, 21.8); g.ellipse(16.2, 21.8, 8.4, 6.6, 0, 0, TAU)
  }]],
  7: [['square', (g) => { g.moveTo(9.9, 8.4); g.lineTo(26.2, 8.4); g.lineTo(15.8, 27.6) }]],
  8: [['round', (g) => {
    g.moveTo(23, 12.4); g.ellipse(16, 12.4, 7, 4.6, 0, 0, TAU)
    g.moveTo(24.6, 23.2); g.ellipse(16, 23.2, 8.6, 5.8, 0, 0, TAU)
  }]],
  9: [['round', (g) => {
    g.moveTo(24.2, 14.2); g.ellipse(15.8, 14.2, 8.4, 6.6, 0, 0, TAU)
    g.moveTo(24.2, 14.4); g.bezierCurveTo(24.2, 26.6, 16, 30.6, 8.6, 26.2)
  }]],
}

const PERCENT = [['round', (g) => {
  g.moveTo(11, 6.6); g.ellipse(7.9, 6.6, 3.1, 3.4, 0, 0, TAU)
  g.moveTo(27.3, 17.4); g.ellipse(24.2, 17.4, 3.1, 3.4, 0, 0, TAU)
  g.moveTo(24.4, 3.2); g.lineTo(7.6, 20.8)
}]]

function trace(ctx, kind, path, colour, body, rim) {
  ctx.beginPath()
  path(ctx)
  const square = kind === 'square'
  ctx.lineCap = square ? 'square' : 'round'
  ctx.lineJoin = square ? 'miter' : 'round'
  ctx.strokeStyle = colour
  if (kind === 'fill') {
    ctx.fillStyle = colour
    if (rim) { ctx.lineWidth = 2 * rim; ctx.stroke() } else ctx.fill()
  } else {
    ctx.lineWidth = body + 2 * rim
    ctx.stroke()
  }
}

// One glyph ('%' or a digit) centred on (cx, cy), `w` x `h` pixels (the quad
// the game maps the texture onto), its body in `rgb`.
export function drawVectorGlyph(ctx, glyph, cx, cy, w, h, rgb) {
  const sign = glyph === '%'
  const parts = sign ? PERCENT : DIGITS[glyph]
  if (!parts) return
  const th = sign ? 24 : 36
  const body = sign ? 3 : BODY, rim = sign ? 1.8 : RIM
  ctx.save()
  ctx.translate(cx - w / 2, cy - h / 2)
  ctx.scale(w / 32, h / th)
  ctx.miterLimit = 2
  for (const [kind, path] of parts) trace(ctx, kind, path, '#000', body, rim)
  const fill = `rgb(${rgb.join(',')})`
  for (const [kind, path] of parts) trace(ctx, kind, path, fill, body, 0)
  ctx.restore()
}
