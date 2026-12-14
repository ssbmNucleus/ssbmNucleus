import { useEffect, useMemo, useRef } from 'react'
import { key, roundRobinGrid } from './bracketModel'

// A round-robin pool as a results grid (the start.gg structure): each row is
// one entrant in seed order, each cell their set against the column entrant,
// then their set and game record. Cells open the set details.
export default function RoundRobinGrid({ group, me, highlight, onHover, replayMap, onOpenSet, focus }) {
  const grid = useMemo(() => roundRobinGrid(group), [group])
  const table = useRef(null)

  useEffect(() => {
    if (!focus?.entrantId) return
    table.current?.querySelector(`[data-entrant="${CSS.escape(focus.entrantId)}"]`)
      ?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [focus])

  return (
    <div className="tgr-scroll">
      <table className="tgr" ref={table} aria-label={`${group.name} round robin results`}>
        <thead>
          <tr>
            <th scope="col" className="tgr-corner">Entrant</th>
            {grid.rows.map((col) => (
              <th scope="col" key={col.id} className={col.id === highlight ? 'is-hot' : ''} title={col.name}>
                {col.seed != null && <small>{col.seed}</small>}
                <span>{col.name}</span>
              </th>
            ))}
            <th scope="col">Record</th>
          </tr>
        </thead>
        <tbody>
          {grid.rows.map((row) => {
            const rec = grid.record.get(row.id)
            return (
              <tr key={row.id} data-entrant={row.id}
                  className={`${row.id === me ? 'tgr-row--mine' : ''}${row.id === highlight ? ' is-hot' : ''}`}
                  onMouseEnter={() => onHover(row.id)} onMouseLeave={() => onHover(null)}>
                <th scope="row">
                  {row.seed != null && <small>{row.seed}</small>}
                  <span>{row.name}</span>
                </th>
                {grid.rows.map((col) => {
                  if (col.id === row.id) return <td key={col.id} className="tgr-self" aria-hidden="true" />
                  const cell = grid.cells.get(`${row.id}|${col.id}`)
                  if (!cell) return <td key={col.id} className="tgr-none">—</td>
                  const done = cell.set.winner_id != null
                  const won = done && key(cell.set.winner_id) === row.id
                  const dq = cell.mine.score === -1 || cell.theirs.score === -1
                  const text = dq ? (won ? 'W · DQ' : 'DQ') : done ? `${cell.mine.score ?? '–'} - ${cell.theirs.score ?? '–'}` : 'vs'
                  const replays = replayMap?.get(key(cell.set.id))?.length || 0
                  return (
                    <td key={col.id}>
                      <button type="button"
                              className={`tgr-cell${done ? (won ? ' is-win' : ' is-loss') : ' is-open'}`}
                              aria-label={`${row.name} vs ${col.name}: ${done ? (won ? 'won' : 'lost') : 'not played'} ${text}`}
                              onClick={() => onOpenSet(cell.set)}>
                        {text}{replays > 0 && <span className="tgr-play" aria-hidden="true">▶</span>}
                      </button>
                    </td>
                  )
                })}
                <td className="tgr-record">
                  <strong>{rec.sets[0]} - {rec.sets[1]}</strong>
                  <small>{rec.games[0]} - {rec.games[1]}</small>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
