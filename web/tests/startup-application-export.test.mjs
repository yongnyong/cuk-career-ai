import assert from 'node:assert/strict';
import { test } from 'node:test';
import { registerHooks } from 'node:module';
registerHooks({ resolve(s, c, next) {
  return next(c.parentURL?.endsWith('.ts') && s.startsWith('.') && !s.endsWith('.ts') ? s + '.ts' : s, c);
} });
const { startupApplicationText } = await import('../src/lib/startupApplicationExport.ts');

test('exports saved facts with missing fields and changed evidence visible', () => {
  const plan = { application: { source_url: 'https://school.example/form', fields: {
    name: { value: '팀이 정한 이름', status: 'edited', sources: ['사용자 직접 수정'] },
    overview: { value: 'AI 진로 서비스', status: 'draft', sources: ['아이디어'] },
    problem: { value: '', status: 'missing', sources: [] },
  } } };
  const text = startupApplicationText(plan, { overview: true });
  assert.ok(text.includes('팀이 정한 이름'));
  assert.ok(text.includes('[추가 정보 필요]'));
  assert.ok(text.includes('[근거 자료 변경 · 검토 필요]'));
  assert.ok(!text.includes('매출'));
  assert.throws(() => startupApplicationText({}));
});
