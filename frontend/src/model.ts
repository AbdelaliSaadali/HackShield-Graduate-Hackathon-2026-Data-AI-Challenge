import type { Claim, Decision, Role, Task } from './types.ts'

export const staff = (role: Role) => role !== 'submitter'
export const canSubmit = (role: Role) => role === 'submitter' || role === 'admin'
export const canReview = (role: Role) => ['reviewer', 'investigator', 'admin'].includes(role)
export const canAudit = (role: Role) => role === 'admin' || role === 'auditor'
export const processing = (status: string) => ['received', 'processing'].includes(status)
export const waiting = (status: string) => ['needs_human_review', 'information_requested'].includes(status)

export function countClaims(rows: Claim[], decisions: Map<string, Decision>, role: Role) {
  const known = (row: Claim) => decisions.get(row.claim_id)
  return {
    total: rows.length,
    review: rows.filter((row) => waiting(row.status)).length,
    automatic: rows.filter((row) => known(row)?.route === 'automatic').length,
    fraud: staff(role) ? rows.filter((row) => waiting(row.status) && known(row)?.route === 'fraud_review').length : null,
    processing: rows.filter((row) => processing(row.status)).length,
  }
}

export function taskOrder(tasks: Task[]) {
  return [...tasks].sort((a, b) => Number(a.status === 'resolved') - Number(b.status === 'resolved')
    || a.created_at.localeCompare(b.created_at))
}

export function label(value: string | null | undefined): string {
  if (!value) return '—'
  const names: Record<string, string> = {
    needs_human_review: 'Awaiting review', information_requested: 'Information requested',
    received: 'Queued', dead: 'Failed', retry_wait: 'Retry scheduled',
    failed: 'Failed', invalid_input: 'Invalid input', not_covered: 'Not covered',
    automated: 'Automated decision', human_review: 'Human review', fraud_review: 'Fraud review',
    request_information: 'Requested information', override: 'Override', confirm: 'Confirm',
    no_visible_damage: 'No visible damage', pdf: 'Repair document',
    claim_form: 'Claim form', damage_photo: 'Damage image', collision_damage: 'Collision damage',
    covered_with_supported_amount: 'Coverage and repair amount verified',
    excluded_event: 'Excluded event',
  }
  const normalized = value.toLowerCase()
  const title = normalized.replaceAll('_', ' ')
  return names[normalized] ?? title.charAt(0).toUpperCase() + title.slice(1)
}

const euro = Intl.NumberFormat('en-IE', { style: 'currency', currency: 'EUR' })
export function money(value: string | number | null | undefined) {
  if (value == null || value === '') return '—'
  const number = Number(value)
  return Number.isFinite(number) ? euro.format(number) : '—'
}

export function date(value?: string) {
  if (!value) return '—'
  return Intl.DateTimeFormat('en-GB', { month: 'short', day: 'numeric', year: 'numeric' }).format(new Date(value))
}

export function timestamp(value: string) {
  return Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
}

export function text(value: unknown): string {
  if (value == null) return '—'
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (typeof value === 'object') return JSON.stringify(value, null, 2)
  return String(value)
}

export const claimLink = (id: string) => `#/claims/${encodeURIComponent(id)}`
