# main 통합 결과 — 2026-12-01

현재 브랜치 `jh_261128_model`. 통합 전 HEAD `7926e61`, 통합 대상 `8c23fb420f4983b0702b8dff7030d3e9d5d0ed19`. 시작 및 최종 fetch에서 동일 main 확인. `git merge --no-commit --no-ff origin/main`을 실행했고 커밋·푸시·배포하지 않았다. 충돌은 해결됐지만 **merge commit을 기다리는 상태**다.

## 보존

SQLite backup: `api/.collection/integration-backup/20261201-003552/`의 career.db/startup.db/dev.db/qwen-vectors.db. 미추적 인계서도 백업했다. 원본 공고/계정 DB를 통합 테스트 서버에 연결하지 않았다. Qwen 벡터는 기존 파일을 검색에 재사용했으며 재생성하지 않았다. 별도 HTTP 서버8012는 검증 뒤 종료했고 기존 서버는 그대로 두었다.

## 충돌 및 의미적 해결

실제 충돌은 startup_tasks.py, opportunity_search.py, opportunity_rag.py의 3개. 나머지는 자동 병합됐고 검증했다.

- search: main의 posting_ids/allow_embeddings와 로컬 retrieval/fusion/Qwen를 함께 지원. allow_embeddings=False면 keyword로 강제해 기본 semantic 설정 때문에 검색이 비는 문제도 방지. scope 밖 공고는 자격증 재정렬에도 들어오지 않는다.
- RAG: include_evidence_ids/analyze/omit_urls와 index_version/focus를 함께 유지. 추천 설명의 모델 실패 시 임의 기본 문단을 인용하는 fallback은 제거 상태 유지.
- main 상담은 추가 검색 없이 선택 공고를 읽어야 하므로 내부 source_only 경로를 추가했다. 최신 같은 공고의 본문을 checks(확인할 원문)로 전달하며 related(목표와 연결되는 근거)로 주장하지 않는다. 공고 비교 analyze는 해당 evidenceId를 사용한다. 모집 일정이 미확인인 공고의 기존 보수적 설명 경로는 유지한다. source_only는 공개 요청 필드가 아니다.
- 창업 tasks: main의 아이템/보유결과물 파싱과 문장 개선을 유지하고, 고객 질문지 대신 실제 고객 발견 기록 및 출시 안내자료를 유지. main startup_plan과 기존 output별 완료 재사용 방지도 함께 유지.
- 웹: main의 상담·노드 연결, 로딩 완료 후 진화 판정, 호용 계정, 홈 비서를 유지. 검색 focus/indexVersion, 초안 다운로드/project_id 키, 변경 이력 패널 제거도 유지.

통합 과정에서 실패했던 main의 비교/후속 질문 테스트는 삭제하지 않고 위 상담 문맥 경로로 해결했다. 기존 추천 근거 검증 테스트도 유지했다. scope/encoder 미호출과 source-only 구분 테스트 2개 추가.

## 검증

- API 루트 전체 pytest: **637 passed**, 73 warnings, 21.62초. 기존 Pydantic Field alias 및 의존성 경고가 남아 있다.
- 프론트 Node 테스트 **98개 통과**, TypeScript 통과.
- 별도 `.next-verify` 프로덕션 빌드 통과, 16페이지 생성.
- 충돌 인덱스 항목 없음, 코드 충돌 마커 없음. 작업 트리 diff 검사는 통과. 전체 staged diff 검사는 main에서 가져온 기존 평가 보관 파일(project_choice_v1.py의 EOF 공백, r2.patch/r3.patch의 공백 행)에서 whitespace 경고가 남는다. 기록된 patch의 내용을 바꾸지 않기 위해 해당 main 보관 파일은 그대로 보존했다.
- DB/ZIP/.env/개인키 추적 파일 없음. 전체 main 변경에는 다수의 기존 평가 보고서가 포함돼 있으므로 main 자체의 변경량과 이번 기능 diff를 구분해 검토해야 한다.

## 실제 HTTP 입력/출력

별도8012 서버, 임시 계정DB와 백업본 복사 공고DB, keyword 모드, 외부 생성 키 없이 실행.

- 가입 → 로그아웃 → 재로그인 모두200. ready/0.0초(keyword 준비).
- 입력: `동아리 학생들을 위한 동아리 굿즈를 만들고 있어. 시제품이 있고 동아리 학생에게 보여주며 반응을 확인할 거야.`
- 출력 첫 퀘스트: `동아리 학생 미팅용 동아리 굿즈 시연본`. 시연 사진·영상 및 고객 의견 기록 요구.
- 해당 노드 완료 후 `이제 교내 창업경진대회에 낼래` 입력 → `우리 팀이 지원할 창업 공고 선택`. 이전 완료 이력 유지 확인.
- 신청서 생성200, 고객 피드백 없는 problem은 missing. 다른 계정 계획은 없음.
- HTTP 원자료: ignored `.collection/live-startup-smoke.json`. 생성 상태는 fallback이며 모델 생성 성공을 의미하지 않는다.
- 실제 가입부터 완료 이력·변경 충돌·계정 격리까지의 별도 API 통합 테스트도 통과. 웹 다운로드/포트폴리오/진화 동작은 프론트 테스트 및 빌드 검증이며, 이번 통합 후 네 시연계정의 브라우저 클릭 전체를 새로 수행한 것은 아니다.

## 통합 코드 성능

FastAPI TestClient, 고정 테스트 인증, 임시 색인 DB, 기존 Qwen 벡터, 동시수별 고유 질의30회. TCP/실인증/브라우저/AWS는 제외.

Qwen 준비14.915초, status=ready. 90요청 모두 semantic, 오류0.

| 동시 요청 | p50 | p95 |
|---|---:|---:|
|1|0.216초|0.259초|
|2|0.433초|0.490초|
|4|0.833초|1.300초|

원자료 `.collection/api-search-benchmark.json`. 단일 로컬 실행 결과이며 운영 SLO 보장은 아니다.

## 남은 외부 조건

Gemini 실제 생성은 이번 통합에서 호출하지 않았다. 이전503/timeout 문제가 해결됐다고 주장하지 않는다. Qwen은 선택 기능이고 운영에는 별도 모델/임베딩 설치가 필요하다. role v2는 실험 상태. 원래 HWP 서식 전체 완성 기능이 아닌 일부 초안/TXT 내보내기다.

로컬 merge를 사용자 커밋·푸시한 뒤 GitHub의 충돌/필수 CI/리뷰를 확인해야 최종 병합 가능 상태를 확정할 수 있다. 다른 사람이 main을 다시 변경하면 추가 통합이 필요할 수 있다.
