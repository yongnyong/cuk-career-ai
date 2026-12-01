# PR 준비 검수 — 2026-12-01

대상: `jh_261128_model` 작업본. 비교 대상은 fetch로 확인한 `origin/main`의 `8c23fb4`.
커밋·푸시·배포·실제 main 병합은 하지 않았다. 기존 DB와 벡터를 보존했다.

## 이번 수정

- 공고 상세 `web/src/app/opportunities/[id]/Detail.tsx`의 변경 이력 카드와 사용하지 않는 History 아이콘 import 제거.
- 원문 버전 데이터와 검색 근거의 최신 버전 검증은 유지. 화면의 변경 이력 목록만 제거.

## 검증 결과

- API 루트 전체 pytest: **499 passed**, 73 warnings, 16.10초. 이전 tests/ 폴더만 실행한 232개보다 넓은 범위다.
- 프론트 Node 테스트: **95개 통과**.
- TypeScript `node node_modules/typescript/bin/tsc --noEmit`: 통과.
- `CAREER_WEB_DIST_DIR=.next-verify` 프로덕션 빌드: 통과, 16페이지 생성.
- `git diff --check`: 통과. LF/CRLF 안내만 있음.
- 변경 및 미추적 텍스트 파일에서 Google/AWS/GitHub 키·개인키의 대표 패턴 미발견. 이 검사는 모든 비밀의 부재를 보증하는 검사는 아니다.
- DB/ZIP/.env/개인키가 Git 추적 파일에 포함되지 않음을 확인. 전달 ZIP, 모델 캐시, 수집 파일은 ignore 상태.

## PR 통합 전에 해결할 사항

### P1: 최신 main과의 충돌

현재 HEAD에서 main까지 12개 커밋이 추가됐다. 공통 조상/현재 작업 파일/main 파일을 `git merge-file -p`로 임시 파일에서 비교했다. 실제 작업 파일·인덱스는 변경하지 않았다.

예상 충돌 파일 9개:

- api/app/assistant/router.py
- api/app/assistant/startup_tasks.py
- api/app/career/opportunity_rag.py
- api/app/career/opportunity_search.py
- api/tests/test_assistant_service.py
- web/src/app/opportunities/[id]/Detail.tsx
- web/src/app/tree/page.tsx
- web/src/lib/store.tsx
- web/src/lib/types.ts

이 목록은 작업본 기준 텍스트 병합 예측이며, 실제 커밋 병합 결과를 대신하지 않는다.

### P1: RAG와 main 상담 코드의 인터페이스를 함께 유지해야 함

main은 `explain(..., include_evidence_ids=False)`, `analyze(...)`, `format_explanation(..., omit_urls=())`를 추가했다. 현재 작업본은 `index_version`, `focus`, stale/insufficient 판정과 검증된 검색 결과만의 근거 선택을 추가했다.

통합 시 main의 새 상담 흐름과 해당 인터페이스를 유지하면서 현재 작업본의 검증 기능을 함께 이식해야 한다. 현재 작업본의 opportunity_rag.py 전체로 main을 교체하면 main의 호출부에서 import/키워드 인자 오류가 날 수 있다. 반대로 main 전체를 선택하면 모델 실패 시 첫 문단을 근거로 채우는 이전 fallback이 복구된다. 동일 공고·버전·실제 검색 결과로 제한하는 회귀 테스트를 유지해야 한다.

main의 search는 `posting_ids`, `allow_embeddings` 인자를 추가했다. 현재 작업본의 검색 개선에 이 인자를 함께 유지해야 한다.

### P1: 챗봇·트리 상태 통합 후 재검증 필요

main에서 대화 저장/개인화 노드 생성, 공고 로딩 후 진화 판정, 시연 계정이 변경됐다. store/types/tree를 현재 파일로 덮어쓰지 말고 main 흐름에 indexVersion/focus와 신청서 패널의 안정적인 project_id 키를 반영해야 한다. startup_plan.py는 텍스트 병합 예측상 충돌이 없지만 main 변경이 크므로 완료 이력과 output 변경의 의미적 통합 검증이 필요하다.

검증 순서: 로그인 → 대화 저장 → 개인 노드 생성 → 공고 로딩 → 트리 완료 → 목표 변경 → 기존 완료 유지 → 공고 근거 최신 버전 검증 → 초안 저장/다운로드.

## 배포 및 품질 한계

- Qwen 모델과 임베딩 DB는 Git으로 전달되지 않는다. 별도 전달 ZIP과 모델 설치가 필요하다. 운영 환경에서 keyword fallback만 작동하는 것을 Qwen 성공으로 보고하지 말 것.
- 실제 Gemini 생성은 최근 503/timeout으로 검증하지 못했다. 로컬 테스트 성공과 외부 모델 정상 작동은 별도다.
- 직무별 표 추출 v2는 실험 전용이다. 기존 전체 벡터를 대체하지 않는다.
- 검색 평가의 기존 excerpt 라벨에는 미판정이 남아 있다. 전체 검색 품질 향상을 확정하지 않는다.
- 현재 작업본의 통과 결과는 최신 main과 통합한 코드의 통과 결과가 아니다. 병합 후 위 검사를 다시 실행해야 한다.

## PR 설명 초안

제목: `공고 추천 근거 검증 및 로컬 Qwen 검색 지원, 창업 초안 개선`

공고 추천 근거가 실제 검색 결과와 최신 원문 버전에 속하는지 검증하고, 근거가 부족하거나 공고가 바뀐 경우 해당 상태를 표시합니다. 로컬 Qwen 검색의 캐시·시작 준비 및 공개 공고/임베딩 전달 도구를 추가하고, 창업 퀘스트 완료 이력과 신청서 초안의 누락 정보 처리를 개선했습니다. 공고 상세의 변경 이력 패널을 제거했습니다.

검증: 현 작업본 API 499개, 프론트 95개 테스트 및 TypeScript/프로덕션 빌드 통과. 최신 main 통합 후 재검증 필요. 모델 가중치·임베딩 DB·API 키는 PR에 포함하지 않습니다. 직무별 v2 색인은 실험 단계이며 실서비스 색인을 교체하지 않습니다.
