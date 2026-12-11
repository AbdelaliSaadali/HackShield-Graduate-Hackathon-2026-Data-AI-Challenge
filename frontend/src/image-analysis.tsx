import { useEffect, useState } from 'react'
import type { ChangeEvent } from 'react'
import type { Evidence } from './types.ts'
import { label } from './model.ts'
import { imageFinding } from './image-analysis-data.ts'

export function ImageAnalysis({ entry, sha }: { entry: Evidence; sha: string }) {
  const finding = imageFinding(entry.attributes.value)
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  const [dimensionsMatch, setDimensionsMatch] = useState(false)
  useEffect(() => () => { if (url) URL.revokeObjectURL(url) }, [url])
  if (!finding) return null
  async function choose(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    setUrl(''); setError(''); setDimensionsMatch(false)
    if (!['image/jpeg', 'image/png'].includes(file.type) || file.size > 15 * 1024 * 1024) return setError('Choose the matching JPEG or PNG, up to 15 MB.')
    const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
    const actual = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
    if (actual !== sha) return setError('This file does not match the recorded original.')
    setUrl(URL.createObjectURL(file))
  }
  return <section className="analysis-viewer"><h3>Experimental image analysis</h3>
    <p>{finding.model_id} · {finding.method} · {finding.damage_detected ? (finding.confident ? 'Detections reported' : 'Detections reported · below confidence threshold') : 'No detections above threshold'}</p>
    <p className="small subtle wrap">Model version (SHA-256): {finding.model_sha256}</p>
    <p className="small subtle">Supporting evidence only. A photo cannot independently establish coverage, payout or fraud.</p>
    <label className="file-picker compact">Choose verified original<input type="file" accept="image/jpeg,image/png" aria-label="Choose verified vehicle image" onChange={choose} /></label>
    {error && <p role="alert">{error}</p>}
    {url && <div className="detection-image"><img src={url} alt="Verified vehicle photograph" onLoad={(event) => { const image = event.currentTarget; const matched = image.naturalWidth === finding.image_size[0] && image.naturalHeight === finding.image_size[1]; setDimensionsMatch(matched); if (!matched) setError('The browser image dimensions differ from the detector coordinates. Boxes are hidden.') }} />
      {dimensionsMatch && <svg viewBox={`0 0 ${finding.image_size[0]} ${finding.image_size[1]}`} preserveAspectRatio="none" aria-label="Predicted damage locations">{finding.detections.map((d, i) => <g key={i}><rect x={d.box[0]} y={d.box[1]} width={Math.max(0, d.box[2] - d.box[0])} height={Math.max(0, d.box[3] - d.box[1])} /><text x={d.box[0]} y={Math.max(10, d.box[1] - 3)} fontSize={Math.max(8, finding.image_size[0] / 40)}>{i + 1}</text></g>)}</svg>}</div>}
    <ol>{finding.detections.map((d, i) => <li key={i}>{i + 1}. {label(d.label)} · {(d.score * 100).toFixed(1)}% confidence</li>)}</ol>
  </section>
}
