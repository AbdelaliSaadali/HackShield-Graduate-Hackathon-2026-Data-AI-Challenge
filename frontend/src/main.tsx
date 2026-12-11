import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { client } from './api.ts'
import type { Api } from './api.ts'
import { canAudit, canReview, canSubmit, label } from './model.ts'
import type { User } from './types.ts'
import { ErrorNotice, Icon, Status } from './ui.tsx'
import { Dashboard } from './dashboard.tsx'
import { IntakePage } from './submission.tsx'
import { ClaimPage } from './investigation.tsx'
import { Queue, SystemAudit } from './review.tsx'
import './styles.css'

function SignIn({ onLogin, expired }: { onLogin: (token: string, user: User) => void; expired: boolean }) {
  const [error, setError] = useState<unknown>()
  const [busy, setBusy] = useState(false)
  const signingIn = useRef(false)
  useEffect(() => { document.title = 'Sign in | VeriClaim' }, [])
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (signingIn.current) return
    const data = new FormData(event.currentTarget)
    signingIn.current = true
    setBusy(true)
    setError(undefined)
    try {
      const token = await client().login(String(data.get('username')).trim(), String(data.get('password')))
      const user = await client(token.access_token).me()
      onLogin(token.access_token, user)
    } catch (reason) {
      setError(reason)
    } finally {
      signingIn.current = false
      setBusy(false)
    }
  }
  return <main className="login-layout">
    <div className="login-intro">
      <a className="wordmark" href="#/claims">Veri<span>Claim</span></a>
      <div><h1>Claims workbench</h1><p>Automobile claim intake, assessment, and review.</p></div>
      <small>Admins7 / AXA HackShield 2026</small>
    </div>
    <section className="login-form" aria-labelledby="signin">
      <form onSubmit={submit} className="stack">
        <div><h2 id="signin">Sign in</h2><p className="subtle">Use your VeriClaim account.</p></div>
        {expired && <p role="status" className="inline-message">Your session expired. Sign in to continue.</p>}
        {error != null && <ErrorNotice error={error} />}
        <label>Username<input autoComplete="username" name="username" required maxLength={48} /></label>
        <label>Password<input autoComplete="current-password" name="password" type="password" required maxLength={256} /></label>
        <button className="button primary" type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form>
    </section>
  </main>
}

function Shell({ api, user, signOut }: { api: Api; user: User; signOut: () => void }) {
  const [route, setRoute] = useState(location.hash.slice(1) || '/claims')
  const [ready, setReady] = useState<string>()
  const main = useRef<HTMLElement>(null)
  useEffect(() => {
    const onHash = () => setRoute(location.hash.slice(1) || '/claims')
    addEventListener('hashchange', onHash)
    return () => removeEventListener('hashchange', onHash)
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    const check = () => void api.ready(controller.signal)
      .then(() => setReady('ready')).catch(() => { if (!controller.signal.aborted) setReady('offline') })
    check()
    const timer = window.setInterval(check, 15000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [api])
  const [path] = route.split('?')
  useEffect(() => {
    main.current?.focus({ preventScroll: true })
    window.scrollTo(0, 0)
  }, [path])
  const inReview = new URLSearchParams(route.split('?')[1]).get('view') === 'review'
  const claimId = path.match(/^\/claims\/(CLM-[A-Z0-9-]{1,40})$/)?.[1]
  const nav = [
    { href: '/claims', name: 'Claims', icon: 'claims' as const, show: true },
    { href: '/review', name: 'Review queue', icon: 'review' as const, show: canReview(user.role) },
    { href: '/audit', name: 'Audit', icon: 'audit' as const, show: canAudit(user.role) },
  ].filter((item) => item.show)
  let page
  if (claimId) page = <ClaimPage key={claimId} id={claimId} api={api} user={user} />
  else if (path === '/new' && canSubmit(user.role)) page = <IntakePage api={api} />
  else if (path === '/review' && canReview(user.role)) page = <Queue api={api} role={user.role} />
  else if (path === '/audit' && canAudit(user.role)) page = <SystemAudit api={api} />
  else if (path === '/claims') page = <Dashboard api={api} role={user.role} route={route} />
  else page = <section className="empty"><h1>Page unavailable</h1><a href="#/claims">Back to claims</a></section>

  return <div className="shell">
    <a className="skip-link" href="#main" onClick={(event) => { event.preventDefault(); main.current?.focus() }}>Skip to content</a>
    <aside className="side">
      <div className="identity"><a href="#/claims" className="wordmark">Veri<span>Claim</span></a><small>Claims workbench</small></div>
      <nav aria-label="Main navigation">
        {nav.map((item) => {
          const active = path === item.href || (item.href === '/claims' && ((claimId && !inReview) || path === '/new'))
            || (item.href === '/review' && claimId && inReview)
          return <a key={item.href} href={`#${item.href}`} aria-current={active ? 'page' : undefined}>
            <Icon name={item.icon} />{item.name}
          </a>
        })}
      </nav>
      <div className="side-footer"><span>Admins7</span><span>HackShield 2026</span></div>
    </aside>
    <div className="workspace">
      <header className="topbar">
        <span className="workspace-name">Automobile claims</span>
        <div className="account">
          {ready && <span className="service"><Status value={ready} /></span>}
          <div className="account-name"><strong>{user.username}</strong><span>{label(user.role)}</span></div>
          <button type="button" className="button signout" onClick={signOut} aria-label="Sign out"><Icon name="exit" /><span>Sign out</span></button>
        </div>
      </header>
      <main id="main" ref={main} tabIndex={-1}>{page}</main>
    </div>
  </div>
}

function App() {
  const [session, setSession] = useState<{ token: string; user: User }>()
  const [expired, setExpired] = useState(false)
  const activeToken = useRef<string | undefined>(undefined)
  const token = session?.token
  const api = useMemo(() => client(token, () => {
    if (activeToken.current !== token) return
    activeToken.current = undefined
    setSession(undefined)
    setExpired(true)
  }), [token])
  if (!session) return <SignIn expired={expired} onLogin={(token, user) => {
    setExpired(false)
    activeToken.current = token
    setSession({ token, user })
  }} />
  return <Shell key={session.user.user_id} api={api} user={session.user} signOut={() => {
    activeToken.current = undefined
    setSession(undefined)
    setExpired(false)
    void client(session.token).logout().catch(() => {})
  }} />
}

createRoot(document.getElementById('root')!).render(<App />)
