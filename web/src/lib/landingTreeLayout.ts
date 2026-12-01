export type PreviewPoint = { id: string; x: number; y: number; tier: number; name: string };
export type LabelBox = { x: number; y: number; w: number; h: number; lines: string[] };
const overlaps = (a: { x: number; y: number; w: number; h: number }, b: { x: number; y: number; w: number; h: number }) =>
  a.x < b.x + b.w + 4 && a.x + a.w + 4 > b.x && a.y < b.y + b.h + 4 && a.y + a.h + 4 > b.y;

/** Reserve space for the goal, node targets and labels in the landing viewport. */
export function spacePreview(input: PreviewPoint[]) {
  const points = input.map(p => ({ ...p }));
  for (let pass = 0; pass < 150; pass++) {
    let moved = false;
    for (let i = 0; i < points.length; i++) {
      const a = points[i];
      for (const b of points.slice(i + 1)) {
        const dx = b.x - a.x, dy = b.y - a.y;
        const distance = Math.hypot(dx, dy);
        if (distance >= 30) continue;
        const ux = distance ? dx / distance : 1, uy = distance ? dy / distance : 0;
        const shift = (30 - distance) / 2 + .01;
        a.x -= ux * shift; a.y -= uy * shift;
        b.x += ux * shift; b.y += uy * shift;
        moved = true;
      }
    }
    for (const p of points) {
      const dx = p.x - 320, dy = p.y - 280, distance = Math.hypot(dx, dy);
      if (distance < 76) {
        p.x = 320 + (distance ? dx / distance : 1) * 76;
        p.y = 280 + (distance ? dy / distance : 0) * 76;
        moved = true;
      }
      p.x = Math.max(30, Math.min(610, p.x)); p.y = Math.max(30, Math.min(530, p.y));
    }
    if (!moved) break;
  }
  const occupied = [{ x: 262, y: 222, w: 116, h: 116 },
    ...points.map(p => ({ x: p.x - 14, y: p.y - 14, w: 28, h: 28 }))];
  const labels = new Map<string, LabelBox>();
  for (const p of [...points].sort((a, b) => b.tier - a.tier)) {
    if (labels.size >= 6) break;
    const title = p.name.length > 16 ? p.name.slice(0, 15) + '…' : p.name;
    const lines = title.match(/.{1,8}/gu) ?? [];
    const w = 102, h = lines.length * 16 + 6;
    const candidates = [
      { x: p.x + 20, y: p.y - h / 2 }, { x: p.x - 20 - w, y: p.y - h / 2 },
      { x: p.x - w / 2, y: p.y - 20 - h }, { x: p.x - w / 2, y: p.y + 20 },
    ];
    const box = candidates.map(c => ({ ...c, w, h, lines })).find(c =>
      c.x >= 8 && c.y >= 8 && c.x + c.w <= 632 && c.y + c.h <= 552 && !occupied.some(b => overlaps(c, b)));
    if (box) { labels.set(p.id, box); occupied.push(box); }
  }
  return { points, labels };
}
