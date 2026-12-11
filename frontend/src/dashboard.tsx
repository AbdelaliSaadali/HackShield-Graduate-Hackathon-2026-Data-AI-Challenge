import { useCallback, useEffect, useState } from 'react'
import type { Api } from './api.ts'
import type { Claim, Decision, Role } from './types.ts'
import { canSubmit, claimLink, countClaims, date, label, money, processing, staff, waiting } from './model.ts'
import { Empty, ErrorNotice, Icon, Loading, PageHeading, Status, useResource } from './ui.tsx'

type Filter = 'all' | 'review' | 'automatic' | 'fraud' | 'processing'
const filterLabels: Record<Filter, string> = { all: 'All claims', review: 'Awaiting review', automatic: 'Automatic', fraud: 'Fraud review', processing: 'Processing' }

function getFilter(role: Role): Filter {
  const filter = new URLSearchParams(location.hash.split('?')[1]).get('filter')
  if (!filter || !Object.hasOwn(filterLabels, filter) || (filter === 'fraud' && !staff(role))) return 'all'
  return filter as Filter
}

function useDecisions(api: Api, rows?: Claim[]) {
  const [data, setData] = useState<ReadonlyMap<string, Decision>>(new Map())
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    if (!rows) return
    const request = new AbortController()
    const entries = new Map<string, Decision>()
    setFailed(false)
    const fetchBatches = async () => {
      for (let index = 0; index < rows.length && !request.signal.aborted; index += 8) {
        const outcomes = await Promise.allSettled(rows.slice(index, index + 8).map((row) =>
          api.decision(row.claim_id, request.signal)))
        if (request.signal.aborted) return
        for (const outcome of outcomes) {
          if (outcome.status === 'fulfilled') entries.set(outcome.value.claim_id, outcome.value)
          else setFailed(true)
        }
        setData(new Map(entries))
      }
      if (rows.length === 0) setData(new Map())
    }
    void fetchBatches()
    return () => request.abort()
  }, [api, rows])
  return { decisions: data, failed }
}

export function Dashboard({ api, role, route }: { api: Api; role: Role; route: string }) {
  const [query, setQuery] = useState('')
  const [live, setLive] = useState(false)
  const load = useCallback((signal: AbortSignal) => api.claims(signal), [api])
  const { data, error, reload } = useResource(load, live ? 3500 : undefined)
  const { decisions, failed } = useDecisions(api, data)
  const filter = getFilter(role)
  const rows = data ?? []
  const counts = countClaims(rows, new Map(decisions), role)
  useEffect(() => setLive(data?.some((row) => processing(row.status)) ?? false), [data])
  useEffect(() => { document.title = 'Claims overview | VeriClaim' }, [route])
  const filterItems: { key: Filter; name: string; count: number | null }[] = [
    { key: 'all', name: 'Visible claims', count: counts.total },
    { key: 'review', name: 'Awaiting review', count: counts.review },
    { key: 'automatic', name: 'Processed automatically', count: counts.automatic },
    { key: 'fraud', name: 'Fraud review', count: counts.fraud },
    { key: 'processing', name: 'In progress', count: counts.processing },
  ]
  const matching = rows.filter((row) => {
    const decision = decisions.get(row.claim_id)
    const term = query.trim().toLowerCase()
    const matchesSearch = !term || [row.claim_id, row.policy_id_declared].some((value) => value.toLowerCase().includes(term))
    if (!matchesSearch) return false
    if (filter === 'review') return waiting(row.status)
    if (filter === 'automatic') return decision?.route === 'automatic'
    if (filter === 'fraud') return waiting(row.status) && decision?.route === 'fraud_review'
    if (filter === 'processing') return processing(row.status)
    return true
  })
  const complete = rows.every((row) => decisions.has(row.claim_id))
  const filterDependent = ['automatic', 'fraud'].includes(filter)

  return <>
    <PageHeading title="Claims overview" description="Track submitted claims, processing outcomes, and cases that need attention." actions={
      <>
        <button type="button" className="button secondary" onClick={reload}><Icon name="refresh" /> Refresh</button>
        {canSubmit(role) && <a className="button primary" href="#/new"><Icon name="add" /> New claim</a>}
      </>
    } />
    {error != null && <ErrorNotice error={error} retry={reload} />}
    {!data && !error && <Loading>Loading claims…</Loading>}
    {data && <>
      <section className="metrics" aria-label="Claim counts">
        {filterItems.filter((item) => item.count !== null).map((item) => {
          const requiresDecisions = item.key === 'automatic' || item.key === 'fraud'
          return <a key={item.key} className={`metric ${filter === item.key ? 'selected' : ''}`}
            aria-current={filter === item.key ? 'true' : undefined} href={`#/claims?filter=${item.key}`}>
            <span>{item.name}</span>
            <strong>{requiresDecisions && !complete ? '—' : item.count}</strong>
          </a>
        })}
      </section>
      <section className="surface ledger" aria-labelledby="claims-table-title">
        <div className="section-head">
          <div><h2 id="claims-table-title">{filter === 'all' ? 'Recent claims' : filterLabels[filter]}</h2>
          <p>{data.length === 200 ? 'Latest 200 visible claims. Older claims may be omitted.' : 'Claims visible to your account, newest first.'}</p></div>
          <label className="search"><Icon name="search" /><span className="sr-only">Search claims</span>
            <input type="search" placeholder="Claim or policy ID" value={query} onChange={(event) => setQuery(event.target.value)} />
          </label>
        </div>
        {failed && <p role="status" className="inline-message">Some decisions could not be loaded. Refresh to retry.</p>}
        {filterDependent && !complete && !failed ? <Loading>Loading processing routes…</Loading>
          : matching.length === 0 ? <Empty title={rows.length ? 'No matching claims' : 'No claims yet'}>
            {rows.length ? 'Clear your search or select a different count.' : canSubmit(role) ? <a href="#/new">Submit a claim</a> : 'Claims appear here when they are visible to your role.'}
          </Empty> : <table className="claim-table">
          <thead><tr><th scope="col">Claim / policy</th><th scope="col">Status</th><th scope="col">Decision</th><th scope="col">Submitted</th><th scope="col" className="amount">Eligible amount</th><th scope="col"><span className="sr-only">Open claim</span></th></tr></thead>
          <tbody>{matching.map((row) => {
            const decision = decisions.get(row.claim_id)
            return <tr key={row.claim_id}>
              <th scope="row"><a className="claim-id" href={claimLink(row.claim_id)}>{row.claim_id}</a><span className="block subtle small">{row.policy_id_declared}</span></th>
              <td data-label="Status"><Status value={row.status} />{staff(role) && decision?.route && <span className="block subtle small">{label(decision.route)}</span>}</td>
              <td data-label="Decision"><span>{label(decision?.decision)}</span>{decision?.source === 'human_review' && <span className="block subtle small">Human decision</span>}</td>
              <td data-label="Submitted"><time dateTime={row.created_at}>{date(row.created_at)}</time></td>
              <td data-label="Eligible amount" className="amount">{money(decision?.eligible_amount_eur)}</td>
              <td className="row-arrow"><a href={claimLink(row.claim_id)} tabIndex={-1} aria-hidden="true"><Icon name="chevron" /></a></td>
            </tr>
          })}</tbody>
        </table>}
        <div className="table-foot" aria-live="polite">{matching.length} {matching.length === 1 ? 'claim' : 'claims'} displayed</div>
      </section>
    </>}
  </>
}
