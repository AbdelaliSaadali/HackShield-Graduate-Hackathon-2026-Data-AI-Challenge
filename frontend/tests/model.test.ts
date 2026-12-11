import assert from 'node:assert/strict'
import { test } from 'node:test'
import { canAudit, canReview, canSubmit, claimLink, countClaims, money, staff, taskOrder } from '../src/model.ts'
import type { Claim, Decision, Task } from '../src/types.ts'

function row(claim_id: string, status: string): Claim {
  return { claim_id, status, created_at: '', updated_at: '', version: 1, policy_id_declared: 'POL-TEST' }
}

function decision(claim_id: string, route: string): Decision {
  return {
    claim_id, route, claim_status: '', source: 'automated', decision: null, needs_human_review: false,
    eligible_amount_eur: null, explanation: null, fraud_risk: null, fraud_score: null,
    clause_citations: null, evidence_citations: null, validator_status: null, automated: null,
  }
}

test('role navigation keeps review controls and audit out of submitter views', () => {
  assert.equal(staff('submitter'), false)
  assert.equal(canSubmit('submitter'), true)
  assert.equal(canSubmit('reviewer'), false)
  assert.equal(canReview('reviewer'), true)
  assert.equal(canReview('investigator'), true)
  assert.equal(canReview('auditor'), false)
  assert.equal(canAudit('auditor'), true)
  assert.equal(canAudit('investigator'), false)
})

test('counts only returned records and hides private queue counts for submitters', () => {
  const rows = [row('a', 'completed'), row('b', 'received'), row('c', 'needs_human_review'), row('d', 'resolved')]
  const decisions = new Map([['a', decision('a', 'automatic')], ['c', decision('c', 'fraud_review')],
    ['d', decision('d', 'fraud_review')]])
  assert.deepEqual(countClaims(rows, decisions, 'admin'), { total: 4, automatic: 1, review: 1, fraud: 1, processing: 1 })
  assert.equal(countClaims(rows, decisions, 'submitter').fraud, null)
})

test('active review tasks precede resolved history without mutating the response', () => {
  const task = (task_id: string, status: Task['status'], created_at: string): Task => ({
    task_id, status, created_at, claim_id: 'CLM-TEST', reason_codes: [], queue: 'human_review',
    version: 1, assigned_to: null,
  })
  const tasks = [task('old', 'resolved', '2026-01-01'), task('new', 'open', '2026-01-03'),
    task('first', 'claimed', '2026-01-02')]
  assert.deepEqual(taskOrder(tasks).map((item) => item.task_id), ['first', 'new', 'old'])
  assert.equal(tasks[0].task_id, 'old')
})

test('currency and claim navigation preserve missing values and identifiers', () => {
  assert.equal(money(null), '—')
  assert.equal(money('1550.00'), '€1,550.00')
  assert.equal(claimLink('CLM-SYN-001'), '#/claims/CLM-SYN-001')
})
