import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { test } from 'node:test';
registerHooks({ resolve(s, c, next) { return next(c.parentURL?.endsWith('.ts') && s.startsWith('.') && !s.endsWith('.ts') ? s + '.ts' : s, c); } });
const { replayScript, replayState, creationScript, beat, spawnBeat, BIG_BEAT } = await import('../src/lib/growthReplay.ts');

const node = (skill, depth, done) => ({ skill, name: skill, state: done ? 'self' : 'none', depth });
const tree = [node('C', 3, true), node('A', 0, true), node('B', 1, true), node('D', 4, false), node('E', 2, true), node('F', 1, false), node('G', 2, false), node('H', 3, false), node('I', 0, false), node('J', 4, false)];

test('the replay lights finished nodes from the inner stage outward and never the unfinished ones', () => {
  const events = replayScript(tree);
  assert.deepEqual(events.filter(e => e.type === 'node').map(e => e.skill), ['A', 'B', 'E', 'C']);
  assert.deepEqual(events.filter(e => e.type === 'ring').map(e => e.stage), [0, 1, 2, 3, 4]);
  assert.equal(events.at(-1).type, 'end');
  const end = replayState(events, events.length - 1);
  assert.deepEqual(end.lit, ['A', 'B', 'E', 'C']);
  assert.equal(end.stage, 3); // 4/10 = 40%
});

test('evolution cuts in exactly when the completion share crosses a threshold', () => {
  const events = replayScript(tree);
  const evolve = events.filter(e => e.type === 'evolve');
  assert.deepEqual(evolve.map(e => [e.from, e.to]), [[1, 2], [2, 3]]);
  assert.equal(events[events.indexOf(evolve[0]) - 1].skill, 'B'); // 2/10 = 20% ≥ 15%
  const full = replayScript(tree, true);
  assert.equal(full.filter(e => e.type === 'node').length, tree.length);
  assert.equal(replayState(full, full.length - 1).stage, 5); // 미리보기는 인증까지 마친 모습
  const allDone = tree.map(n => ({ ...n, state: 'self' }));
  const last = script => replayState(script, script.length - 1).stage;
  assert.equal(last(replayScript(allDone)), 4); // 인증이 없으면 다 채워도 자동차까지
  assert.equal(last(replayScript(allDone, false, true)), 5);
});

test('nodes are stamped one by one at first and then in a rapid run', () => {
  const beats = Array.from({ length: 60 }, (_, i) => beat(i));
  assert(beats[0] >= 450 && beats[1] < beats[0] && beats[3] < 250);
  assert(beats.every((ms, i) => i === 0 || ms <= beats[i - 1]));
  assert.equal(beats.at(-1), 55);
  assert(beats.filter(ms => ms === 55).length >= 45);
  const big = Array.from({ length: 58 }, (_, i) => node('N' + i, i % 5, true));
  const nodes = replayScript(big, true).filter(e => e.type === 'node');
  assert.deepEqual(nodes.map(e => e.ms), beats.slice(0, 58));
  assert(nodes.reduce((sum, e) => sum + e.ms, 0) < 6000);
});

test('tree creation shows every node, lights only finished ones, and ends on the current stage', () => {
  const events = creationScript(tree, 3);
  const spawns = events.filter(e => e.type === 'spawn');
  assert.equal(spawns.length, tree.length);
  assert.deepEqual(spawns.slice(0, 2).map(e => e.skill), ['A', 'I']);
  assert.deepEqual(spawns.filter(e => e.done).map(e => e.skill).sort(), ['A', 'B', 'C', 'E']);
  const half = replayState(events, events.indexOf(spawns[4]));
  assert.equal(half.shown.length, 5);
  assert(half.lit.every(id => half.shown.includes(id)));
  assert.equal(half.stage, 1);
  const end = replayState(events, events.length - 1);
  assert.equal(end.shown.length, tree.length);
  assert.deepEqual([...end.lit].sort(), ['A', 'B', 'C', 'E']);
  assert.equal(end.stage, 3);
  assert(!creationScript(tree, 1).some(e => e.type === 'evolve'));
});

test('tree creation introduces the first nodes slowly and big, then skips through the rest', () => {
  const beats = Array.from({ length: 50 }, (_, i) => spawnBeat(i));
  assert(beats.slice(0, 6).every(ms => ms >= 700));
  assert.equal(beats.filter(ms => ms >= BIG_BEAT).length, 7);
  assert(beats.slice(11).every(ms => ms === 45));
  assert(beats.reduce((sum, ms) => sum + ms, 0) < 8000);
});
