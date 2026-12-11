import { ImageAnalysis } from './image-analysis.tsx'
import { useEffect, useState } from 'react'
import type { ChangeEvent } from 'react'
import type { Audit, Evidence, Graph, GraphNode } from './types.ts'
import { label, text } from './model.ts'
import { Empty, Icon, Notice } from './ui.tsx'

function Details({ values }: { values: [string, unknown][] }) {
  return <dl className="details-list">{values.filter(([, value]) => value != null && value !== '').map(([key, value]) =>
    <div key={key}><dt>{key}</dt><dd className="wrap">{text(value)}</dd></div>)}</dl>
}

export function EvidenceRecord({ record }: { record: Evidence }) {
  const value = record.attributes.value
  const structured = value !== null && typeof value === 'object'
  return <>
    <p>{record.claim}</p>
    <Details values={[
      ['Source type', label(record.source_type)], ['Confidence', `${Math.round(record.confidence * 100)}%`],
      ['Locator', record.attributes.provenance?.locator], ['Extractor', record.attributes.provenance?.extractor],
      ['Quality flags', record.attributes.quality_flags?.map(label).join(', ')],
    ]} />
    {record.attributes.text && <blockquote>{record.attributes.text}</blockquote>}
    {structured ? <details className="record-disclosure"><summary>Structured finding</summary><pre>{text(value)}</pre></details>
      : typeof value !== 'boolean' && value != null && <div className="record-value">{text(value)}</div>}
  </>
}

export function LocalOriginal({ sha }: { sha: string }) {
  const [file, setFile] = useState<File>()
  const [url, setUrl] = useState('')
  const [textPreview, setTextPreview] = useState('')
  const [pagePreview, setPagePreview] = useState('')
  useEffect(() => () => { if (pagePreview) URL.revokeObjectURL(pagePreview) }, [pagePreview])
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!file) return
    const objectUrl = URL.createObjectURL(file)
    setUrl(objectUrl)
    let active = true
    if (/\.txt$/i.test(file.name)) void file.slice(0, 128 * 1024).text().then((result) => {
      if (active) setTextPreview(result)
    })
    return () => { active = false; URL.revokeObjectURL(objectUrl) }
  }, [file])

  async function verify(event: ChangeEvent<HTMLInputElement>) {
    const input = event.target.files?.[0]
    event.target.value = ''
    if (!input) return
    setFile(undefined)
    setUrl('')
    setTextPreview('')
    setPagePreview('')
    setNotice('')
    if (input.size > 15 * 1024 * 1024) return setNotice('Choose a file no larger than 15 MB.')
    setBusy(true)
    try {
      const digest = await crypto.subtle.digest('SHA-256', await input.arrayBuffer())
      const hex = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
      if (hex !== sha) setNotice('This file differs from the recorded original. Choose the matching file.')
      else setFile(input)
    } catch {
      setNotice('The browser could not verify this file.')
    } finally {
      setBusy(false)
    }
  }

  return <div className="local-original">
    <h4>Original document</h4>
    <p className="small subtle">Choose a local copy to compare with the recorded SHA-256 and inspect it on this device.</p>
    <label className="file-picker compact"><Icon name="file" /><span>{busy ? 'Verifying…' : 'Choose local original'}</span>
      <input type="file" aria-label="Choose local original" onChange={verify} disabled={busy} />
    </label>
    {notice && <Notice error>{notice}</Notice>}
    {file && url && <div className="preview" aria-live="polite">
      <p><strong>Hash matched</strong> <span className="small subtle">{file.name}</span></p>
      {/\.(svg|png|jpe?g)$/i.test(file.name) && <img src={url} alt={`Verified original: ${file.name}`} />}
      {/\.txt$/i.test(file.name) && <pre>{textPreview}</pre>}
      {/\.pdf$/i.test(file.name) && <div><p className="small subtle">Choose a page image for visual comparison. The page image itself is not hash verified.</p>
        <label className="file-picker compact">Choose page image<input type="file" accept="image/png,image/jpeg" aria-label="Choose scanned page image" onChange={(event) => { const f = event.target.files?.[0]; if (f && ['image/png', 'image/jpeg'].includes(f.type) && f.size <= 15 * 1024 * 1024) setPagePreview(URL.createObjectURL(f)) }} /></label>
        {pagePreview && <img src={pagePreview} alt="Locally selected scanned page for comparison" />}
      </div>}
      <a href={url} download={file.name}>Download verified local copy</a>
    </div>}
  </div>
}

function Source({ node, entry }: { node: GraphNode; entry?: Evidence }) {
  const sha = typeof node.artifact_sha256 === 'string' && /^[a-f0-9]{64}$/.test(node.artifact_sha256) ? node.artifact_sha256 : null
  return <div className="source-record">
    <details open>
      <summary>Source record</summary>
      {typeof node.excerpt === 'string' && <blockquote>{node.excerpt}</blockquote>}
      <Details values={[
        ['Origin', typeof node.origin === 'string' ? label(node.origin) : undefined],
        ['Reference', node.source_ref], ['Locator', node.locator], ['Extractor', node.extractor],
        ['Artifact ID', node.artifact_id], ['SHA-256', sha ?? node.registry_source_sha256],
      ]} />
    </details>
    {sha && <LocalOriginal key={sha} sha={sha} />}
    {sha && entry?.attributes.field === 'image_damage_detection' && <ImageAnalysis entry={entry} sha={sha} />}
  </div>
}

export function EvidenceTrace({ graph, evidence }: { graph: Graph; evidence: Evidence[] }) {
  const nodes = new Map(graph.nodes.map((node) => [node.id, node]))
  const children = (id: string) => [...new Set(graph.edges.filter((edge) => edge.from === id).map((edge) => edge.to))]
    .map((child) => nodes.get(child)).filter((node): node is GraphNode => Boolean(node))
  const decision = nodes.get('decision')
  const rules = children('decision')
  const [selected, select] = useState('')
  const rule = rules.find((item) => item.id === selected) ?? rules[0]
  const supporting = rule ? children(rule.id) : []
  const entries = new Map(evidence.map((entry) => [entry.evidence_id, entry]))

  return <section className="surface trace" aria-labelledby="trace-title">
    <div className="section-head">
      <div><h2 id="trace-title">Decision trace</h2><p>Follow an assertion to its evidence, policy clauses, and source.</p></div>
      <span className={`integrity ${graph.integrity.ok ? 'positive-text' : 'critical-text'}`}>{graph.integrity.ok ? 'Graph checks passed' : 'Graph checks reported issues'}</span>
    </div>
    {!graph.published && <Notice>Proposal withheld by the validator. These assertions are for diagnosis.</Notice>}
    {graph.integrity.problems.length > 0 && <ul className="issues-list">{graph.integrity.problems.map((message) => <li key={message}>{message}</li>)}</ul>}
    {!rule ? <Empty title="No assertions in this graph" /> : <div className="trace-grid">
      <div className="trace-nav">
        <div className="trace-outcome">
          <span>Automated decision</span><strong>{label(String(decision?.decision ?? decision?.disposition ?? decision?.label?.split(' / ')[0] ?? ''))}</strong>
        </div>
        <h3>Rules and assertions</h3>
        <div className="assertion-list">{rules.map((item) =>
          <button key={item.id} type="button" aria-pressed={item.id === rule.id} onClick={() => select(item.id)}>
            <span><strong>{label(String(item.predicate ?? item.label))}</strong><small>{children(item.id).length} linked records</small></span><Icon name="chevron" />
          </button>)}</div>
      </div>
      <div className="trace-content">
        <h3>{label(String(rule.predicate ?? rule.label))}</h3>
        {rule.value != null && <p className="assertion-value">{typeof rule.value === 'string' && /^[a-zA-Z0-9_]+$/.test(rule.value) ? label(rule.value) : text(rule.value)}</p>}
        {supporting.map((item) => {
          const sourceNodes = children(item.id)
          const entry = entries.get(item.id)
          return <article key={item.id} className="linked-record">
            <header><span>{item.kind === 'clause' ? 'Policy clause' : item.kind === 'missing' ? 'Missing record' : 'Evidence'}</span>
              <h4>{item.kind === 'evidence' ? label(String(item.field ?? item.label)) : item.label}</h4></header>
            {entry && <EvidenceRecord record={entry} />}
            {item.kind === 'clause' && <>
              {item.verified === true && <p className="positive-text small">Verified against the policy registry</p>}
              {typeof item.text === 'string' && <blockquote>{item.text}</blockquote>}
            </>}
            {sourceNodes.map((source) => <Source node={source} entry={entry} key={source.id} />)}
          </article>
        })}
        {supporting.length === 0 && <Empty title="No linked evidence for this assertion" />}
      </div>
    </div>}
  </section>
}

export function EvidenceRegister({ evidence }: { evidence: Evidence[] }) {
  const [type, setType] = useState('')
  const types = Array.from(new Set(evidence.map((row) => row.source_type))).sort()
  const filtered = type ? evidence.filter((row) => row.source_type === type) : evidence
  return <section className="surface">
    <header className="section-head"><div><h2>Evidence register</h2><p>{filtered.length} of {evidence.length} snapshot records</p></div>
      <label className="compact-label">Source type
        <select value={type} onChange={(event) => setType(event.target.value)}>
          <option value="">All sources</option>{types.map((item) => <option key={item} value={item}>{label(item)}</option>)}
        </select>
      </label>
    </header>
    {filtered.length === 0 ? <Empty title="No evidence records" /> : <div className="record-register">
      {filtered.map((entry) => <details key={entry.evidence_id}>
        <summary><strong>{label(entry.attributes.field)}</strong><span>{label(entry.source_type)} · {Math.round(entry.confidence * 100)}%</span></summary>
        <div className="register-body"><p className="small subtle wrap">{entry.evidence_id}</p><EvidenceRecord record={entry} /></div>
      </details>)}
    </div>}
  </section>
}


export function AuditedOriginals({ audit, evidence }: { audit: Audit; evidence: Evidence[] }) {
  const raw = audit.events.find((event) => event.action === 'claim_submitted')?.payload.artifacts
  const originals = Array.isArray(raw) ? raw.filter((item): item is { artifact_id: string; role: string; sha256: string } =>
    item != null && typeof item.artifact_id === 'string' && typeof item.role === 'string'
    && typeof item.sha256 === 'string' && /^[a-f0-9]{64}$/.test(item.sha256)) : []
  if (originals.length === 0 || !audit.chain_ok) return null
  return <section className="surface" aria-labelledby="originals-title">
    <div className="section-head"><div><h2 id="originals-title">Uploaded artifacts</h2><p>Artifact hashes recorded in the verified intake audit.</p></div></div>
    <div className="record-register">
      {originals.map((item) => <details key={item.artifact_id}>
        <summary><strong>{label(item.role)}</strong><span>{item.artifact_id}</span></summary>
        <div className="register-body"><Details values={[['SHA-256', item.sha256]]} /><LocalOriginal sha={item.sha256} />
          {evidence.filter((entry) => entry.attributes.field === 'image_damage_detection' && entry.attributes.provenance?.artifact_id === item.artifact_id).map((entry) => <ImageAnalysis key={entry.evidence_id} entry={entry} sha={item.sha256} />)}
          {evidence.filter((entry) => entry.attributes.provenance?.artifact_id === item.artifact_id && entry.attributes.quality_flags?.includes('ocr_text')).map((entry) => <div className="ocr-field" key={entry.evidence_id}><h4>{label(entry.attributes.field)}</h4><EvidenceRecord record={entry} /></div>)}
        </div>
      </details>)}
    </div>
  </section>
}
