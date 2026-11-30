# Sol 인계: main 담당자가 충돌 해결 없이 검토·병합할 수 있는 PR 준비

## 목표와 현재 상태

2026-12-01 확인: 현재 브랜치 `jh_261128_model`, 사용자 커밋 `7926e61`, 작업 트리 clean. 마지막 fetch의 main은 `8c23fb4`. 실행 시 반드시 다시 확인한다. main은 상담·개인화 노드·로딩/진화 처리 등을 크게 변경했다.

최신 main을 현재 작업 브랜치에 통합하고, 양쪽 기능을 보존하며 전체 검증을 완료한다. 단순 충돌 마커 제거가 완료 조건이 아니다. main 담당자가 코드를 다시 합치거나 환경 문제를 추측하지 않아도 되도록 PR 설명과 운영 조건을 남긴다.

이번 인계는 실행 계획이다. 커밋·푸시·PR 생성·main 직접 수정·배포는 기존 금지 조건을 유지한다. 로컬 통합과 검증을 끝내고 사용자에게 커밋·푸시할 상태를 전달한다. 사용자가 나중에 명시적으로 승인하면 해당 단계만 진행한다. 새 작업 폴더/작업 브랜치를 불필요하게 만들지 않는다.

## 1. 보존과 기준 고정

1. `docs/PR_READINESS_REVIEW.md`, `docs/PROJECT_COMPLETION_REPORT.md`, 해당 영역 AGENTS.md를 읽는다.
2. 현재 브랜치/HEAD/status와 remote를 확인하고 `git fetch origin`을 실행한다. 원격 브랜치에 다른 사람의 새 변경이 있는지도 확인한다.
3. tracked/untracked 수정이 생겼다면 먼저 패치와 파일을 ignored 백업 폴더에 보존한다. 임의 stash/drop/reset/clean 금지.
4. api/career.db, startup.db, dev.db, qwen-vectors.db는 SQLite backup으로 별도 ignored 위치에 보존한다. 원본 DB·벡터를 마이그레이션/재생성하지 않는다.
5. 통합 전 HEAD와 origin/main SHA를 기록한다. 현재 브랜치에서 `git merge --no-commit --no-ff origin/main`으로 통합한다. 충돌 종료 코드 1은 예상 결과이며 파일별로 해결한다. main으로 checkout하거나 main에 직접 커밋하지 않는다.

## 2. 통합 원칙

main을 제품 구조의 기준으로 삼고 우리 변경을 최소 단위로 반영한다. 파일 전체 ours/theirs 선택으로 끝내지 않는다. 의미적으로 양립 불가능한 기존 제품 동작은 main을 우선하고, 빠지는 우리 기능과 이유를 기록한다. 테스트를 통과시키려고 안전성 검증이나 main 신규 테스트를 삭제하지 않는다.

### A. 공고 검색과 근거 설명 — 최우선

- `opportunity_search.py`: main의 `posting_ids`, `allow_embeddings` 인자를 보존하고 Qwen scores, 캐시, retrieval 선택, 자격증 정확 일치 및 실제 검색 근거 재검증을 결합한다. `allow_embeddings=False`는 모든 Qwen/Gemini 분기에서 모델을 호출하지 않아야 한다. posting_ids 제한은 lexical/semantic/자격증 재정렬 모두에 적용한다.
- `opportunity_rag.py`: main의 `include_evidence_ids`, `analyze`, `format_explanation(omit_urls=...)` 인터페이스와 우리 `index_version`, `focus`를 함께 지원한다. 호출부 전체를 rg로 확인한다.
- 모델 실패/빈 선택/가짜 ID 때 첫 문단을 자동 근거로 채우는 main의 이전 fallback은 복구하지 않는다. 검증된 같은 공고의 최신 source ID만 전달한다. analyze는 근거 없음/stale/insufficient에 안전하게 빈 결과를 반환해야 한다.
- indexVersion 전후 변경, 다른 공고 ID 혼입, 제목을 필수요건으로 해석, 무관한 후스틸 문단 재노출을 방지한다.
- `router.py`는 main의 최신 인증/상태 revision 흐름에 indexVersion/focus를 추가한다. 별도 챗봇 엔드포인트를 우회해 만들지 않는다.

필수 추가 통합 테스트: main 신규 인자와 우리 검색을 함께 사용; allow_embeddings=False에서 encoder 호출 0회; posting_ids 밖 결과 0개; include_evidence_ids를 받은 analyze 정상 연결; 모델 실패/공고 변경 시 근거 및 분석 생성 차단. 기존 양쪽 회귀 테스트도 유지한다.

### B. 창업 계획·초안

- main의 대화 저장/개인화 노드 생성과 신규 startup_plan 구조를 유지한다. 텍스트 자동 병합 성공도 의미적 검토 대상이다.
- 결과물 종류(output)가 다른 노드를 이전 완료 노드로 잘못 재사용하지 않도록 우리 수정 적용. 과거 interview_guide 완료는 실제 customer_findings 완료로 승격하지 않는다. 기존 완료 이력은 남긴다.
- 아이디어만 있어도 초안 생성 가능. 고객/매출/검증 결과가 없으면 미입력으로 표시. 기존 revision 충돌 처리 유지.
- 저장된 초안 TXT 내보내기와 안정적인 project_id 패널 키 유지. main에서 같은 목적의 기능이 생겼다면 중복 구현 대신 하나로 통합한다.

### C. 웹 상태·시연 계정·상세 화면

- main의 `store.tsx`, `types.ts`, tree 구조를 기준으로 searchFocus/indexVersion과 근거 캐시 키를 반영한다.
- main의 공고·근거 로딩 이후 진화 판정, 최신 호용 시연 계정, 넓은 홈의 AI 비서 배치를 보존한다.
- main의 최신 Detail.tsx에서 변경 이력 카드만 제거한다. main이 추가한 다른 상세 기능을 지우지 않는다. 원문 버전 검증 데이터는 유지한다.
- 취업/창업 공통·맞춤 영역, 포트폴리오 완료 프로젝트 선택, 계정 간 상태 분리를 확인한다.

### D. Qwen 및 운영 호환

- Qwen은 선택 기능. 모델/캐시가 없는 환경에서 import 실패나 서버 기동 실패를 만들지 않는다. main의 Gemini 기본 운영 경로를 유지한다.
- `requirements-embeddings-local.txt`와 모델 가중치는 별도 설치. 일반 운영 설치에 대형 torch 모델을 강제하지 않는다.
- Qwen 활성화/정상 준비일 때만 semantic 동작을 보고하고, 누락 시 degraded/keyword 상태를 명확히 기록한다.
- 운영 AWS DB를 로컬 DB로 바꾸지 않는다. dev-api.ps1의 로컬 고정은 로컬 개발 실행에만 적용한다.
- v2 role index는 실험 상태로 유지한다. 전달 ZIP을 저장소에 추가하지 않는다.

## 3. 검증 순서와 완료 조건

1. 충돌 해결 뒤 `git ls-files -u`가 비어 있고 충돌 마커가 없는지 확인. Python import 및 TS 타입 검사부터 실행한다.
2. API 루트 `.venv/Scripts/python.exe -m pytest -q`: tests/만이 아니라 app/assistant 테스트 포함. 이전 499개와 main 신규 테스트가 모두 보존됐는지 확인. 단순 개수만 합산하지 말 것.
3. web에서 `node --test tests/*.test.mjs`, `node node_modules/typescript/bin/tsc --noEmit`.
4. `CAREER_WEB_DIST_DIR=.next-verify`로 production build. 현재 개발 서버의 .next를 덮어쓰지 않는다.
5. 별도 임시 계정/임시 테스트 DB를 사용해 로그인 → 대화 저장 → 개인 노드 생성 → 트리 완료 → 목표 변경 → 완료 이력 유지 → 공고 근거 → 초안 저장/다운로드 확인. 민지/지우/서준/호용의 표시와 로딩 중 잘못된 진화 방지 확인. 실제 사용자 상태를 바꾸지 않는다.
6. Qwen 없는 모드와 Qwen 있는 모드 각각 기동·검색 확인. 기존 Qwen 벡터를 read/reuse하고 실제 응답 mode/ready를 기록한다. 최초 준비시간과 준비 후 검색 지연을 분리한다. 기존 p95 수치를 새 통합 코드의 측정치처럼 복사하지 않는다.
7. Gemini 실호출은 소수의 smoke만. 외부 503이면 명시하고 반복 호출/자동 유료 모델 변경 금지. 외부 장애는 통합 테스트 성공과 분리 보고한다.
8. git diff --check, 비밀/대용량 파일/DB 추적 여부 검사. 변경 내용을 최신 main 기준으로 리뷰해 팀원 기능이 빠지지 않았는지 확인한다.
9. 최종 fetch 후 origin/main이 움직였는지 확인. 진행 중 merge 상태에서는 다시 merge하지 않는다. 바뀌었다면 검증 기준 SHA와 차이를 보고하고, 사용자 커밋 후 추가 통합 필요성을 명시한다.

## 4. 사용자에게 남길 결과

- `docs/MAIN_INTEGRATION_RESULT.md`: 통합 기준 SHA, 파일별 충돌 해결 결정, 보존/제외 기능, 실제 입력·출력, 테스트 및 성능 결과, 외부 미검증 사항.
- PR 제목/본문: 문제와 변경 동작, 검증 결과, Qwen 별도 설치 조건, 실험 v2 미활성 명시. 과거 대화나 구현되지 않은 기능을 완료처럼 쓰지 않는다.
- 사용자에게 현재 merge 상태와 커밋할 파일 범위를 정확히 알린다. 로컬 merge는 충돌 해결 후에도 커밋 전까지 진행 중일 수 있다.
- 커밋·푸시 후 GitHub에서 대상 main/소스 브랜치와 충돌 없음, 필수 CI/리뷰 충족 여부를 확인해야 최종적으로 '병합 버튼만 누르면 됨'이라고 말할 수 있다. 로컬 테스트만으로 GitHub 상태를 보증하지 않는다.

## 실행 요청문

`docs/SOL_MAIN_INTEGRATION_HANDOFF.md`를 읽고 순서대로 진행해. 최신 main을 현재 브랜치에 --no-commit으로 통합하고, main의 신규 상담·트리 기능과 우리 Qwen·추천 근거 검증을 모두 보존해. 충돌 해결과 통합 테스트·빌드·실제 흐름 검증까지 끝내고 PR 설명을 작성해. 기존 DB·벡터·사용자 상태는 보존하고 커밋·푸시·배포는 하지 마. 결과와 남은 외부 조건을 정확히 보고해.
