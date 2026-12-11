import { useCallback, useEffect, useRef, useState } from 'react'
import type { ChangeEvent, FormEvent } from 'react'
import type { Api } from './api.ts'
import { claimLink } from './model.ts'
import { ErrorNotice, Icon, Notice, PageHeading, useResource } from './ui.tsx'

const validTypes = '.pdf,.txt,.svg,.jpg,.jpeg,.png'
const maxFile = 15 * 1024 * 1024
type FormFields = {
  claim_id: string; policy_id: string; reported_by: string; date: string; type: string;
  description: string; location: string; estimated_amount_eur: string
}
const blankForm: FormFields = {
  claim_id: '', policy_id: '', reported_by: 'policyholder', date: '', type: 'collision',
  description: '', location: '', estimated_amount_eur: '',
}

export function readClaimForm(value: unknown) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Choose a JSON file containing a single claim object.')
  const form = value as Record<string, unknown>
  const incident = form.incident && typeof form.incident === 'object' ? form.incident as Record<string, unknown> : {}
  const string = (field: unknown) => typeof field === 'string' ? field : ''
  const amount = form.estimated_amount_eur
  return {
    fields: {
      claim_id: string(form.claim_id), policy_id: string(form.policy_id), reported_by: string(form.reported_by),
      date: string(incident.date), type: string(incident.type), description: string(incident.description),
      location: string(incident.location), estimated_amount_eur: typeof amount === 'number' || typeof amount === 'string' ? String(amount) : '',
    },
    declaredAt: string(form.declared_at),
  }
}

const fileKey = (file: File) => `${file.name}/${file.size}/${file.lastModified}`
const sizes = (size: number) => size < 1024 * 1024 ? `${Math.max(1, Math.round(size / 1024))} KB` : `${(size / (1024 * 1024)).toFixed(1)} MB`

export function IntakePage({ api }: { api: Api }) {
  const [fields, setFields] = useState(blankForm)
  const [declaredAt, setDeclaredAt] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [importName, setImportName] = useState('')
  const [localError, setLocalError] = useState('')
  const [error, setError] = useState<unknown>()
  const [busy, setBusy] = useState(false)
  const inFlight = useRef(false)
  const idempotencyKey = useRef('')
  const uploadedForm = useRef(0)
  const loadClaims = useCallback((signal: AbortSignal) => api.claims(signal), [api])
  const { data: visibleClaims } = useResource(loadClaims)
  const policySuggestions = [...new Set(visibleClaims?.map((claim) => claim.policy_id_declared) ?? [])].sort()

  useEffect(() => { document.title = 'New claim | VeriClaim' }, [])

  function update(event: ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) {
    const { name, value } = event.target
    idempotencyKey.current = ''
    setFields((current) => ({ ...current, [name]: value }))
  }

  async function importForm(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    const request = ++uploadedForm.current
    event.target.value = ''
    if (!file) return
    setLocalError('')
    try {
      if (file.size > 64 * 1024) throw new Error('The claim form exceeds 64 KB.')
      const parsed = readClaimForm(JSON.parse(await file.text()))
      if (request !== uploadedForm.current) return
      setFields(parsed.fields)
      setDeclaredAt(parsed.declaredAt)
      setImportName(file.name)
      idempotencyKey.current = ''
    } catch (reason) {
      if (request === uploadedForm.current) setLocalError(reason instanceof SyntaxError ? 'The claim form must contain valid JSON.' : String((reason as Error).message))
    }
  }

  function addFiles(event: ChangeEvent<HTMLInputElement>) {
    const combined = new Map(files.map((file) => [fileKey(file), file]))
    for (const file of event.target.files ?? []) combined.set(fileKey(file), file)
    event.target.value = ''
    const next = [...combined.values()]
    if (next.length > 12) return setLocalError('Attach up to 12 files.')
    const oversized = next.find((file) => file.size > maxFile)
    if (oversized) return setLocalError(`${oversized.name} exceeds the 15 MB per-file limit.`)
    const unsupported = next.find((file) => !/\.(pdf|txt|svg|jpe?g|png)$/i.test(file.name))
    if (unsupported) return setLocalError(`${unsupported.name} is not a supported attachment.`)
    setLocalError('')
    setFiles(next)
    idempotencyKey.current = ''
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (inFlight.current) return
    inFlight.current = true
    setBusy(true)
    setLocalError('')
    setError(undefined)
    const form = new FormData()
    form.set('claim', JSON.stringify({
      claim_id: fields.claim_id.trim(),
      policy_id: fields.policy_id.trim(),
      reported_by: fields.reported_by.trim(),
      domain: 'auto',
      ...(declaredAt && { declared_at: declaredAt }),
      incident: {
        date: fields.date,
        type: fields.type.trim(),
        description: fields.description.trim(),
        ...(fields.location.trim() && { location: fields.location.trim() }),
      },
      estimated_amount_eur: fields.estimated_amount_eur,
      attachments: files.map((file) => file.name),
    }))
    files.forEach((file) => form.append('attachments', file))
    idempotencyKey.current ||= `web-${crypto.randomUUID()}`
    try {
      const result = await api.submit(form, idempotencyKey.current)
      location.hash = claimLink(result.claim_id)
    } catch (reason) {
      setError(reason)
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }

  return <>
    <a className="back-link" href="#/claims"><Icon name="back" /> Claims overview</a>
    <PageHeading title="New claim" description="Enter the policy and incident details, then attach the supporting records." />
    <form className="intake-layout" onSubmit={submit}>
      <section className="surface form-section" aria-labelledby="claim-form-title">
        <h2 id="claim-form-title">Claim form</h2>
        <p className="subtle">Start with a JSON claim form or enter the fields below.</p>
        <fieldset disabled={busy} className="stack">
          <label className="file-picker"><Icon name="file" /><span>Import a claim form</span>
            <input aria-label="Import a claim form" type="file" accept=".json,application/json" onChange={importForm} />
          </label>
          {importName && <p className="small subtle" role="status">Imported {importName}. Add its supporting files below.</p>}
          <div className="form-grid">
            <label>Claim ID<input required name="claim_id" value={fields.claim_id} onChange={update} pattern="CLM-[A-Z0-9\-]{1,40}" placeholder="CLM-…" spellCheck={false} /></label>
            <label>Policy ID<input required name="policy_id" value={fields.policy_id} onChange={update} pattern="POL-[A-Z0-9\-]{1,40}" placeholder="POL-…" list="previous-policies" spellCheck={false} aria-describedby="policy-hint" />
              <datalist id="previous-policies">{policySuggestions.map((policy) => <option key={policy} value={policy} />)}</datalist>
            </label>
          </div>
          <p className="small subtle" id="policy-hint">Enter the policy reference or choose one from your visible claims. The backend verifies the policy and effective date.</p>
          <div className="form-grid">
            <label>Reported by<input required name="reported_by" pattern="[a-z_]{1,32}" value={fields.reported_by} onChange={update} /></label>
            <label>Estimated repair amount (EUR)<input required name="estimated_amount_eur" type="number" min="0" max="10000000" step="0.01" inputMode="decimal" value={fields.estimated_amount_eur} onChange={update} /></label>
          </div>
          <div className="form-grid">
            <label>Incident date<input required name="date" type="date" value={fields.date} onChange={update} /></label>
            <label>Incident type<input required name="type" list="incident-types" pattern="[a-z][a-z_]{1,39}" value={fields.type} onChange={update} />
              <datalist id="incident-types"><option value="collision" /><option value="mechanical_failure" /><option value="theft" /></datalist>
            </label>
          </div>
          <label>Incident location (optional)<input name="location" maxLength={200} value={fields.location} onChange={update} /></label>
          <label>Incident description<textarea required name="description" rows={5} maxLength={2000} value={fields.description} onChange={update} /></label>
          <p className="small subtle">The claim form records the reporting role. Claimant names and vehicle identifiers are outside this API’s form.</p>
        </fieldset>
      </section>
      <aside className="surface form-section" aria-labelledby="attachments-title">
        <h2 id="attachments-title">Supporting files</h2>
        <p className="subtle">PDF, TXT, SVG, JPEG and PNG. Up to 12 files, 15 MB each.</p>
        <fieldset disabled={busy} className="stack">
          <label className="file-picker"><Icon name="add" /><span>Add supporting files</span>
            <input aria-label="Add supporting files" type="file" accept={validTypes} onChange={addFiles} multiple />
          </label>
          <ul className="file-list">{files.map((file) => <li key={fileKey(file)}>
            <Icon name="file" /><span><strong>{file.name}</strong><small>{sizes(file.size)}</small></span>
            <button type="button" className="button quiet" aria-label={`Remove ${file.name}`} onClick={() => {
              setFiles((current) => current.filter((item) => fileKey(item) !== fileKey(file)))
              setLocalError('')
              idempotencyKey.current = ''
            }}>Remove</button>
          </li>)}</ul>
        </fieldset>
        <p className="boundary-note">Scanned-PDF OCR and JPEG/PNG analysis are experimental and off by default. Image observations can support an assessment. Coverage depends on policy and documented evidence.</p>
        {localError && <Notice error>{localError}</Notice>}
        {error != null && <ErrorNotice error={error} />}
        <button className="button primary" type="submit" disabled={busy}>{busy ? 'Submitting claim…' : 'Submit claim'}</button>
      </aside>
    </form>
  </>
}
