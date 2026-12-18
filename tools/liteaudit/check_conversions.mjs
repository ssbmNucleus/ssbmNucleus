// Compare in JS so JSON booleans and numbers stay distinct (True == 1 in
// Python). Only differences leave the worker, never player metadata.
import { readFileSync } from 'node:fs'
import { createInterface } from 'node:readline'
import { isDeepStrictEqual } from 'node:util'
import { deriveFromSlp } from '../../app/frontend/src/tracker/replays/liteDeriver/index.js'

function compare(expected, actual) {
  const differences = []
  let rows = 0
  const keys = Object.keys(actual)
  for (const actor of new Set([...Object.keys(expected), ...keys])) {
    const py = expected[actor] ?? [], js = actual[actor] ?? []
    for (let i = 0; i < Math.max(py.length, js.length); i++) {
      rows++
      if (!isDeepStrictEqual(py[i], js[i])) {
        differences.push({ actor, index: i, python: py[i] ?? null, js: js[i] ?? null })
      }
    }
  }
  return { keys, rows, differences }
}

for await (const line of createInterface({ input: process.stdin })) {
  const { path, expected } = JSON.parse(line)
  try {
    const { conversions } = deriveFromSlp(readFileSync(path))
    console.log(JSON.stringify(expected ? compare(expected, conversions) : {}))
  } catch (error) {
    console.log(JSON.stringify({ error: error.message }))
  }
}
