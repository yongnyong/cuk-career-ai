import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
registerHooks({ resolve(s, c, next) { return next(c.parentURL?.endsWith('.ts') && s.startsWith('.') && !s.endsWith('.ts') ? s + '.ts' : s, c); } });
const { buildCareerPath } = await import('../src/lib/engine.ts');
const { nodeWeights, layoutRadial, layoutFocus, advantagesOf, descendantRings, stageParents, overviewTree, ringOf, RADIAL_RX, RADIAL_RY } = await import('../src/lib/treeRadial.ts');
const { JOBS } = await import('../src/lib/data/catalog.ts');
const { PERSONAS } = await import('../src/lib/data/personas.ts');
const data = JSON.parse(readFileSync(new URL('../src/lib/data/startupCatalog.json', import.meta.url)));
const now = new Date('2026-11-21');

const node = (skill, extra = {}) => ({ skill, name: skill, kind: '역량', required: false, prereq: [], depth: 0, state: 'none', locked: false, opportunities: [], ...extra });
const opp = (id, extra = {}) => ({ id, type: '채용', title: id, org: `${id} 회사`, jobs: [], isVirtual: false, ...extra });

test('required nodes backed by postings are drawn larger than unsupported ones', () => {
  const tree = [
    node('A', { required: true, evidence: [{ basis: 'required', reference: { id: 'p1' } }] }),
    node('B', { prereq: ['A'] }),
    node('C'),
    node('D'),
  ];
  const weights = nodeWeights(tree);
  assert.equal(weights.get('A').tier, 3);
  assert.equal(weights.get('C').tier, 1);
  assert(weights.get('A').score > weights.get('B').score);
});

test('a tree with no signal at all keeps every node the same size', () => {
  const weights = nodeWeights([node('A'), node('B')]);
  assert.deepEqual([...weights.values()].map(w => w.tier), [2, 2]);
});

test('virtual postings do not add weight', () => {
  const weights = nodeWeights([node('A', { opportunities: [opp('v', { isVirtual: true })] }), node('B')]);
  assert.equal(weights.get('A').score, 0);
});

test('every track lays out radially with later stages further out and no overlapping nodes', () => {
  const profiles = [...JOBS.map(job => ({ ...PERSONAS[0].profile, jobId: job.id, skills: {} })), PERSONAS.at(-1).profile];
  for (const p of profiles) {
    const tree = buildCareerPath(p, data.opportunities, now, [], data).tree;
    if (!tree.length) continue;
    const { positions, rings } = layoutRadial(tree);
    assert.equal(positions.size, tree.length, p.jobId);
    const radius = s => Math.hypot(positions.get(s).x / RADIAL_RX, positions.get(s).y / RADIAL_RY);
    for (const n of tree) for (const parent of n.prereq) {
      assert(radius(parent) <= radius(n.skill) + 0.01, `${p.jobId}: ${parent} → ${n.skill}`);
    }
    assert.deepEqual(rings.map(r => r.r), rings.map(r => r.r).sort((a, b) => a - b));
    const points = [...positions.values()];
    // 전체 보기 노드는 최대 112×86px(원형 아이콘 + 이름)
    for (let i = 0; i < points.length; i++) for (let j = i + 1; j < points.length; j++) {
      const dx = Math.abs(points[i].x - points[j].x), dy = Math.abs(points[i].y - points[j].y);
      assert(dx >= 112 || dy >= 86, `${p.jobId}: nodes ${i} and ${j} overlap (${dx.toFixed(0)}, ${dy.toFixed(0)})`);
    }
  }
});

test('original radial cards reserve their full text bounds', () => {
  for (const persona of PERSONAS) {
    const tree = buildCareerPath(persona.profile, data.opportunities, now, [], data).tree;
    const wide = layoutRadial(tree, 'employment', { spacing: 180, firstRadius: 180 });
    const points = [...wide.positions.values()];
    for (let i = 0; i < points.length; i++) for (const b of points.slice(i + 1)) {
      assert.ok(Math.abs(points[i].x - b.x) >= 112 || Math.abs(points[i].y - b.y) >= 128, persona.id);
    }
  }
});

test('card layout places every track without any card touching another or the hub', () => {
  const box = { w: 126, h: 170 };
  const profiles = [...JOBS.map(job => ({ ...PERSONAS[0].profile, jobId: job.id, skills: {} })), ...PERSONAS.map(p => p.profile)];
  for (const p of profiles) {
    const tree = buildCareerPath(p, data.opportunities, now, [], data).tree;
    if (!tree.length) continue;
    const tight = layoutRadial(tree, 'employment', { box });
    assert.equal(tight.positions.size, tree.length, p.jobId);
    assert.deepEqual(tight.rings.map(r => r.r), tight.rings.map(r => r.r).sort((x, y) => x - y));
    const points = [...tight.positions.values()];
    for (let i = 0; i < points.length; i++) {
      assert(Math.abs(points[i].x) >= box.w / 2 + 72 || Math.abs(points[i].y) >= box.h / 2 + 34, `${p.jobId}: node ${i} covers the hub`);
      for (const b of points.slice(i + 1)) {
        assert(Math.abs(points[i].x - b.x) >= box.w || Math.abs(points[i].y - b.y) >= box.h, `${p.jobId}: cards overlap`);
      }
    }
  }
});

test('focus view shows what a node unlocks and where it helps, without virtual postings', () => {
  const tree = [
    node('A', { evidence: [{ basis: 'preferred', reference: { id: 'old', organization: '옛 회사', historical: true } }],
      opportunities: [opp('o1', { jobs: ['data-analyst'] }), opp('v', { isVirtual: true })] }),
    node('B', { prereq: ['A'], depth: 1, opportunities: [opp('o2')] }),
    node('C', { prereq: ['B'], depth: 2 }),
    node('D'),
  ];
  assert.deepEqual(descendantRings(tree, 'A').map(r => r.map(n => n.skill)), [['B'], ['C']]);
  const advantages = advantagesOf(tree, 'A', [], now);
  assert.deepEqual(advantages.map(a => a.count).reduce((s, c) => s + c, 0), 3);
  assert(!advantages.some(a => a.orgs.includes('v 회사')));
  assert(advantages.some(a => a.orgs.includes('옛 회사')));
  const focus = layoutFocus(tree, 'A');
  assert.deepEqual(focus.positions.get('A'), { x: 0, y: 0 });
  assert(!focus.positions.has('D'));
  assert.equal(focus.advantagePositions.size, advantages.length);
});

test('a node shared by several tracks points to those jobs and the open postings filed under them', () => {
  const job = JOBS.find(j => j.nodes.length > 2);
  const skill = job.nodes[0].skill;
  const tree = [node(skill)];
  const future = new Date(now.getTime() + 7 * 864e5).toISOString();
  const posting = opp('open-1', { jobs: [job.id], versions: [{ deadline: future }] });
  const closed = opp('closed-1', { jobs: [job.id], versions: [{ deadline: '2026-01-01T00:00:00Z' }] });
  const advantages = advantagesOf(tree, skill, [posting, closed], now, job.id);
  const mine = advantages.find(a => a.id === `job:${job.id}`);
  assert.equal(mine.detail, '내 목표 직무');
  assert.equal(mine.count, 1);
  assert.deepEqual(mine.orgs, ['open-1 회사']);
});

test('overview shows two stages and every other node is reached by drilling into a node', () => {
  for (const persona of PERSONAS) {
    const tree = buildCareerPath(persona.profile, data.opportunities, now, [], data).tree;
    if (!tree.length) continue;
    const overview = overviewTree(tree);
    // 포트폴리오 완성 노드는 단계와 상관없이 전체 보기에 나오고, 묶음(어학)에 든 노드는 접혀 있다
    assert(new Set(overview.filter(n => !n.portfolioSources).map(n => ringOf(n.depth))).size <= 2, persona.id);
    assert(overview.every(n => !n.groupParent), persona.id);
    assert.deepEqual(overview.filter(n => n.portfolioSources).map(n => n.skill), tree.filter(n => n.portfolioSources).map(n => n.skill), persona.id);
    const parents = stageParents(tree);
    const stage = new Map(tree.map(n => [n.skill, ringOf(n.depth)]));
    // 부모는 항상 더 안쪽 단계이고, 가장 안쪽 단계만 부모가 없다
    for (const n of tree) {
      const parent = parents.get(n.skill);
      if (parent) assert(stage.get(parent) < stage.get(n.skill), `${persona.id}: ${n.skill}`);
      else assert.equal(stage.get(n.skill), Math.min(...stage.values()), `${persona.id}: ${n.skill}`);
    }
    // 전체 보기에서 시작해 두 단계씩 들어가면 모든 노드가 나온다
    const seen = new Set(overview.map(n => n.skill));
    let frontier = [...seen];
    while (frontier.length) {
      const next = frontier.flatMap(skill => descendantRings(tree, skill, 2, parents).flat().map(n => n.skill)).filter(skill => !seen.has(skill));
      next.forEach(skill => seen.add(skill));
      frontier = [...new Set(next)];
    }
    assert.equal(seen.size, tree.length, persona.id);
    // 하위 트리 화면에서도 카드(여백 포함 126×170)가 겹치지 않는다
    for (const n of tree) {
      const points = [...layoutFocus(tree, n.skill, [], now, undefined, parents).positions.values()];
      for (let i = 0; i < points.length; i++) for (const b of points.slice(i + 1)) {
        assert(Math.abs(points[i].x - b.x) >= 126 || Math.abs(points[i].y - b.y) >= 170, `${persona.id}: ${n.skill} focus cards overlap`);
      }
    }
  }
});
