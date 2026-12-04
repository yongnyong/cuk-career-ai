import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { existsSync } from 'node:fs';
import { test } from 'node:test';
registerHooks({ resolve(s, c, next) { return next(c.parentURL?.endsWith('.ts') && s.startsWith('.') && !s.endsWith('.ts') ? s + '.ts' : s, c); } });
const { outfitFor, hayangStage, hayangImage, evolution } = await import('../src/lib/hayang.ts');
const { JOBS } = await import('../src/lib/data/catalog.ts');

test('evolution follows the share of completed nodes, but the home stage also needs proof', () => {
  assert.deepEqual([0, 14, 15, 34, 35, 59, 60, 89, 90, 100].map(p => hayangStage(p)), [1, 1, 2, 2, 3, 3, 4, 4, 4, 4]);
  assert.deepEqual([89, 90, 100].map(p => hayangStage(p, true)), [4, 5, 5]);
  const tree = (done, total) => Array.from({ length: total }, (_, i) => ({ state: i < done ? 'self' : 'none' }));
  assert.deepEqual(evolution(tree(0, 19)), { pct: 0, stage: 1, done: 0, total: 19, toNext: 3, proofsNeeded: 0 });
  assert.equal(evolution(tree(3, 19)).stage, 2);
  assert.equal(evolution(tree(7, 19)).stage, 3);
  assert.deepEqual(evolution(tree(19, 19), 1), { pct: 100, stage: 4, done: 19, total: 19, toNext: 0, proofsNeeded: 2 });
  assert.deepEqual(evolution(tree(12, 19), 3), { pct: 63, stage: 4, done: 12, total: 19, toNext: 6, proofsNeeded: 0 });
  assert.equal(evolution(tree(17, 19), 3).stage, 4); // 17/19 = 89%
  assert.equal(evolution(tree(18, 19), 3).stage, 5);
  assert.equal(evolution(tree(19, 19), 3).toNext, null);
  assert.equal(evolution([]).stage, 1);
});

test('every job gets an outfit whose image exists, department tracks follow their base job', () => {
  for (const job of JOBS) {
    const outfit = outfitFor(job.id);
    assert(existsSync(new URL(`../public${hayangImage(2, outfit)}`, import.meta.url)), `${job.id} → ${outfit}`);
  }
  assert(existsSync(new URL(`../public${hayangImage(1, 'dev')}`, import.meta.url)));
  assert.equal(outfitFor('psy-counsel'), 'care');
  assert.equal(outfitFor('clinical'), 'medical');
  assert.equal(outfitFor('psy-counsel', true), 'startup');
});

test('the presenter demo account evolves when one more node of their own is added and completed', async () => {
  const { PERSONAS } = await import('../src/lib/data/personas.ts');
  const { buildCareerPath } = await import('../src/lib/engine.ts');
  const profile = PERSONAS.find(p => p.id === 'demo-hoyong').profile;
  const path = buildCareerPath(profile, [], new Date('2026-12-04'), []);
  assert(path.treeProgress.pct > 0);
  const done = path.tree.filter(n => n.state !== 'none').length;
  assert.equal(done, 7);
  // 운영에서는 열린 공고가 노드를 더해 트리가 58개 안팎이 된다. 그 범위에서 발표 흐름이 성립해야 한다:
  // 노드 하나(빅데이터분석기사)를 완료하고, 내 노드 하나를 추가·완료하면 진화한다
  for (let total = 56; total <= 61; total++) {
    const tree = Array.from({ length: total }, (_, i) => ({ state: i < done ? 'self' : 'none' }));
    const before = evolution(tree);
    assert.deepEqual([before.stage, before.toNext], [1, 2], `전체 ${total}개`);
    const one = tree.map((n, i) => (i === done ? { state: 'self' } : n));
    assert.equal(evolution(one).stage, 1, `전체 ${total}개에서 노드 하나 완료`);
    assert.equal(evolution([...one, { state: 'self' }]).stage, 2, `전체 ${total}개에 내 노드 완료`);
    assert.equal(evolution([...one, { state: 'none' }]).stage, 1, `전체 ${total}개에 내 노드 추가만`);
  }
});
