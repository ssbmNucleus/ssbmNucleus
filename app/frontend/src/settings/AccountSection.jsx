import { useEffect, useState } from 'react'
import { playHoverSound, playSound } from '../shared/audio/sounds'
import { getAccount, onAccountChange, signIn, signOut, REGISTER_URL, RESET_PASSWORD_URL } from '../shared/account/account'
import { clearPatreonToken, buildPatreonAuthorizeUrl, openExternal, openPatreonMembership } from '../shared/account/entitlement'
import { useEntitlement } from '../shared/account/useEntitlement'
import { patreonMembershipLabel, isPatreonNonMember } from '../shared/account/membershipLabel'
import { cloudPlan, isCloudPaid } from '../shared/account/cloudPlan'
import PatreonIcon from '../shared/account/PatreonIcon'
import { NUCLEOME_ENABLED } from '../shared/config/features'
import { api } from '../shared/transport/api'
import { discordAfterPollFailure } from './discordState'
import './AccountSection.css'

const DISCORD_API = '/api/account/discord'

// Discord's controller-face mark, simplified
const DiscordIcon = props => (
  <svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor" aria-hidden="true" {...props}>
    <path d="M19.6 5.3A16 16 0 0 0 15.7 4l-.5 1a15 15 0 0 0-6.4 0l-.5-1a16 16 0 0 0-3.9 1.3C2 9 1.4 12.6 1.7 16.1A16 16 0 0 0 6.5 18.6l1-1.5a10 10 0 0 1-1.6-.8l.4-.3a11.5 11.5 0 0 0 11.4 0l.4.3-1.6.8 1 1.5a16 16 0 0 0 4.8-2.5c.4-4-.7-7.6-2.7-10.8ZM8.7 14c-.9 0-1.7-.9-1.7-2s.8-2 1.7-2 1.7.9 1.7 2-.8 2-1.7 2Zm6.6 0c-.9 0-1.7-.9-1.7-2s.8-2 1.7-2 1.7.9 1.7 2-.8 2-1.7 2Z" />
  </svg>
)

export default function AccountSection({ active = true }) {
  const [account, setAccount] = useState(null)
  const [checking, setChecking] = useState(true)
  const ent = useEntitlement(active && NUCLEOME_ENABLED)
  const [identifier, setIdentifier] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [showEmail, setShowEmail] = useState(false)
  const [avatarFailed, setAvatarFailed] = useState(false)
  const [patreonAvatarFailed, setPatreonAvatarFailed] = useState(false)
  // Discord: the BACKEND owns that session (publishing and bug reports use
  // it), so this row just mirrors GET /api/account/discord.
  const [discord, setDiscord] = useState(undefined) // undefined = loading; null = unreachable
  const [discordAvatarFailed, setDiscordAvatarFailed] = useState(false)

  // Fresh session -> email hidden again, avatars retried.
  useEffect(() => {
    setShowEmail(false)
    setAvatarFailed(false)
    setPatreonAvatarFailed(false)
  }, [account?.id])

  // Another Discord account (or a new avatar) gets its own image attempt.
  useEffect(() => { setDiscordAvatarFailed(false) }, [discord?.account?.user_id, discord?.account?.avatar_url])

  useEffect(() => {
    if (!active) return
    let mounted = true
    getAccount()
      .then(value => { if (mounted) setAccount(value) })
      .catch(() => {})
      .finally(() => { if (mounted) setChecking(false) })
    const unsubscribe = onAccountChange(value => { if (mounted) setAccount(value) })
    return () => { mounted = false; unsubscribe() }
  }, [active])

  const refreshDiscord = () =>
    api.get(DISCORD_API)
      .then(d => {
        setDiscord({ account: d.account, auth: d.auth })
        // App.jsx mirrors this account for the Upload tab.
        window.dispatchEvent(new Event('discord-account-changed'))
      })
      // A failed poll during a sign-in keeps the pending state, which is what
      // keeps polling; otherwise the row would vanish until the next focus.
      .catch(() => setDiscord(discordAfterPollFailure))

  useEffect(() => {
    if (!active || !NUCLEOME_ENABLED) return undefined
    refreshDiscord()
    // The OAuth hop happens in the system browser; re-check on focus, and
    // poll while a sign-in is in flight so the row flips on its own.
    window.addEventListener('focus', refreshDiscord)
    const t = setInterval(() => {
      if (document.hidden) return
      setDiscord(d => { if (d?.auth?.state === 'pending') refreshDiscord(); return d })
    }, 2000)
    return () => { window.removeEventListener('focus', refreshDiscord); clearInterval(t) }
  }, [active])

  const discordSignIn = async () => {
    playSound('boop')
    try {
      const d = await api.post(`${DISCORD_API}/start`)
      if (d.url && window.electron?.openExternal) window.electron.openExternal(d.url)
      setDiscord({ account: d.account, auth: d.auth })
    } catch (err) {
      setError(err.message || 'Could not start the Discord sign-in')
    }
  }

  const discordSignOut = async () => {
    playSound('back')
    try {
      const d = await api.post(`${DISCORD_API}/signout`)
      setDiscord({ account: d.account, auth: d.auth })
      window.dispatchEvent(new Event('discord-account-changed'))
    } catch { /* the next refresh tells the truth */ }
  }

  const submit = async event => {
    event.preventDefault()
    if (busy || !identifier.trim() || !password) return
    setBusy(true)
    setError('')
    try {
      await signIn(identifier, password)
      setIdentifier('')
      setPassword('')
      playSound('start')
    } catch (err) {
      setError(err.message || 'Sign-in failed')
      playSound('back')
    } finally {
      setBusy(false)
    }
  }

  const handleSignOut = async () => {
    playSound('back')
    try { await signOut() } catch { /* session already gone */ }
  }

  // Only the NOT-linked branch of the row renders this now, so the linked
  // cases are just fallbacks for a check that hasn't landed yet.
  const entLabel = ent === undefined ? 'Checking…'
    : ent?.linked ? `Linked as ${ent.patreon_name || 'your Patreon'}`
    : ent?.checkFailed ? 'Patreon check failed'
    : 'Not linked'

  // Patreon PFP, once the ai-entitlement edge fn forwards Patreon's image_url
  // (defensive on field name); falls back to the name's initial like the
  // Nucleus avatar does.
  const patreonAvatar = ent?.patreon_avatar_url || ent?.patreon_thumb_url || ent?.patreon_image_url || ''
  const lapsed = cloudPlan(ent).state === 'lapsed'

  // A Nucleus (ssbmnucleus.net) account and Discord do the same job: either
  // one unlocks the Upload tab (App.jsx uploadAccount). So they are one
  // sign-in: both ways while signed out, only the account in use after.
  // The Discord session lives in the backend (shared/account); publishing and
  // bug reports use it, and this card mirrors it.
  const discordOffered = NUCLEOME_ENABLED && discord !== null
  const discordAccount = discordOffered ? discord?.account || null : null
  const signedIn = !!account || !!discordAccount
  const checkingSignIn = checking || (discordOffered && discord === undefined)

  return (
    <section className="settings-section account-section">
      <h3>Account</h3>

      {/* Row 1 — sign-in for Upload: the Nucleus account or Discord */}
      <div className="account-provider">
        <span className="account-provider-label">{signedIn ? 'Signed in' : 'Sign in'}</span>
        {checkingSignIn ? (
          <p className="section-description">Checking session…</p>
        ) : signedIn ? (
          <>
            {account && (
              <div className="account-signed-in">
                <div className="account-avatar">
                  {account.avatarUrl && !avatarFailed ? (
                    <img src={account.avatarUrl} alt="" onError={() => setAvatarFailed(true)} />
                  ) : (
                    (account.username || '?')[0].toUpperCase()
                  )}
                </div>
                <div className="account-identity">
                  <strong>{account.username}</strong>
                  <button
                    type="button"
                    className="account-email"
                    title={showEmail ? 'Click to hide your email' : 'Click to show your email'}
                    onClick={() => setShowEmail(current => !current)}
                  >
                    {showEmail ? account.email : 'Show email'}
                  </button>
                </div>
                <button type="button" className="account-signout" onMouseEnter={playHoverSound} onClick={handleSignOut}>
                  Sign out
                </button>
              </div>
            )}
            {discordAccount && (
              <div className="account-discord-provider">
                <div className="account-signed-in">
                  <div className="account-avatar account-discord-avatar">
                    {discordAccount.avatar_url && !discordAvatarFailed ? (
                      <img src={discordAccount.avatar_url} alt="" referrerPolicy="no-referrer" onError={() => setDiscordAvatarFailed(true)} />
                    ) : (
                      (discordAccount.username || 'D')[0].toUpperCase()
                    )}
                  </div>
                  <div className="account-identity">
                    <strong>{discordAccount.username || 'Discord'}</strong>
                    <span className="account-patreon-sub">
                      {discordAccount.discord_username ? `Discord · @${discordAccount.discord_username}` : 'Signed in with Discord'}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="account-signout"
                    title="Sign out of Discord in this app"
                    onMouseEnter={playHoverSound}
                    onClick={discordSignOut}
                  >
                    Sign out
                  </button>
                </div>
              </div>
            )}
          </>
        ) : (
          <>
            <p className="section-description">
              {discordOffered
                ? 'Sign in to publish from the Upload tab, with your ssbmnucleus.net account or with Discord. Either one is enough.'
                : 'Sign in with your ssbmnucleus.net account to publish from the Upload tab.'}
            </p>
            <form className="account-form" onSubmit={submit}>
              <input
                value={identifier}
                onChange={event => setIdentifier(event.target.value)}
                placeholder="Username or email"
                autoComplete="username"
              />
              <input
                type="password"
                value={password}
                onChange={event => setPassword(event.target.value)}
                placeholder="Password"
                autoComplete="current-password"
              />
              {error && <p className="account-error">{error}</p>}
              <button
                type="submit"
                className="account-signin"
                disabled={busy || !identifier.trim() || !password}
                onMouseEnter={playHoverSound}
              >
                {busy ? 'Signing in…' : 'Sign In'}
              </button>
            </form>
            <p className="account-links">
              <button type="button" onClick={() => openExternal(REGISTER_URL)}>Create an account</button>
              <span>&middot;</span>
              <button type="button" onClick={() => openExternal(RESET_PASSWORD_URL)}>Forgot password?</button>
            </p>
            {discordOffered && (
              <>
                <div className="account-or" role="separator"><span>or</span></div>
                <div className="account-discord-provider">
                  <div className="account-provider-body">
                    <span className="account-patreon-status">
                      {discord?.auth?.state === 'pending' ? 'Waiting for Discord in your browser…'
                        : discord?.auth?.state === 'error' ? `Sign-in failed: ${discord.auth.error}`
                          : 'No ssbmnucleus.net account needed'}
                    </span>
                    <button
                      type="button"
                      className="account-discord-btn"
                      disabled={discord?.auth?.state === 'pending'}
                      onMouseEnter={playHoverSound}
                      onClick={discordSignIn}
                    >
                      <DiscordIcon /> Sign in with Discord
                    </button>
                  </div>
                </div>
              </>
            )}
          </>
        )}
      </div>

      {NUCLEOME_ENABLED && <>
      {/* Row 2 — Patreon: mirrors the Nucleus account row (avatar + name).
          Keyed on `linked`, NOT `active`: a free ($0) account is a real
          sign-in that shares single replays, so showing it the "Link Patreon"
          button would tell a signed-in user they were signed out. The paid
          tier (isCloudPaid, not AI `active`) only decides the tier sub-label
          and which button sits next to it. */}
      <div className="account-provider account-patreon-provider">
        <span className="account-provider-label"><PatreonIcon /> Patreon</span>
        {ent?.linked ? (
          <div className="account-signed-in">
            <div className="account-avatar account-patreon-avatar">
              {patreonAvatar && !patreonAvatarFailed ? (
                <img src={patreonAvatar} alt="" onError={() => setPatreonAvatarFailed(true)} />
              ) : (
                (ent.patreon_name || 'P')[0].toUpperCase()
              )}
            </div>
            <div className="account-identity">
              <strong>{ent.patreon_name || 'Patreon'}</strong>
              <span className="account-patreon-sub">{patreonMembershipLabel(ent)}</span>
            </div>
            <button
              type="button"
              className="account-signout"
              title={isCloudPaid(ent)
                ? 'Open your membership on Patreon (change or upgrade your tier)'
                : lapsed ? 'Renew your Patreon membership' : isPatreonNonMember(ent)
                  ? "Join sc00p's Patreon for free (not just Follow), then Re-link so Nucleus sees it"
                  : 'See the Patreon tiers ($5/month and up adds your whole library on your phone)'}
              onMouseEnter={playHoverSound}
              onClick={() => { playSound('boop'); openPatreonMembership() }}
            >
              {isCloudPaid(ent) ? 'Manage' : lapsed ? 'Renew' : isPatreonNonMember(ent) ? 'Join free' : 'View tiers'}
            </button>
            {/* Re-link without signing out: patreon-link re-reads the membership
                and mints a new token (the old one keeps working for a while). */}
            <button
              type="button"
              className="account-signout"
              title="Link Patreon again to refresh your membership (no need to sign out)"
              onMouseEnter={playHoverSound}
              onClick={() => { playSound('boop'); openExternal(buildPatreonAuthorizeUrl()) }}
            >
              Re-link
            </button>
            <button
              type="button"
              className="account-signout"
              title="Sign out of Patreon in this app (re-link any time)"
              onMouseEnter={playHoverSound}
              onClick={() => {
                playSound('back')
                clearPatreonToken()
              }}
            >
              Sign out
            </button>
          </div>
        ) : (
          <div className="account-provider-body">
            <span className="account-patreon-status" title={entLabel}>{entLabel}</span>
            <div className="account-provider-actions">
              <button type="button" className="account-signout" onMouseEnter={playHoverSound}
                onClick={() => { playSound('boop'); openPatreonMembership() }}>
                View tiers
              </button>
              <button
                type="button"
                className="account-patreon-btn"
                onMouseEnter={playHoverSound}
                onClick={() => {
                  playSound('boop')
                  openExternal(buildPatreonAuthorizeUrl())
                }}
              >
                <PatreonIcon /> Link Patreon
              </button>
            </div>
          </div>
        )}
      </div>

      </>}
    </section>
  )
}
