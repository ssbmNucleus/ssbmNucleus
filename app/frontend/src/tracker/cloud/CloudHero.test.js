import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { transformSync } from 'esbuild'
import React from 'react'
import * as jsx from 'react/jsx-runtime'
import { renderToStaticMarkup } from 'react-dom/server'
import { cloudPlan } from '../../shared/account/cloudPlan.js'
import { formatMembershipDay } from '../../shared/account/membershipLabel.js'
import { relativeTime } from './relativeTime.js'

const sounds = { playSound() {}, playHoverSound() {} }

function loadComponent(file, dependencies) {
  const source = readFileSync(new URL(file, import.meta.url), 'utf8')
  const { code } = transformSync(source, { loader: 'jsx', jsx: 'automatic', format: 'cjs',
    define: { 'import.meta.glob': 'fixtureGlob' } })
  const module = { exports: {} }
  const imports = { react: React, 'react/jsx-runtime': jsx, '../../shared/audio/sounds': sounds, ...dependencies }
  new Function('require', 'module', 'exports', 'fixtureGlob', code)(name => {
    assert.ok(Object.hasOwn(imports, name), `Unstubbed dependency ${name}`)
    return imports[name]
  }, module, module.exports, () => ({}))
  return module.exports.default
}

const PhonePairing = loadComponent('./PhonePairing.jsx', {
  '../../shared/config/config': { BACKEND_URL: '' }, '../../shared/transport/api': { api: {} },
  './cloudErrors': {}, './cloudAccount': {}, './relativeTime': { relativeTime },
})
const CloudHero = loadComponent('./CloudHero.jsx', {
  '../../shared/account/entitlement': { openPatreonMembership() {}, recheckEntitlement() {} },
  '../../shared/account/membershipLabel': { formatMembershipDay }, './PhonePairing': PhonePairing, './CloudHero.css': {},
})
const paid = { linked: true, active: true, source: 'patreon', tier_multiplier: 2.4 }
const render = (ent, devices = []) => renderToStaticMarkup(React.createElement(CloudHero, {
  plan: cloudPlan(ent, { hasPairedPhone: devices.length > 0 }), devices, configured: true, onOpenAccount() {},
}))

test('free members see the Account link and pledge refresh', () => {
  const html = render({ linked: true, active: false, membership_class: 'free' })
  assert.match(html, /Open Account settings/)
  assert.match(html, /Already pledged\? Check again/)
  assert.doesNotMatch(html, /Phone name/)
})

test('paid members see their tier and the phone setup instructions', () => {
  const html = render(paid)
  assert.match(html, /Nucleotide \(\$10\/month\)/)
  assert.match(html, /Scan pairing code/)
})

test('members in their grace period can renew and still pair a phone', () => {
  const html = render({ ...paid, grace: true, paid_through: '2030-06-15T12:00:00' })
  assert.match(html, /paid up until/)
  assert.match(html, /Renew on Patreon/)
  assert.match(html, /aria-label="Phone name"/)
})

test('expired members can renew and remove an existing phone', () => {
  const html = render({ linked: true, active: false, patron_status: 'former_patron' }, [{ id: 'phone', label: 'Test phone' }])
  assert.match(html, /Your membership ended/)
  assert.match(html, /Test phone/)
  assert.match(html, /Revoke/)
  assert.doesNotMatch(html, /Phone name/)
})

test('paid phone pairing renders the name input and pair action', () => {
  const html = render(paid)
  assert.match(html, /aria-label="Phone name"/)
  assert.match(html, /<button[^>]*>Pair your phone<\/button>/)
})
