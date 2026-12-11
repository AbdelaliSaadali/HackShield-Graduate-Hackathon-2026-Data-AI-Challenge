import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ApiError } from './api.ts'
import { label } from './model.ts'

type IconName = 'claims' | 'review' | 'audit' | 'add' | 'exit' | 'chevron' | 'refresh' | 'search' | 'back' | 'file' | 'layers'
const paths: Record<IconName, ReactNode> = {
  claims: <><path d="M7 3h10l3 3v15H4V3h3Z"/><path d="M8 9h8M8 13h8M8 17h5"/></>,
  review: <><rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2h6v2M8 12l2 2 5-5m-7 8h7"/></>,
  audit: <><path d="m12 3 8 3v5c0 4-4 8-8 10-4-2-8-6-8-10V6l8-3Z"/><path d="m9 11 2 2 4-4"/></>,
  add: <path d="M12 5v14M5 12h14"/>,
  exit: <><path d="M10 4H5v16h5M8 12h12m-4-4 4 4-4 4"/></>,
  chevron: <path d="m9 6 6 6-6 6"/>,
  refresh: <><path d="M20 10a8 8 0 0 0-14-4L4 8m0-4v4h4m-4 6a8 8 0 0 0 14 4l2-2m0 4v-4h-4"/></>,
  search: <><circle cx="10" cy="10" r="5.5"/><path d="m14 14 5 5"/></>,
  back: <path d="m11 6-6 6 6 6M5 12h14"/>,
  file: <><path d="M6 3h8l4 4v14H6zM14 3v5h4M9 13h6m-6 4h6"/></>,
  layers: <><path d="m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5"/></>,
}

export function Icon({ name }: { name: IconName }) {
  return <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>
}

export function Status({ value }: { value?: string | null }) {
  const tones: Record<string, string> = {
    covered: 'positive', completed: 'positive', passed: 'positive', ready: 'positive', consistent: 'positive',
    resolved: 'positive', succeeded: 'positive', automatic: 'positive', low: 'positive',
    awaiting_review: 'caution', needs_human_review: 'caution', information_requested: 'caution', human_review: 'caution',
    undetermined: 'caution', ambiguous: 'caution', open: 'caution', medium: 'caution',
    fraud_review: 'critical', high: 'critical', inconsistent: 'critical', rejected: 'critical',
    dead: 'critical', failed: 'critical', technical_failure: 'critical', invalid_input: 'critical',
  }
  return <span className={`status ${value ? tones[value] ?? '' : ''}`}>{value && <i aria-hidden="true" />}{label(value)}</span>
}

export function Notice({ children, error = false }: { children: ReactNode; error?: boolean }) {
  return <div className={`notice ${error ? 'notice-error' : ''}`} role={error ? 'alert' : 'status'}>{children}</div>
}

export function ErrorNotice({ error, retry }: { error: unknown; retry?: () => void }) {
  const message = error instanceof ApiError ? error.message : 'Could not reach VeriClaim. Check that the local stack is running.'
  return <Notice error>
    <div><strong>{message}</strong>{error instanceof ApiError && error.requestId && <p className="small subtle">Request {error.requestId}</p>}</div>
    {retry && <button type="button" className="button secondary" onClick={retry}>Try again</button>}
  </Notice>
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><strong>{title}</strong>{children && <div className="subtle">{children}</div>}</div>
}

export function Loading({ children = 'Loading records…' }: { children?: ReactNode }) {
  return <div className="loading" role="status" aria-live="polite">{children}</div>
}

export function useResource<T>(load: (signal: AbortSignal) => Promise<T>, refreshEvery?: number) {
  const [data, setData] = useState<T>()
  const [error, setError] = useState<unknown>()
  const current = useRef<AbortController | null>(null)
  const reload = useCallback(() => {
    current.current?.abort()
    const controller = new AbortController()
    current.current = controller
    setError(undefined)
    void load(controller.signal).then((value) => {
      if (!controller.signal.aborted) setData(value)
    }).catch((reason: unknown) => {
      if (!controller.signal.aborted) setError(reason)
    })
  }, [load])
  useEffect(() => {
    reload()
    return () => current.current?.abort()
  }, [reload])
  useEffect(() => {
    if (!refreshEvery) return
    const interval = window.setInterval(() => {
      if (document.visibilityState === 'visible') reload()
    }, refreshEvery)
    return () => window.clearInterval(interval)
  }, [reload, refreshEvery])
  return { data, error, reload }
}

export function PageHeading({ title, description, actions }: { title: string; description?: string; actions?: ReactNode }) {
  return <header className="page-heading"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{actions && <div className="actions">{actions}</div>}</header>
}
