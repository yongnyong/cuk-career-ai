# 완료 계획 실행 기록 — 2026-11-30

프로젝트 전체 완료 보고가 아니다. P0 및 P1의 주요 오류 수정과 P5 일부를 구현했다.

## 보존

- 브랜치/작업 폴더 유지. 커밋·푸시·배포 없음.
- SQLite backup API로 api/.local-backups/20261130-202518에 career.db, startup.db, dev.db, qwen-vectors.db 보존. 백업 DB는 Git ignore 대상.
- 기존 production 검색 섹션이나 임베딩 포맷 전환 없음. 벤치마크는 임시 SQLite 검색 인덱스를 사용.

## 변경과 재현

opportunity_search.evidence는 별도 keyword-only 경로 대신 실제 search의 동일 query/kind 결과 근거를 재조회한다. 클라이언트 posting ID는 필터이며 인용문을 받지 않는다. 현재 상위500 범위 밖은 보수적으로 근거 부족 처리한다.

opportunity_rag는 모델 미응답/빈 선택/잘못된 ID에 기본 문단을 채우지 않는다. 공고 소유 ID 및 현재 section ID 검증 유지. 응답은 supported/insufficient/stale, reason, indexVersion을 제공한다. 모델 판정 자체의 의미 정확도까지 증명하는 것은 아니다. 검색 요청에 focus가 사용된 경우 동일 focus 계약, 검색 당시 snapshot 참조, 문장 span/offset 계약은 아직 미완료다.

UI는 근거 부족/버전 변경을 명시하고 240자를 넘는 원문은 펼쳐보기로 표시한다. 짧은 인용 span 추출은 아직 적용하지 않았다. 변경 이력 UI 유지.

실제 휴스틸 공개 공고를 tests/fixtures/husteel_explanation.json에 고정했다. 무관 목표/빈 모델 선택/가짜 ID의 실패 테스트3개를 먼저 확인했고 수정 후 통과했다.

### 입출력

- 입력: 휴스틸 hist-eb2afac63447ad1feabb, 목표 `심리검사 내담자 상담`, 모델 없음.
  출력: status=insufficient, related=[], checks=[]. 종전에는 설비/생산/영업 문단을 반환했다.
- 입력: SQL 원문 공고, 모델이 빈 items 반환.
  출력: status=insufficient, related=[]. 근거 선택 거부를 존중한다.
- 입력: `SQL`, 모델이 서버 제공 source ID 선택.
  출력: status=supported, 원문 `LLM 답변을 비교하고 품질 기준에 따라 평가합니다. SQL 활용 우대.`를 그대로 반환. SQLD 필수로 변환하지 않는다.
- 입력: 생성 도중 공고 version 변경.
  출력: status=stale, related=[], reason=posting_changed.

위 모델 응답은 테스트 대역이다. Gemini 실응답 품질 검증으로 해석하지 않는다.

## 원본 조사 — P2 미완료

실제 수집 파일 ../../data/jobkorea/posts.json에서 job_id50370159 확인. detail_text3199자, requirement_blocks 존재, HTML/표 구조 필드는 없다. importer는 requirement_blocks를 이어 붙인다. 이미 평문화된 수집 스냅샷만으로 rowspan/colspan을 복원하거나 특정 직무 조건을 확정하면 안 된다. 아직 수집기 단계의 정확한 손실 위치까지 확인하지 않았다.

다음 작업은 해당 수집기와 원본 저장 유무를 추가 추적하고, 필요하면 사이트 접근 규칙을 확인한 뒤 단일 원본을 확보하는 것이다. role_scope unknown 처리 및 별도 v2 index는 아직 구현하지 않았다. P3 전면 색인 전환은 수행하지 않는다.

## 준비 시간 — P5 일부

FastAPI lifespan에서 실제 assistant_service.data.search의 Qwen 모델/벡터를 준비한다. 실패하면 해당 프로세스에서 embeddings를 해제하고 keyword fallback으로 전환한다. 재시도는 재시작 시 수행한다. /ready는 starting/ready/degraded 상태를 제공한다. 준비 중에는 lifespan 완료 전이므로 사용자 요청을 받지 않는다.

실측 명령: api에서 `.venv/Scripts/python.exe -m app.career.benchmark_search --output retrieval-completion-benchmark.json`.

- 격리 검색 함수 기준, employment 공고만 사용. HTTP/로그인/동시접속 측정 아님.
- 준비17.441초, 준비 후30회: p50 0.482초, p95 0.617초.
- 앞25회는 고유 query, 뒤5회는 기본 query. 온전히 동일 문장 반복 캐시만 측정한 것은 아님.
- 상세 samples와 실제 추천 인용은 api/retrieval-completion-benchmark.json.
- HTTP30회, 동시2/4, RSS, 모델 누락/벡터 손상 검증은 남아 있다. 실행 중인 기존 서버는 재시작하지 않았다.

## 검증

- 관련 회귀 테스트38개 범위 중 최종 전체 API suite에 포함.
- 전체 API:206 passed,37 warnings,5.79초. Pydantic 기존 alias 경고 포함.
- Windows sandbox socketpair 초기화에서 TestClient가 정지하여 faulthandler로 위치를 확인하고 승인된 sandbox 밖 실행으로 검증.
- 프런트 TypeScript noEmit 통과.
- 브라우저 실제 가입 흐름 및 production build는 아직 미검증.

## 잔여 단계

- P0: 백업/재현 완료. baseline report는 기존 보고서 보존 및 이번 기록으로 구분.
- P1: 무관 fallback 제거 완료, 상태/UI 처리 및 동일 검색 경로 연결. span·검색 snapshot 계약·의미 검증 고도화·실제 브라우저 확인 남음.
- P2/P3: 원본 구조 복원과 직무별 데이터/청킹/별도 index 미완료.
- P4: 최종 production 경로의 독립 평가 및 지원자격 개선 미완료.
- P5: warmup 구현/검색 함수 측정 완료, 실제 API/동시성 검증 남음.
- P6/P7: 기존 창업 흐름·서류 관련 회귀 테스트 통과. 새로운4개 시나리오 전체 브라우저 검증/실제 제출 양식 검증은 미완료.
- P8: 전체 API 및 타입 검사 완료, build·브라우저·배포 자원 문서 검증 남음.

다음 시작점: P1 snapshot/span 계약 보완과 P2 원본 수집 경로 추적. 기존 임베딩을 전면 재생성하지 않는다.

## 후속 실행: 검색 버전·목표 연결

- 설명 요청에 optional indexVersion/focus 추가. 웹은 추천 결과의 indexVersion과 같은 startup focus를 전송한다. 색인 버전이 다르면 모델 호출 전 stale/index_changed 반환. 생성 중 색인 변경도 재확인한다. 서버 검색을 재실행하므로 클라이언트가 보낸 공고 ID만으로 관련성을 확정하지 않는다.
- startup goal이 searchKey에 빠져 있던 문제 수정. 목표 변경 시 이전 검색 결과를 새 목표의 결과로 사용하지 않는다.
- 설명 컴포넌트의 저장 키에도 색인 버전과 focus 포함. 목표/색인 변경 후 이전 설명이 남는 문제 방지.
- 회귀 테스트: 오래된 요청에서 모델 미호출, 창업 focus의 실제 검색 전달. 전체 API208 passed/40 warnings/5.33초, 프런트 noEmit 통과.
- 호환용 indexVersion 생략은 허용한다. 기존 챗봇 내부 호출은 여전히 서버 재검색+현재 section 검증을 사용한다. 검색 실행 자체를 서버에 저장하는 snapshot token 구조는 아직 없다. 상위500 제한 및 모델 의미 판정의 한계도 유지.

### P2 손실 지점 확인

워크스페이스 루트의 jobkorea_crawl.py detail_data에서 `root.get_text("\n", strip=True)`로 전체 표를 평문화한 뒤 requirement_blocks가 heading 정규식으로 자른다. 이 단계가 행/열 관계를 저장하지 않는 원인임을 코드에서 확인했다. mixed_table 검사는 같은 행에 required/preferred 두 종류 heading이 함께 있을 때만 작동하므로 다직무 표 전체를 탐지하지 못할 수 있다. 정확한 휴스틸 원본 DOM을 확보하지 않았으므로 당시 어떤 셀이 있었는지는 확정하지 않는다.

수집기는 현재 Git repo 밖에 있다. 다음 구현은 공유 가능한 repo 내부에 표 셀/rowspan/colspan을 보존하는 추출기를 만들고, 원본 표본을 저장해 검증한 뒤 수집 경로와 연결하는 작업이다. 네트워크 수집은 수행하지 않았다. 긴 원문에서 한 줄을 잘라내는 작업은 직무/조건 관계 복원 전까지 보류하며 현재는 전체 문맥 펼쳐보기를 유지한다.

## 후속 실행: 표 구조·역할 추출 표본 구현

role_sections.py에 셀/병합 관계 보존, 보수적 역할 할당, 셀 단위 청크 preview와 CLI 구현. importer는 detail_html이 있을 때만 roleExtraction preview를 추가하며 기존 검색 sections와 격리한다. beautifulsoup4 의존성 추가 및 api 가상환경 설치 완료.

합성 HTML 실행: tables1/chunks4/reviewTables0. 실제 원본을 복원한 결과는 아니다. 전체 API216 passed/40 warnings/5.81초. 상세 명령과 한계는 ROLE_TABLE_EXTRACTION.md 참고. 실제 수집기(저장소 밖) 연결, 사이트 원본 표본 확보, 별도 v2 색인 및 서빙 전환은 남아 있다. 기존 DB/벡터 미변경.

## 후속 실행: 실제 수집 연결과 원본 확인

기존 수집기를 repo api/app/collect_jobkorea.py로 가져와 HTML/source URL/hash 보존을 연결했다. robots 정책도 패키지 안에 포함해 fail-closed 동작 유지. 워크스페이스 밖 기존 파일 미수정. 단건 capture 명령으로 robots 확인 후 휴스틸 공고의 본문/iframe source2개를 확보했다. 마감된 공고 표본이며 현재 지원 가능하다고 주장하지 않는다.

실제 표 직무7개/청크14개 확인. 혼합 헤더 '자격 및 우대사항'은 conditions로 유지. 생산관리와 설비전기의 자격 조건 격리 회귀 테스트 통과. collector→importer iframe 출처/ID 충돌 검사 및 robots 거부 테스트 추가. 전체 API220 passed/40 warnings/5.67초. 상세 내용은 ROLE_TABLE_EXTRACTION.md 후속 절 참고.

P2는 실제 원본1건까지 검증한 상태이며 다양한 형식 전체 검증 완료가 아니다. P3 serving 색인 전환/전체 재임베딩 미수행. 현재 DB/벡터/원래 수집 스냅샷 보존. 커밋·푸시·배포 없음.

## 연속 실행 최종 기록 — 2026-12-01

실제 AI 단일직무 패널과 이미지 중심 심리 공고 추가 확인. 별도 v2 색인/임베딩14개, 이어받기, 기존 DB 경로 거부, 잘못된 벡터 차원 복구와 이전 공개 문서 보존 검증. 실제 공고 내4질의 스모크 검색 확인. 최종30질의 재평가는 새 출력 디렉터리/메모리 색인에 보존했다.

실제 HTTP30회 p50 .269초/p95 .382초. TestClient 동시4 p95 1.721초로 목표 미달. 실행 스크립트에서 .env 모델 설정만 읽고 Qwen/keyword 모드를 선택하며 reload는 명시 옵션으로 변경. 키워드 모드 실행 확인 및 최신 Qwen 서버8000 재시작.

API232개·프런트95개 통과, 분리 빌드 통과. 시연 계정3개 브라우저 확인, 새 굿즈 팀의 실제 API 전체 흐름 확인. 창업3문항 TXT 다운로드와 실제 파일 내용 확인. 아이디어만으로 일부 초안 허용, 패널 key 안정화, 질문지→실제 미팅 기록의 결과물 구분/완료 보존까지 적용.

Gemini 메타데이터 접근은 정상이나 생성은 timeout 및 upstream503. 실제 개인화 모델 정상 검증의 외부 장애이며 fallback을 생성 성공으로 보고하지 않는다. v2 전체 전환/독립 정답 평가/전체 양식 서식 내보내기는 완료하지 않았다. 최종 상세는 PROJECT_COMPLETION_REPORT.md, 실행·복구는 LOCAL_SERVICE_RUNBOOK.md 참고.
