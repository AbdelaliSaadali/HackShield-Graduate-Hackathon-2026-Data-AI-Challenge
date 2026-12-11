import { useCallback, useEffect, useState } from 'react'
import { optional } from './api.ts'
import type { Api } from './api.ts'
import type { ClaimDetail, Decision, Evidence, History, Snapshot, User } from './types.ts'
import { canAudit, canReview, claimLink, label, money, processing, staff, text, timestamp } from './model.ts'
import { Empty, ErrorNotice, Icon, Loading, Notice, PageHeading, Status, useResource } from './ui.tsx'
import { AuditedOriginals, EvidenceRecord, EvidenceRegister, EvidenceTrace } from './evidence.tsx'
import { ClaimAudit, TaskWorkspace } from './review.tsx'

function field(evidence: Evidence[], name: string) {
  return evidence.find((entry) => entry.attributes.field === name)?.attributes.value
}

function DecisionSummary({ claim, decision, evidence, showStaff }: {
  claim: ClaimDetail; decision: Decision; evidence: Evidence[]; showStaff: boolean
}) {
  const binding = field(evidence, 'policy_binding') as { deductible_eur?: string; status?: string } | undefined
  const isHuman = decision.source === 'human_review'
  const isPending = decision.source === 'none'
  return <section className="surface case-summary" aria-label="Claim assessment summary">
    <div className="case-outcome">
      <div className="outcome-source">
        <span>{isHuman ? 'Final human decision' : isPending ? 'Claim status' : 'Automated assessment'}</span>
        {showStaff && decision.validator_status && <span className="validator-result">Validator <Status value={decision.validator_status} /></span>}
      </div>
      <h2>{isPending ? label(claim.status) : label(decision.decision)}</h2>
      {showStaff && !isPending && !isHuman ? <>
        {(decision.automated?.reason_codes?.length ?? 0) > 0 && <p>{decision.automated?.reason_codes?.map(label).join(' · ')}</p>}
        {decision.explanation && <details className="decision-explanation"><summary>Read decision explanation</summary><p>{decision.explanation}</p></details>}
      </> : <p>{decision.explanation || 'A decision explanation is not available.'}</p>}
      {isHuman && decision.automated && <p className="small">Original automated assessment: {label(decision.automated.decision)}. Review history records the final action.</p>}
    </div>
    <dl className="assessment-facts">
      <div><dt>Eligible amount</dt><dd className="payout">{money(decision.eligible_amount_eur)}</dd></div>
      {binding?.status === 'bound' && binding.deductible_eur && <div><dt>Policy deductible</dt><dd>{money(binding.deductible_eur)}</dd></div>}
      {showStaff && decision.route && <div><dt>{isHuman ? 'Original route' : 'Processing route'}</dt><dd><Status value={decision.route} /></dd></div>}
      {!showStaff && decision.needs_human_review && <div><dt>Processing route</dt><dd>Specialist review</dd></div>}
      {!showStaff && decision.route === 'automatic' && <div><dt>Processing route</dt><dd>Automatic</dd></div>}
      {showStaff && decision.fraud_risk && <div><dt>Fraud triage</dt><dd><Status value={decision.fraud_risk} /></dd></div>}
    </dl>
  </section>
}

function CaseFacts({ evidence, claim }: { evidence: Evidence[]; claim: ClaimDetail }) {
  const value = (name: string) => text(field(evidence, name))
  return <section className="surface">
    <div className="section-head"><div><h2>Claim details</h2><p>Fields recorded in the frozen snapshot.</p></div></div>
    <div className="panel-body">
      <dl className="case-facts">
        <div><dt>Policy ID</dt><dd>{claim.policy_id_declared}</dd></div>
        <div><dt>Incident date</dt><dd>{value('incident_date')}</dd></div>
        <div><dt>Incident type</dt><dd>{label(value('incident_type'))}</dd></div>
        <div><dt>Reported by</dt><dd>{label(value('reported_by'))}</dd></div>
        <div><dt>Declared amount</dt><dd>{money(field(evidence, 'declared_amount') as string | undefined)}</dd></div>
      </dl>
      {field(evidence, 'incident_description') != null && <p className="case-description">{value('incident_description')}</p>}
    </div>
  </section>
}

function PolicyClauses({ evidence, decision }: { evidence: Evidence[]; decision: Decision }) {
  const clauses = evidence.filter((entry) => entry.attributes.field === 'contract_clause'
    && (entry.attributes.retrieval?.rule_match || decision.clause_citations?.includes((entry.attributes.value as { clause_id?: string }).clause_id ?? '')))
  if (clauses.length === 0) return null
  return <section className="surface">
    <div className="section-head"><div><h2>Applicable policy clauses</h2>{decision.automated?.policy_version && <p>Policy version {decision.automated.policy_version}</p>}</div></div>
    <div className="record-register">
      {clauses.map((entry) => {
        const value = entry.attributes.value as { clause_id: string; title: string }
        return <details key={entry.evidence_id}>
          <summary><strong>{value.clause_id} {value.title}</strong>
            {decision.clause_citations?.includes(value.clause_id) && <span>Cited in assessment</span>}</summary>
          <div className="register-body"><EvidenceRecord record={entry} /></div>
        </details>
      })}
    </div>
  </section>
}

function Findings({ snapshot, decision }: { snapshot: Snapshot | null; decision: Decision }) {
  const issues = snapshot?.evidence_store.consistency.issue_details ?? []
  const signals = snapshot?.evidence_store.fraud.signal_details ?? []
  const reasons = decision.automated?.reason_codes ?? []
  const missing = decision.automated?.assertions?.filter((entry) => entry.predicate === 'MISSING_REQUIRED_EVIDENCE') ?? []
  if (!snapshot && reasons.length === 0) return null
  return <section className="surface">
    <div className="section-head"><div><h2>Findings and reliability</h2><p>Contradictions, document quality, and missing information.</p></div>
      {snapshot && <Status value={snapshot.evidence_store.consistency.status} />}
    </div>
    <div className="panel-body">
      {reasons.length > 0 && <p className="finding-line">{reasons.map(label).join(' · ')}</p>}
      {missing.length > 0 && <p><strong>Missing:</strong> {missing.map((entry) => label(String(entry.value))).join(', ')}</p>}
      {issues.length > 0 && <ul className="findings">{issues.map((issue, index) => <li key={`${issue.code}-${index}`}>
        <div><strong>{label(issue.code)}</strong><span className="small subtle">{label(issue.materiality)}</span></div>
        <p>{issue.explanation}</p>{issue.materiality_reason && <p className="small subtle">{issue.materiality_reason}</p>}
      </li>)}</ul>}
      {decision.fraud_risk && <>
        <h3>Fraud triage</h3>
        <p><Status value={decision.fraud_risk} /> {decision.fraud_score != null && <span>Heuristic score {decision.fraud_score}</span>}</p>
        <p className="small subtle">Rule-based indicators guide investigation. A reviewer determines whether they warrant action.</p>
        {snapshot?.evidence_store.fraud.unavailable_reason && <p className="small">{snapshot.evidence_store.fraud.unavailable_reason}</p>}
        {signals.length > 0 && <ul className="findings">{signals.map((signal, index) => <li key={`${signal.code}-${index}`}>
          <strong>{label(signal.code)}</strong><p>{signal.explanation}</p><p className="small subtle">Rule weight {signal.weight} · {label(signal.materiality)}</p>
        </li>)}</ul>}
      </>}
    </div>
  </section>
}

function HistorySection({ history }: { history: History }) {
  return <section className="surface">
    <div className="section-head"><div><h2>Decision and review history</h2><p>Automated assessments and recorded human actions.</p></div></div>
    {history.automated_decisions.length === 0 && history.review_actions.length === 0 && <Empty title="No history yet" />}
    <div className="history-list">
      {history.automated_decisions.map((item) => <article key={item.decision_id}>
        <div><h3>Automated assessment</h3><time dateTime={item.created_at}>{timestamp(item.created_at)}</time></div>
        <p><Status value={item.disposition} /> <span>{label(item.route)}</span>{item.eligible_amount_eur && <strong>{money(item.eligible_amount_eur)}</strong>}</p>
        <p className="small subtle wrap">{item.decision_id} · Validator {label(item.validator_status).toLowerCase()}</p>
      </article>)}
      {history.review_actions.map((item) => <article key={item.action_id}>
        <div><h3>{item.final_disposition ? 'Human decision' : label(item.action)}</h3><time dateTime={item.created_at}>{timestamp(item.created_at)}</time></div>
        {item.final_disposition && <p><Status value={item.final_disposition} /> {item.eligible_amount_eur && <strong>{money(item.eligible_amount_eur)}</strong>}</p>}
        {item.reason && <p>{item.reason}</p>}
        {item.cited_evidence_ids.length > 0 && <p className="small wrap">Evidence: {item.cited_evidence_ids.join(', ')}</p>}
        {item.cited_clause_ids.length > 0 && <p className="small wrap">Clauses: {item.cited_clause_ids.join(', ')}</p>}
        <p className="small subtle wrap">Actor {item.actor_user_id}</p>
      </article>)}
    </div>
  </section>
}

export function ClaimPage({ id, api, user }: { id: string; api: Api; user: User }) {
  const showStaff = staff(user.role)
  const showAudit = canAudit(user.role)
  const reviewRole = canReview(user.role)
  const [poll, setPoll] = useState(false)
  const requested = new URLSearchParams(location.hash.split('?')[1]).get('view')
  const load = useCallback(async (signal: AbortSignal) => {
    const [claim, decision] = await Promise.all([api.claim(id, signal), api.decision(id, signal)])
    const [snapshot, graph, history, tasks] = showStaff ? await Promise.all([
      decision.source !== 'none' ? optional(api.evidence(id, signal)) : null,
      decision.source !== 'none' ? optional(api.graph(id, signal)) : null,
      api.history(id, signal),
      reviewRole && (decision.needs_human_review || decision.source === 'human_review') ? api.tasks(signal) : [],
    ]) : [null, null, null, []] as const
    return { claim, decision, snapshot, graph, history, tasks }
  }, [api, id, showStaff, reviewRole])
  const resource = useResource(load, poll ? 2500 : undefined)
  const data = resource.data
  useEffect(() => {
    setPoll(data ? processing(data.claim.status) : false)
  }, [data])
  useEffect(() => { document.title = `${id} | VeriClaim` }, [id])
  const loadAudit = useCallback((signal: AbortSignal) => showAudit && (requested === 'audit' || requested === 'evidence')
    ? api.audit(id, signal) : Promise.resolve(null), [api, id, requested, showAudit])
  const audit = useResource(loadAudit)
  const task = data?.tasks.find((item) => item.claim_id === id && item.status !== 'resolved')
    ?? data?.tasks.find((item) => item.claim_id === id)
  const tabs = [
    { id: 'assessment', name: 'Assessment', visible: true },
    { id: 'evidence', name: 'Evidence register', visible: showStaff },
    { id: 'review', name: 'Review task', visible: Boolean(task) || (reviewRole && requested === 'review') },
    { id: 'history', name: 'History', visible: showStaff },
    { id: 'audit', name: 'Audit', visible: showAudit },
  ].filter((tab) => tab.visible)
  const view = tabs.find((tab) => tab.id === requested)?.id ?? 'assessment'
  const evidence = data?.snapshot?.evidence_store.evidences ?? []
  const failedJob = data?.claim.jobs.find((job) => job.status === 'dead')

  return <>
    <a className="back-link" href={view === 'review' ? '#/review' : '#/claims'}><Icon name="back" />{view === 'review' ? 'Review queue' : 'Claims overview'}</a>
    <PageHeading title={id} description={data ? `Policy ${data.claim.policy_id_declared} · Submitted ${timestamp(data.claim.created_at)}` : undefined} actions={
      <button className="button secondary" type="button" onClick={() => { resource.reload(); if (view === 'audit' || view === 'evidence') audit.reload() }}><Icon name="refresh" /> Refresh</button>
    } />
    {resource.error != null && <ErrorNotice error={resource.error} retry={resource.reload} />}
    {!data && !resource.error && <Loading>Loading claim…</Loading>}
    {data && <div className="stack case-stack">
      <DecisionSummary claim={data.claim} decision={data.decision} evidence={evidence} showStaff={showStaff} />
      {poll && <Loading>{data.claim.status === 'received' ? 'Claim queued. Waiting for a processing worker…' : 'Processing claim evidence…'}</Loading>}
      {failedJob && <Notice error>Processing stopped after {failedJob.attempts} attempts. {failedJob.last_error_code && label(failedJob.last_error_code)}.</Notice>}
      {tabs.length > 1 && <nav className="view-tabs" aria-label="Claim sections">
        {tabs.map((tab) => <a href={`${claimLink(id)}?view=${tab.id}`} key={tab.id} aria-current={view === tab.id ? 'page' : undefined}>{tab.name}</a>)}
      </nav>}
      {view === 'assessment' && showStaff && <>
        {data.graph ? <EvidenceTrace graph={data.graph} evidence={evidence} />
          : data.decision.source !== 'none' && <Empty title="Decision trace unavailable">This run has no traceable decision graph.</Empty>}
        {evidence.length > 0 && <CaseFacts evidence={evidence} claim={data.claim} />}
        <Findings snapshot={data.snapshot} decision={data.decision} />
        <PolicyClauses evidence={evidence} decision={data.decision} />
      </>}
      {view === 'evidence' && (data.snapshot ? <>
        <EvidenceRegister evidence={evidence} />
        {audit.data && <AuditedOriginals audit={audit.data} evidence={evidence} />}
        {audit.error != null && <ErrorNotice error={audit.error} retry={audit.reload} />}
        <section className="surface panel-body"><h2>Snapshot integrity</h2><p>Snapshot {data.snapshot.snapshot_id}</p><p className="wrap small">SHA-256: {data.snapshot.sha256}</p></section>
      </> : <Empty title="No frozen evidence yet">Evidence appears here after the pipeline records a snapshot.</Empty>)}
      {view === 'review' && (task ? <>
        <TaskWorkspace task={task} api={api} user={user} evidence={evidence} decision={data.decision} reload={resource.reload} />
        <Findings snapshot={data.snapshot} decision={data.decision} />
        <PolicyClauses evidence={evidence} decision={data.decision} />
        {data.graph && <EvidenceTrace graph={data.graph} evidence={evidence} />}
        {data.history && <HistorySection history={data.history} />}
      </> : <Empty title="No task is available in your queue"><a href="#/review">Return to review queue</a></Empty>)}
      {view === 'history' && data.history && <HistorySection history={data.history} />}
      {view === 'audit' && <>
        {audit.error != null && <ErrorNotice error={audit.error} retry={audit.reload} />}
        {!audit.data && !audit.error && <Loading>Verifying claim audit history…</Loading>}
        {audit.data && <ClaimAudit audit={audit.data} />}
      </>}
    </div>}
  </>
}
