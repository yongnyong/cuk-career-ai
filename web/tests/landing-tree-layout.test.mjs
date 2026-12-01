import assert from 'node:assert/strict';
import { test } from 'node:test';
import { spacePreview } from '../src/lib/landingTreeLayout.ts';

test('dense preview keeps nodes apart and reserves the goal and label space', () => {
  const input = Array.from({ length: 52 }, (_, i) => {
    const angle = i * Math.PI * 2 / 13;
    const radius = 25 + Math.floor(i / 13) * 55;
    return { id: String(i), name: 'AWS Certified Machine Learning Engineer', tier: i % 3 + 1,
      x: 320 + Math.cos(angle) * radius * 1.3, y: 280 + Math.sin(angle) * radius };
  });
  const before = structuredClone(input);
  const result = spacePreview(input);
  assert.deepEqual(input, before);
  assert.equal(result.points.length, 52);
  for (const [i, p] of result.points.entries()) {
    assert.ok(Math.hypot(p.x - 320, p.y - 280) >= 75.9);
    for (const q of result.points.slice(i + 1)) assert.ok(Math.hypot(p.x - q.x, p.y - q.y) >= 29.8);
  }
  const overlaps = (a, b) => a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
  const labels = [...result.labels.values()];
  assert.ok(labels.length > 0 && labels.length <= 6);
  for (const [i, box] of labels.entries()) {
    assert.ok(box.x >= 8 && box.x + box.w <= 632);
    assert.ok(box.lines.every(line => line.length <= 8));
    assert.ok(!overlaps(box, { x: 262, y: 222, w: 116, h: 116 }));
    for (const p of result.points) assert.ok(!overlaps(box, { x: p.x - 14, y: p.y - 14, w: 28, h: 28 }));
    for (const other of labels.slice(i + 1)) assert.ok(!overlaps(box, other));
  }
});
