import assert from 'node:assert/strict'
import { test } from 'node:test'
import { imageFinding } from '../src/image-analysis-data.ts'

test('image findings retain original coordinates and reject malformed model outputs', () => {
  const value = { model_id: 'relu_yolo26s_o2m', model_sha256: '1ba9eb619bebd965847d37a1f1ec67c9a187c2b77d443d85652b62dad79d6df3', method: 'yolo-onnx-v1', image_size: [204, 153], damage_detected: true, confident: false, detections: [{ label: 'tear', score: 0.3041, box: [54.8, 47.4, 78, 70.4] }] }
  assert.deepEqual(imageFinding(value), value)
  assert.equal(imageFinding({ ...value, detections: [{ ...value.detections[0], box: [0, 0, 205, 20] }] }), undefined)
  assert.equal(imageFinding({ ...value, detections: [{ ...value.detections[0], score: NaN }] }), undefined)
  assert.equal(imageFinding({ ...value, image_size: [204, 0] }), undefined)
})
