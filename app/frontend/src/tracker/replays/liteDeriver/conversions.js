// tracker/video/interactions.py, detector v2. ParsedSlp already has the
// settled timeline: each index is one frame, even across rollbacks.
import { ATTACK_NAMES, DAMAGE_STATES, DOWN_STATES, GRABBED, STAGE_EDGE, THROWN, TUMBLE } from './constants.js'

export function isCaptured(state) {
  return DAMAGE_STATES.has(state) || GRABBED.has(state) || THROWN.has(state)
    || DOWN_STATES.has(state) || state === TUMBLE
}

// Python round(x, 1) for nonnegative doubles. toFixed rounds the actual
// binary value without first multiplying by 10. The only representable
// half-tenths are .25 and .75. Ties to even rounds .25 down and .75 up.
function tenth(x) {
  return x % 1 === 0.25 ? Math.floor(x) + 0.2 : Number(x.toFixed(1))
}

function timeCoord(frame) {
  const elapsed = tenth(Math.max(0, frame) / 60)
  const minutes = Math.floor(elapsed / 60)
  const seconds = (elapsed - minutes * 60).toFixed(1).padStart(4, '0')
  return { slippi_frame: frame, elapsed, elapsed_str: `${minutes}:${seconds}` }
}

function classifyOpener(atk, state, i) {
  if (GRABBED.has(state) || THROWN.has(state)) return 'grab'
  if (DAMAGE_STATES.has(state) || state === TUMBLE) return atk.pct[i] > atk.pct[i - 1] ? 'trade' : 'hit'
  return 'knockdown_followup'
}

function detectConversions({ ports, firstFrame, n, start }, actor) {
  const target = 1 - actor
  const atk = ports[actor].leader, def = ports[target].leader
  const edge = STAGE_EDGE[start.stage] ?? 70
  const rows = []
  let current = null

  function close(endIndex, termination) {
    const c = current
    current = null
    // A hazard or self-damage can raise percent without an attack.
    if (!c.actorHit) return
    const i = c.start
    const opener = classifyOpener(atk, def.state[i], i)
    const inferred = opener === 'trade' || opener === 'knockdown_followup'
    const killed = termination === 'stock_drop'
    const flags = []
    if (termination === 'game_end') flags.push('truncated')
    if (inferred) flags.push('opener_inferred')
    if (c.hits === 1 && !killed) flags.push('single_hit')
    const evidence = {
      damage: tenth(c.damage), hits: c.hits, killed, opener, termination,
      position: Math.abs(def.x[i]) > edge + 3 || def.y[i] < -6 ? 'offstage' : 'onstage',
      moves: c.moves, move_chain: c.moves.map(m => m.move).join(' → '),
    }
    if (killed) {
      const id = atk.lastAttack[c.last]
      evidence.kill_move = ATTACK_NAMES[id] ?? `attack${id}`
    }
    evidence.quality_flags = flags
    const startFrame = firstFrame + i, endFrame = firstFrame + endIndex
    rows.push({
      id: `conversion-p${actor}-${startFrame}`, kind: 'conversion', ir_version: 1,
      detector: { name: 'conversions', version: 2 },
      roles: { actor_port: actor, target_port: target },
      start: timeCoord(startFrame), end: timeCoord(endFrame),
      start_frame: startFrame, end_frame: endFrame, evidence,
      certainty: inferred || termination === 'reversal' ? 'inferred' : 'detected',
    })
  }

  // Skip the countdown. Like GameTrace.index_of_frame, clamp GO to the trace.
  const from = Math.max(1, Math.min(n - 1, -firstFrame))
  for (let i = from; i < n; i++) {
    const captured = isCaptured(def.state[i])
    const delta = def.pct[i] - def.pct[i - 1]
    if (captured && delta > 0) {
      current ??= { start: i, last: i, damage: 0, hits: 0, actorHit: false, moves: [] }
      current.damage += delta
      current.hits++
      current.last = i
      const id = atk.lastAttack[i]
      if (id) current.actorHit = true
      const move = ATTACK_NAMES[id]
      if (move && move !== 'misc') {
        // Grouped moves round after each hit. Total damage rounds only once.
        const prev = current.moves.at(-1)
        if (prev?.move === move) prev.dmg = tenth(prev.dmg + delta)
        else current.moves.push({ move, dmg: tenth(delta), frame: firstFrame + i })
      }
    }
    if (!current) continue
    if (def.stocks[i] < def.stocks[i - 1]) close(i, 'stock_drop')
    else if (captured) current.last = i
    else if (atk.pct[i] > atk.pct[i - 1] || GRABBED.has(atk.state[i])) close(current.last, 'reversal')
    else if (i - current.last > 45) close(current.last, 'timeout')
  }
  if (current) close(current.last, 'game_end')
  return rows
}

export function conversions(parsed) {
  if (parsed.ports.length !== 2) return {}
  return { 0: detectConversions(parsed, 0), 1: detectConversions(parsed, 1) }
}
