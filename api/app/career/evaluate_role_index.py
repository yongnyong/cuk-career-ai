"""Source-bounded role retrieval smoke evaluation, not a domain benchmark."""
import json
from pathlib import Path
from time import perf_counter
from .role_index import RoleIndex
from .role_sections import extract_role_tables, role_chunks
from .qwen_embeddings import QwenEmbeddings
from .opportunity_search import posting_sections


def main():
    api = Path(__file__).resolve().parents[2]
    fixture = api / 'tests/fixtures/husteel_role_table.html'
    source = json.loads(fixture.with_suffix('.source.json').read_text(encoding='utf-8'))
    chunks = role_chunks(extract_role_tables(fixture.read_text(encoding='utf-8'), source_url=source['url']))
    index = RoleIndex(api / '.collection/role-v2.db')
    started = perf_counter()
    build = index.build('hist-eb2afac63447ad1feabb', chunks)
    elapsed = perf_counter() - started
    old = json.loads((api / 'tests/fixtures/husteel_explanation.json').read_text(encoding='utf-8'))['posting']
    baseline_sections = [s for s in posting_sections([old]) if not s.section_id.startswith('title:')]
    baseline = QwenEmbeddings(api / 'qwen-vectors.db')
    # Reuse this process's encoder, but leave the original vector DB untouched.
    cases = [('생산관리 보세사 자격 필수', '생산관리'), ('설비 전기 PLC 경력 3년', '설비-전기'),
             ('해외영업 수출판매', '해외영업'), ('제조업 회계 원가 회계감사', '회계')]
    results = []
    for query, expected in cases:
        started = perf_counter()
        hits = index.search(query, limit=3)
        baseline.encoder = index.encoder.encoder
        old_scores = baseline.scores({s.id for s in baseline_sections}, query)
        old_order = sorted(baseline_sections, key=lambda s: -old_scores.get(s.id, -1))
        old_hit = old_order[0].citation() if old_order and old_order[0].id in old_scores else None
        results.append(dict(query=query, expectedRole=expected, hits=hits,
            baselineWithinPostingQuote=old_hit,
            firstRoleCorrect=bool(hits and hits[0]['roleTitle'] == expected), seconds=perf_counter()-started))
    report = dict(scope='single expired posting, hand-authored smoke queries; not independent gold',
                  comparison='within-posting cosine passage comparison, not global production ranking',
                  baselineVectorCoverage=baseline.covers({s.id for s in baseline_sections}),
                  build=build, buildSeconds=elapsed, results=results)
    target = api / '.collection/role-v2-evaluation.json'
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(dict(build=build, buildSeconds=elapsed,
                         top1Correct=sum(r['firstRoleCorrect'] for r in results), cases=len(results))))


if __name__ == '__main__':
    main()
