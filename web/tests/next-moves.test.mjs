import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { test } from 'node:test';
registerHooks({ resolve(s, c, next) { return next(c.parentURL?.endsWith('.ts') && s.startsWith('.') && !s.endsWith('.ts') ? s + '.ts' : s, c); } });
const { nextMoves, coachQuestion } = await import('../src/lib/nextMoves.ts');
const { buildCareerPath } = await import('../src/lib/engine.ts');
const { unifiedTree } = await import('../src/lib/treeProgression.ts');
const { PERSONAS } = await import('../src/lib/data/personas.ts');

const node = (skill, extra = {}) => ({ skill, name: skill, kind: '프로젝트', required: false, prereq: [], depth: 1, state: 'none', locked: false, opportunities: [], ...extra });

test('finishing a node changes which nodes are suggested next and says why', () => {
  const tree = (done) => [
    node('A', { state: done ? 'self' : 'none' }),
    node('B', { prereq: ['A'], locked: !done }),
    node('C', { required: true }),
    node('D'), node('E'), node('F', { locked: true, prereq: ['Z'] }),
    node('GROUP', { groupChildren: ['D'] }),
  ];
  const before = nextMoves(tree(false));
  assert.deepEqual(before.map(m => m.skill), ['A', 'C', 'D']);
  assert.match(before[0].reason, /끝내면 ‘B’이\(가\) 열려요/);
  const after = nextMoves(tree(true), { lastDone: 'A' });
  assert.deepEqual(after.map(m => m.skill), ['B', 'C', 'D']);
  assert.match(after[0].reason, /방금 ‘A’을\(를\) 끝내서 열렸어요/);
  assert(after.every(m => !['A', 'F', 'GROUP'].includes(m.skill)));
  assert.equal(nextMoves([node('X', { state: 'self' })]).length, 0);
});

test('open postings and employer requirements outrank a plain track node', () => {
  const posting = id => ({ id, isVirtual: false });
  const tree = [
    node('PLAIN', { required: true }),
    node('POSTED', { opportunities: [posting('p1'), posting('p2'), { id: 'v', isVirtual: true }] }),
    node('ASKED', { evidence: [{ basis: 'required', reference: { id: 'r1' } }, { basis: 'required', reference: { id: 'r1' } }] }),
  ];
  const moves = nextMoves(tree);
  assert.deepEqual(moves.map(m => m.skill), ['POSTED', 'ASKED', 'PLAIN']);
  assert.equal(moves[0].reason, '지금 열린 공고 2건이 이 준비를 봐요');
  assert.equal(moves[1].reason, '공고 1곳이 필수로 적었어요');
  // 어학 시험은 셋 안에 하나만
  const lang = id => node(id, { kind: '어학', opportunities: [posting(id + '1'), posting(id + '2'), posting(id + '3')] });
  assert.deepEqual(nextMoves([lang('OPIC'), lang('JLPT'), lang('HSK'), node('PLAIN', { required: true }), node('OTHER')]).map(m => m.skill), ['OPIC', 'PLAIN', 'OTHER']);
});

test('every employment demo account gets three suggestions that react to a completion', () => {
  for (const persona of PERSONAS.filter(p => p.profile.careerInterest !== 'startup')) {
    const shown = (profile) => {
      const path = buildCareerPath(profile, [], new Date('2026-12-04'), []);
      return unifiedTree(path.tree, 'employment', path.recommendedQuest?.skillId);
    };
    const before = nextMoves(shown(persona.profile));
    assert.equal(before.length, 3, persona.id);
    const done = before[0];
    const after = nextMoves(shown({ ...persona.profile, skills: { ...persona.profile.skills, [done.skill]: 'self' } }), { lastDone: done.skill });
    assert.equal(after.length, 3, persona.id);
    assert(!after.some(m => m.skill === done.skill), persona.id);
    assert.notDeepEqual(after.map(m => m.skill), before.map(m => m.skill), persona.id);
    assert.match(coachQuestion(done.name, after), /방금 ‘.+’ 노드를 완료했어\. 다음 후보는 ‘.+’, ‘.+’, ‘.+’인데/);
  }
});
