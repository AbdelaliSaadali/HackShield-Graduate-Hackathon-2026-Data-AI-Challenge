export type Detection = { label: string; score: number; box: number[] }
export type Finding = { model_id: string; model_sha256: string; method: string; image_size: number[]; detections: Detection[]; damage_detected: boolean; confident: boolean }

export function imageFinding(input: unknown): Finding | undefined {
  if (!input || typeof input !== 'object') return undefined
  const value = input as Partial<Finding>
  if (typeof value.model_id !== 'string' || typeof value.method !== 'string' || typeof value.model_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(value.model_sha256) || typeof value.damage_detected !== 'boolean' || typeof value.confident !== 'boolean' || !Array.isArray(value.image_size) || value.image_size.length !== 2 || value.image_size.some((n) => !Number.isFinite(n) || n <= 0) || !Array.isArray(value.detections)) return undefined
  const [width, height] = value.image_size
  if (value.detections.some((d) => !d || typeof d.label !== 'string' || typeof d.score !== 'number' || !Number.isFinite(d.score) || d.score < 0 || d.score > 1 || !Array.isArray(d.box) || d.box.length !== 4 || d.box.some((n) => !Number.isFinite(n)) || d.box[0] < 0 || d.box[1] < 0 || d.box[2] > width || d.box[3] > height || d.box[2] <= d.box[0] || d.box[3] <= d.box[1])) return undefined
  return value as Finding
}
