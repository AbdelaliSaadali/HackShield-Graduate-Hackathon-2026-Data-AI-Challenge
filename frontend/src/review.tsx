import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError } from './api.ts'
import type { Api } from './api.ts'
import type { Audit, AuditCheck, Decision, Evidence, ReviewInput, Role, Task, User } from './types.ts'
import { claimLink, date, label, taskOrder, timestamp } from './model.ts'
import { Empty, ErrorNotice, Icon, Loading, Notice, PageHeading, Status, useResource } from './ui.tsx'

export function Queue({ api, role }: { api: Api; role: Role }) {
  const [status, setStatus] = useState('active')
  const [queue, setQueue] = useState('')
  const load = useCallback((signal: AbortSignal) => api.tasks(signal), [api])
  const { data, error, reload } = useResource(load)
  useEffect(() => { document.title = 'Review queue | VeriClaim' }, [])
  const rows = taskOrder(data ?? []).filter((task) => (!queue || task.queue === queue) &&
    (status === 'all' || (status === 'active' ? task.status !== 'resolved' : task.status === status)))

  return <>
    <PageHeading title="Review queue" description="Open a claim to inspect its evidence and record a review action." actions={
      <button type="button" className="button secondary" onClick={reload}><Icon name="refresh" /> Refresh</button>
    } />
    {error != null && <ErrorNotice error={error} retry={reload} />}
    {!data && !error && <Loading>Loading review tasks…</Loading>}
    {data && <section className="surface">
      <div className="section-head"><div><h2>Review tasks</h2><p>{rows.length} {rows.length === 1 ? 'task' : 'tasks'} shown</p></div>
        <div className="filters">
          {role === 'admin' && <label className="compact-label">Queue<select value={queue} onChange={(event) => setQueue(event.target.value)}>
            <option value="">All queues</option><option value="human_review">Human review</option><option value="fraud_review">Fraud review</option>
          </select></label>}
          <label className="compact-label">Status<select value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="active">Active tasks</option><option value="open">Open</option><option value="claimed">Claimed</option>
            <option value="resolved">Resolved</option><option value="all">All statuses</option>
          </select></label>
        </div>
      </div>
      {rows.length === 0 ? <Empty title="No matching review tasks">Change the filters to look for other tasks.</Empty> : <table className="claim-table queue-table">
        <thead><tr><th scope="col">Claim</th><th scope="col">Queue</th><th scope="col">Status</th><th scope="col">Reason</th><th scope="col">Received</th></tr></thead>
        <tbody>{rows.map((row) => <tr key={row.task_id}>
          <th scope="row"><a className="claim-id" href={`${claimLink(row.claim_id)}?view=review`}>{row.claim_id}</a></th>
          <td data-label="Queue"><Status value={row.queue} /></td>
          <td data-label="Status"><Status value={row.status} /></td>
          <td data-label="Reason">{row.reason_codes.map(label).join(', ') || '—'}</td>
          <td data-label="Received"><time dateTime={row.created_at}>{date(row.created_at)}</time></td>
        </tr>)}</tbody>
      </table>}
    </section>}
  </>
}

export function TaskWorkspace({ api, task, user, evidence, decision, reload }: {
  api: Api; task: Task; user: User; evidence: Evidence[]; decision: Decision; reload: () => void
}) {
  const [action, setAction] = useState<ReviewInput['action'] | 'release'>('request_information')
  const [disposition, setDisposition] = useState<NonNullable<ReviewInput['final_disposition']>>('undetermined')
  const [reason, setReason] = useState('')
  const [amount, setAmount] = useState('')
  const [evidenceIds, setEvidenceIds] = useState<string[]>([])
  const [clauseIds, setClauseIds] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>()
  const [localError, setLocalError] = useState('')
  const [status, setStatus] = useState('')
  const inFlight = useRef(false)
  const ownTask = task.assigned_to === user.user_id
  const allowRelease = ownTask || user.role === 'admin'
  const clauseOptions = evidence.filter((item) => item.attributes.field === 'contract_clause')
  const confirmable = ['covered', 'not_covered'].includes(decision.automated?.decision ?? '')
  const final = action === 'override' || action === 'confirm'
  const actualAction = !ownTask || (action === 'confirm' && !confirmable) || (final && evidence.length === 0)
    ? (allowRelease && !ownTask ? 'release' : 'request_information') : action

  async function mutate(run: () => Promise<unknown>, message: string) {
    if (inFlight.current) return
    inFlight.current = true
    setBusy(true)
    setError(undefined)
    setLocalError('')
    setStatus('')
    try {
      await run()
      setStatus(message)
      setReason('')
      setEvidenceIds([])
      setClauseIds([])
      reload()
    } catch (failure) {
      setError(failure)
      if (failure instanceof ApiError && failure.status === 409) reload()
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (actualAction === 'release') {
      void mutate(() => api.releaseTask(task, reason.trim()), 'Task released to its queue.')
      return
    }
    if ((actualAction === 'override' || actualAction === 'confirm') && evidenceIds.length === 0) {
      setLocalError('Select at least one supporting evidence record.')
      return
    }
    const input: ReviewInput = { expected_version: task.version, action: actualAction, reason: reason.trim() }
    if (actualAction === 'override') {
      input.final_disposition = disposition
      if (disposition === 'covered') input.eligible_amount = amount
    }
    if (actualAction !== 'request_information') {
      input.cited_evidence_ids = evidenceIds
      input.cited_clause_ids = clauseIds
    }
    void mutate(() => api.decideTask(task, input), actualAction === 'request_information' ? 'Information request recorded.' : 'Review decision recorded.')
  }

  const toggle = (current: string[], key: string) => current.includes(key) ? current.filter((id) => id !== key) : [...current, key]
  return <section className="surface review-workspace">
    <div className="section-head"><div><h2>Review task</h2><p>{task.reason_codes.map(label).join(', ') || 'Review the claim and its supporting records.'}</p></div><Status value={task.status} /></div>
    {error != null && <ErrorNotice error={error} />}
    {status && <Notice>{status}</Notice>}
    {task.status === 'open' && <div className="panel-body stack">
      <p>This task is open in {label(task.queue).toLowerCase()}.</p>
      <button type="button" className="button primary" disabled={busy} onClick={() => void mutate(() => api.claimTask(task), 'Task assigned to you.')}>{busy ? 'Assigning…' : 'Claim review task'}</button>
    </div>}
    {task.status === 'claimed' && !allowRelease && <Empty title="Assigned to another reviewer">Open the claim history to see recorded actions.</Empty>}
    {task.status === 'resolved' && <Empty title="Review completed">The recorded decision and comments are in History.</Empty>}
    {task.status === 'claimed' && allowRelease && <form className="panel-body stack" onSubmit={submit}>
      {evidence.length === 0 && ownTask && <Notice>A frozen evidence snapshot is required for a final decision. You can request information or release this task.</Notice>}
      <label>Action<select value={actualAction} onChange={(event) => setAction(event.target.value as typeof action)}>
        {ownTask && <option value="request_information">Request information</option>}
        {ownTask && confirmable && evidence.length > 0 && <option value="confirm">Confirm automated decision</option>}
        {ownTask && evidence.length > 0 && <option value="override">Override automated decision</option>}
        <option value="release">Release to queue</option>
      </select></label>
      {actualAction === 'override' && <>
        <label>Final disposition<select value={disposition} onChange={(event) => setDisposition(event.target.value as typeof disposition)}>
          <option value="undetermined">Undetermined</option><option value="covered">Covered</option><option value="not_covered">Not covered</option>
        </select></label>
        {disposition === 'covered' && <label>Eligible amount (EUR)<input type="number" min="0" max="10000000" step="0.01" required value={amount} onChange={(event) => setAmount(event.target.value)} /></label>}
      </>}
      <label>{actualAction === 'release' || actualAction === 'confirm' ? 'Reason (optional)' : 'Reason'}
        <textarea rows={3} value={reason} onChange={(event) => setReason(event.target.value)}
          required={actualAction === 'override' || actualAction === 'request_information'}
          minLength={actualAction === 'override' ? 20 : actualAction === 'request_information' ? 10 : undefined}
          maxLength={actualAction === 'release' ? 1000 : 2000} />
      </label>
      {(actualAction === 'confirm' || actualAction === 'override') && <div className="citation-grid">
        <fieldset className="citation-group"><legend>Supporting evidence</legend>
          {evidence.map((item) => <label key={item.evidence_id}>
            <input type="checkbox" checked={evidenceIds.includes(item.evidence_id)}
              onChange={() => setEvidenceIds((current) => toggle(current, item.evidence_id))} /><span>{item.claim}</span>
          </label>)}
        </fieldset>
        {clauseOptions.length > 0 && <fieldset className="citation-group"><legend>Policy clauses (optional)</legend>
          {clauseOptions.map((item) => {
            const value = item.attributes.value as { clause_id: string; title: string }
            return <label key={item.evidence_id}><input type="checkbox" checked={clauseIds.includes(value.clause_id)}
              onChange={() => setClauseIds((current) => toggle(current, value.clause_id))} /><span>{value.clause_id} {value.title}</span></label>
          })}
        </fieldset>}
      </div>}
      {localError && <Notice error>{localError}</Notice>}
      <button type="submit" className="button primary" disabled={busy}>
        {busy ? 'Saving…' : actualAction === 'release' ? 'Release task' : actualAction === 'request_information' ? 'Record information request' : 'Record final decision'}
      </button>
    </form>}
  </section>
}

export function Integrity({ audit }: { audit: AuditCheck }) {
  return <div className="integrity-summary">
    <strong className={audit.chain_ok ? 'positive-text' : 'critical-text'}>{audit.chain_ok ? 'Audit chain verified' : 'Audit chain verification failed'}</strong>
    <p>{audit.events_checked} {audit.events_checked === 1 ? 'event' : 'events'} checked across the audit chain.</p>
    {audit.first_bad_event_id && <p className="wrap">First invalid event: {audit.first_bad_event_id}</p>}
  </div>
}

export function SystemAudit({ api }: { api: Api }) {
  const load = useCallback((signal: AbortSignal) => api.verify(signal), [api])
  const { data, error, reload } = useResource(load)
  useEffect(() => { document.title = 'Audit integrity | VeriClaim' }, [])
  return <>
    <PageHeading title="Audit integrity" description="Verify the persisted audit chain across claims." actions={
      <button type="button" className="button secondary" onClick={reload}><Icon name="refresh" /> Verify chain</button>
    } />
    {error != null && <ErrorNotice error={error} retry={reload} />}
    {!data && !error && <Loading>Verifying the audit chain…</Loading>}
    {data && <section className="surface"><Integrity audit={data} /><div className="panel-body"><a href="#/claims">Open a claim to see its audit history</a></div></section>}
  </>
}

export function ClaimAudit({ audit }: { audit: Audit }) {
  return <section className="surface">
    <div className="section-head"><div><h2>Claim audit</h2><p>Append-only events recorded for this claim.</p></div></div>
    <Integrity audit={audit} />
    {audit.events.length === 0 ? <Empty title="No audit events recorded for this claim" /> : <div className="event-list">
      {audit.events.map((event) => <details key={event.event_id}>
        <summary><span><strong>{label(event.action)}</strong><small>{label(event.stage)} · {event.actor}</small></span>
          <time dateTime={event.occurred_at}>{timestamp(event.occurred_at)}</time></summary>
        <div className="event-body"><Status value={event.status} />
          <dl className="details-list"><div><dt>Event hash</dt><dd>{event.event_hash}</dd></div><div><dt>Previous hash</dt><dd>{event.prev_hash}</dd></div></dl>
          <pre>{JSON.stringify(event.payload, null, 2)}</pre>
        </div>
      </details>)}
    </div>}
  </section>
}
