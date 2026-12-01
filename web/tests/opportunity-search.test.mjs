import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";
registerHooks({ resolve(s,c,next) {
  return next(c.parentURL?.endsWith(".ts") && s.startsWith(".") && !s.endsWith(".ts") ? s + ".ts" : s, c);
}});
const { retrievedRecommendations, opportunityQuery } = await import("../src/lib/opportunitySearch.ts");
const { PERSONAS } = await import("../src/lib/data/personas.ts");
const { recommend } = await import("../src/lib/engine.ts");
const profile = { ...PERSONAS.find(p => p.profile.departmentId === "ai").profile,
  pseudoId: "private-person-id", grade: 3 };
const now = new Date("2026-11-24T09:00:00+09:00");
function posting(id, required = []) {
  return {
    id, title: "응답 품질 검수 담당", org: "테스트", type: "채용", jobs: [], required, preferred: [],
    source: { name: "테스트", url: "https://example.edu/" + id }, applyUrl: "https://example.edu/" + id,
    isVirtual: false, documents: [], sections: [{ id: "duties", title: "업무", text: "LLM 답변 비교 평가와 SQL 활용 우대" }],
    versions: [{ version: 1, checkedAt: now.toISOString(), deadline: "2026-12-31T23:59:00+09:00" }],
    confidence: 1, reviewed: true,
  };
}
function hit(o) {
  return { postingId: o.id, version: 1, score: 1, evidence: [{
    postingId: o.id, version: 1, sectionId: "duties:0",
    quote: o.sections[0].text, sourceUrl: o.source.url,
  }] };
}
function result(hits) {
  return { query: "LLM 답변 비교", mode: "keyword", indexVersion: "fixture", total: hits.length, nextOffset: null, hits };
}
test("startup search failure never disguises generic catalog items as personalized", () => {
  const founder = { ...profile, careerInterest: "startup", jobId: "founder" };
  const row = { ...posting("generic"), type: "창업지원" };
  assert.deepEqual(retrievedRecommendations([row], founder, now, null), []);
  assert.deepEqual(retrievedRecommendations([row], founder, now, result([])), []);
  assert.match(opportunityQuery(founder, { idea: "법률 플랫폼", support: "시제품 제작비" }), /법률 플랫폼.*시제품 제작비/);
});
test("retrieval can discover unclassified work while preserving qualification checks", () => {
  const unknown = posting("unknown");
  const ineligible = posting("fourth-year", [{ key: "grade", label: "4학년", grades: [4], src: "duties" }]);
  assert.equal(recommend([unknown], profile, now).length, 0);
  const recommendations = retrievedRecommendations([ineligible, unknown], profile, now, result([hit(ineligible), hit(unknown)]));
  assert.deepEqual(recommendations.map(r => r.opp.id), [unknown.id]);
  assert.equal(recommendations[0].verdict, "pass");
  assert.ok(recommendations[0].reasons[0].includes("탐색"));
});
test("filtering refills beyond the former top-eight boundary and retains server rank", () => {
  const rows = Array.from({ length: 12 }, (_, i) => posting("posting-" + i,
    i < 10 ? [{ key: "grade", label: "4학년", grades: [4], src: "duties" }] : []));
  const recommendations = retrievedRecommendations(rows, profile, now, result(rows.map(hit)));
  assert.deepEqual(recommendations.map(r => r.opp.id), ["posting-10", "posting-11"]);
});
test("successful zero results stay empty, and retrieval failure uses existing recommendation", () => {
  const rows = [posting("one")];
  assert.deepEqual(retrievedRecommendations(rows, profile, now, result([])), []);
  assert.deepEqual(retrievedRecommendations(rows, profile, now, null), recommend(rows, profile, now));
});
test("stale versions and invented quotations cannot enter the recommended list", () => {
  const row = posting("one");
  const stale = { ...hit(row), version: 2 };
  const forged = hit(row);
  forged.evidence[0].quote = "SQLD 필수";
  assert.equal(retrievedRecommendations([row], profile, now, result([stale, forged])).length, 0);
});
test("expired results remain preparation references with their original qualification verdict", () => {
  const expired = posting("past");
  expired.versions[0].deadline = "2026-11-01T23:59:00+09:00";
  const ineligible = posting("fourth-year", [{ key: "grade", label: "4학년", grades: [4], src: "duties" }]);
  const references = retrievedRecommendations([expired, ineligible], profile, now,
    result([hit(expired), hit(ineligible)]), "preparation");
  assert.deepEqual(references.map(r => r.opp.id), ["past", "fourth-year"]);
  assert.equal(references[1].verdict, "fail");
  assert.ok(references[0].reasons[0].includes("지난 공고"));
  assert.ok(references[1].reasons[0].includes("지원 조건 준비"));
});
test("employment and startup query construction excludes personal identifiers and scores", () => {
  assert.ok(!opportunityQuery(profile).includes("private-person-id"));
  const startup = { ...profile, careerInterest: "startup", startup: { region: "부산", birthYear: 2003 } };
  const query = opportunityQuery(startup, { idea: "학원 상담 요약 AI", customer: "학원장", goal: "판로 상담" });
  assert.equal(query, "학원 상담 요약 AI 학원장 판로 상담");
  assert.ok(!query.includes("2003") && !query.includes("부산"));
});

test("common held qualifications cannot redirect a counseling profile's search", () => {
  const p = PERSONAS.find(p => p.id === "demo-jiwoo").profile;
  assert.equal(opportunityQuery(p), opportunityQuery({ ...p, skills: { "SK-SQLD": "self", "SK-COMP": "self" } }));
  assert(!opportunityQuery(p).includes("학교에서"));
});

test("unclassified counseling candidates need concrete work in verified source text", () => {
  const p = PERSONAS.find(p => p.id === "demo-jiwoo").profile;
  const restaurant = { ...posting("restaurant"), title: "홀 근무자", sections: [
    { id: "duties", title: "업무", text: "고객 전화상담과 상품 판매" }] };
  const counselor = { ...posting("counselor"), title: "심리상담", sections: [
    { id: "duties", title: "업무", text: "내담자 심리검사와 상담면접을 보조합니다." }] };
  const metadata = { ...hit(counselor), evidence: [{ ...hit(counselor).evidence[0],
    basis: "metadata", sectionId: "title:0", quote: counselor.title }] };
  assert.equal(retrievedRecommendations([counselor], p, now, result([metadata])).length, 0);
  const rows = [restaurant, counselor];
  assert.deepEqual(retrievedRecommendations(rows, p, now, result(rows.map(hit))).map(r => r.opp.id), ["counselor"]);
});

test("retrieval preserves rule-backed candidates even when text is sparse or no hits are returned", () => {
  const mapped = { ...posting("mapped"), jobs: [profile.jobId], sections: [] };
  assert.equal(recommend([mapped], profile, now).length, 1);
  assert.deepEqual(retrievedRecommendations([mapped], profile, now, result([])).map(r => r.opp.id), ["mapped"]);
});

test("AI industry mentions and common Python preferences do not establish AI work", () => {
  const row = posting("news");
  row.sections[0].text = "인공지능 업계 소식과 Python 사용 우대";
  assert.equal(retrievedRecommendations([row], profile, now, result([hit(row)])).length, 0);
});

