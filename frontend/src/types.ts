export type Role = 'submitter' | 'reviewer' | 'investigator' | 'auditor' | 'admin'
export interface User { user_id: string; username: string; role: Role }
export interface Token { access_token: string; expires_at: string }
export interface Claim {
  claim_id: string
  status: string
  policy_id_declared: string
  created_at: string
  updated_at: string
  version: number
}
export interface ClaimDetail extends Claim {
  jobs: { job_id: string; status: string; attempts: number; max_attempts: number; last_error_code: string | null }[]
}
export interface Assertion {
  predicate: string
  value: unknown
  evidence_ids: string[]
  clause_ids: string[]
}
export interface Automated {
  decision?: string | null
  route?: string | null
  eligible_amount_eur?: number | null
  explanation?: string
  policy_version?: string | null
  reason_codes?: string[]
  assertions?: Assertion[]
  stage_errors?: { stage: string; code: string; message?: string }[]
  error_code?: string
}
export interface Decision {
  claim_id: string
  claim_status: string
  source: 'automated' | 'human_review' | 'none'
  decision: string | null
  route: string | null
  needs_human_review: boolean
  eligible_amount_eur: string | null
  explanation: string | null
  fraud_risk: string | null
  fraud_score: number | null
  clause_citations: string[] | null
  evidence_citations: string[] | null
  validator_status: string | null
  automated: Automated | null
}
export interface Evidence {
  evidence_id: string
  source_type: string
  source_ref: string
  confidence: number
  claim: string
  attributes: {
    field: string
    value: unknown
    text?: string
    quality_flags?: string[]
    retrieval?: { rule_match?: boolean }
    provenance?: { artifact_id?: string; locator?: string; extractor?: string }
  }
}
export interface Snapshot {
  snapshot_id: string
  sha256: string
  evidence_store: {
    evidences: Evidence[]
    consistency: {
      status: string
      issue_details?: { code: string; explanation: string; materiality: string; materiality_reason?: string; evidence_ids: string[] }[]
    }
    fraud: { signal_details?: { code: string; weight: number; explanation: string; materiality: string }[]; unavailable_reason?: string }
  }
}
export interface GraphNode {
  id: string
  label: string
  kind: 'decision' | 'rule' | 'evidence' | 'clause' | 'source' | 'missing'
  [key: string]: unknown
}
export interface Graph {
  nodes: GraphNode[]
  edges: { from: string; to: string }[]
  published: boolean
  snapshot_sha256: string | null
  integrity: { ok: boolean; problems: string[] }
}
export interface History {
  automated_decisions: {
    decision_id: string; run_id: string; disposition: string | null; route: string | null;
    eligible_amount_eur: string | null; validator_status: string; created_at: string
  }[]
  review_actions: ReviewAction[]
}
export interface ReviewAction {
  action_id: string
  task_id: string
  actor_user_id: string
  action: string
  final_disposition: string | null
  eligible_amount_eur: string | null
  reason: string
  cited_evidence_ids: string[]
  cited_clause_ids: string[]
  created_at: string
}
export interface Task {
  task_id: string
  claim_id: string
  queue: 'human_review' | 'fraud_review'
  status: 'open' | 'claimed' | 'resolved'
  assigned_to: string | null
  version: number
  reason_codes: string[]
  created_at: string
}
export interface ReviewInput {
  expected_version: number
  action: 'confirm' | 'override' | 'request_information'
  reason: string
  final_disposition?: 'covered' | 'not_covered' | 'undetermined'
  eligible_amount?: string
  cited_evidence_ids?: string[]
  cited_clause_ids?: string[]
}
export interface AuditCheck { chain_ok: boolean; events_checked: number; first_bad_event_id: string | null }
export interface Audit extends AuditCheck {
  events: { seq: number; event_id: string; occurred_at: string; actor: string; stage: string; action: string; status: string; event_hash: string; prev_hash: string; payload: Record<string, unknown> }[]
}
export interface Accepted { claim_id: string; submission_id: string; job_id: string; status: string; replayed: boolean }
