/**
 * AccountLine - the Slippi account the games sign in with, as a dropdown under "Your games": the
 * current account, the other accounts Play remembers (switch to one, or forget it), and "Add an
 * account...", which says how another account gets here and looks again (usePlayAccounts,
 * playAccounts.js). Switching is off while a game runs. Names and connect codes only.
 */
import { useRef, useState } from 'react'
import { playHoverSound } from '../shared/audio/sounds'
import { useClickOutside } from '../shared/hooks/useClickOutside'
import { ADD_ACCOUNT, ADD_HELP, NO_ACCOUNT, accountMenu } from './playAccounts'
import { usePlayAccounts } from './usePlayAccounts'

function Chevron() {
  return (
    <svg className="play-account-chevron" viewBox="0 0 12 12" width="12" height="12" aria-hidden="true">
      <path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" strokeWidth="1.6"
        strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function Code({ code }) {
  return code ? <span className="play-account-code">{code}</span> : null
}

function CheckAgain({ accounts }) {
  return (
    <>
      <button type="button" className="play-link" disabled={accounts.working} onClick={accounts.check}>
        {accounts.working ? 'Checking...' : 'Check again'}
      </button>
      {accounts.checked && <p className="play-account-note" role="status">{accounts.checked}</p>}
    </>
  )
}

export default function AccountLine({ visible = true, running = false }) {
  const accounts = usePlayAccounts(visible, running)
  const [open, setOpen] = useState(false)
  const [adding, setAdding] = useState(false)
  const ref = useRef(null)
  const close = () => { setOpen(false); setAdding(false); accounts.clearNotes() }
  useClickOutside(ref, open, close)
  const menu = accountMenu(accounts.data, { running, working: accounts.working })

  if (menu.state === 'loading') return <p className="play-account" aria-busy="true">&nbsp;</p>

  if (menu.state === 'none') {
    return (
      <div className="play-account play-account--none">
        <p>{NO_ACCOUNT}</p>
        <CheckAgain accounts={accounts} />
      </div>
    )
  }

  const choose = async (id) => {
    if (await accounts.choose(id)) close()     // like the Slippi Launcher's own list; a refusal stays open to be read
  }

  return (
    <div className="play-account play-account-switch" ref={ref}>
      <button type="button" className="play-account-button" aria-haspopup="menu" aria-expanded={open}
        aria-label={menu.current ? `Slippi account: ${menu.current.name}. Switch account` : 'Choose a Slippi account'}
        onMouseEnter={playHoverSound} onClick={() => (open ? close() : setOpen(true))}>
        <span>Slippi:</span>
        {menu.current
          ? <><strong>{menu.current.name}</strong><Code code={menu.current.code} /></>
          : <strong>Choose an account</strong>}
        <Chevron />
      </button>
      {open && (
        <div className="play-account-list" role="menu" aria-label="Slippi accounts">
          {menu.reason && <p className="play-account-note play-account-note--busy">{menu.reason}</p>}
          {accounts.error && <p className="play-account-note play-account-note--error" role="alert">{accounts.error}</p>}
          {menu.current && (
            <div className="play-account-row play-account-row--current" role="menuitemradio" aria-checked="true">
              <span className="play-account-check" aria-hidden="true">✓</span>
              <span className="play-account-name">{menu.current.name}</span>
              <Code code={menu.current.code} />
            </div>
          )}
          {menu.others.map((account) => (
            <div className="play-account-row" key={account.id}>
              <button type="button" role="menuitemradio" aria-checked="false" className="play-account-pick"
                disabled={!menu.canSwitch} title={menu.reason || `Play as ${account.name}`}
                onClick={() => choose(account.id)}>
                <span className="play-account-check" aria-hidden="true" />
                <span className="play-account-name">{account.name}</span>
                <Code code={account.code} />
              </button>
              <button type="button" className="play-account-forget" disabled={accounts.working}
                aria-label={`Forget ${account.name}`} title="Forget this account"
                onClick={() => accounts.forget(account)}>
                Forget
              </button>
            </div>
          ))}
          <div className="play-account-divider" role="separator" />
          <button type="button" role="menuitem" className="play-account-pick play-account-pick--add"
            aria-expanded={adding} onClick={() => setAdding(!adding)}>
            {ADD_ACCOUNT}
          </button>
          {adding && (
            <div className="play-account-add">
              <p>{ADD_HELP}</p>
              <CheckAgain accounts={accounts} />
            </div>
          )}
        </div>
      )}
    </div>
  )
}
