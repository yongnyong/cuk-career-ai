# 직무 표 추출 — P2/P3 표본 구현

현재 상태: 오프라인 추출기와 importer preview 연결 완료. 기존 serving 색인, DB, 벡터는 전환하지 않았다. 실제 사이트 원본 검증 및 수집기 연결은 남아 있다.

## 입력과 출력

`api/app/career/role_sections.py`는 HTML table을 받아 원래 셀 좌표, rowspan/colspan, 정규화된 셀 텍스트를 보존한다. 직무/필수/우대/업무 헤더가 명확한 단일 헤더 표만 역할에 연결한다. 중첩 표, 불명확한 병합 헤더, 잘못된 span, 헤더만 있는 표는 review로 분류하고 청크를 생성하지 않는다. 다중 헤더, 이미지 표/OCR 및 모든 사이트 레이아웃 지원을 주장하지 않는다.

각 청크는 한 직무의 한 조건 셀이다. AND/OR·예외와 같은 셀 문맥을 자르지 않는다. 긴 셀도 일단 전체를 보존하므로 길이 제한을 충족하는 최종 임베딩 청커는 아니다. roleId, roleTitle, conditionType, cellId, shared, sourceHash, parserVersion, indexNamespace를 제공한다. spanStart/end는 normalized_cell 텍스트 기준이며 원본 HTML 문자 좌표가 아니다.

rowspan으로 명시된 조건은 해당 행 범위에서만 공유한다. 같은 직무/조건 셀 중복은 제거한다. 머리글의 우대사항 셀 안에 '필수'라는 표현이 있어도 원문을 바꾸지 않으며, 현재 조건 의미의 모순까지 자동 해소하지 않는다.

## 실행

api 폴더에서:

```powershell
.venv/Scripts/python.exe -m app.career.role_sections --input tests/fixtures/role_table_synthetic.html --output role-table-preview.json
```

실측: tables1/chunks4/reviewTables0. 합성 표본이며 실제 채용공고가 아니다.

- 생산관리 required: `신입 또는 경력\n단, 근무지 확인 필요`
- 생산관리 preferred: `보세사 자격 우대`
- 설비전기 required: `전기설비 경력 3년 이상`
- 설비전기 preferred: `전기기사 우대`

`import_jobkorea.build_posting`에 `detail_html`이 있으면 roleExtraction.status=preview로 표/청크를 저장한다. 검증 전 결과를 기존 sections나 지원자격에 자동 적용하지 않는다. HTML이 없으면 이 필드를 만들지 않는다. 기존 sync는 실행하지 않았다.

## 실제 수집 연결의 남은 작업

워크스페이스 루트 jobkorea_crawl.py는 repo 밖에 있다. 해당 파일은 이번에 수정하지 않았다. 실제 수집 경로에서 평문화하기 전 detail root의 HTML과 source URL/hash를 저장하고, iframe별 원본 출처도 유지해야 한다. 이후 importer가 detail_html을 소비할 수 있다. 현재 posts.json의 detail_text만으로 표 관계를 역추론하지 않는다.

단일 실제 원본 표본 확보 시 사이트별 robots/접근 규칙부터 확인한다. 검증할 표본은 단일직무, 다직무, 행/열 병합, 공통조건, 이미지 표를 포함해야 한다. review 비율을 공개하고 지원하지 않는 표를 임의로 성공 처리하지 않는다.

P3 전체 적용 전 별도 v2 저장소와 rollback, 임베딩 포맷/namespace, 변경 문서별 재생성 및 실제 추천 평가가 필요하다. 현재 namespace는 preview 식별자이며 serving 저장소가 생성된 것은 아니다.

검증: 전체 API216 passed/40 warnings/5.81초. 신규 테스트는 합성 표 구조와 importer 격리를 검증한다. 실제 휴스틸 원본 표 추출 성공을 증명하지 않는다.

## 후속: 실제 수집기 연결 및 휴스틸 원본 검증

위 상태 이후 api/app/collect_jobkorea.py로 기존 수집기 로직을 저장소에 복사하고 패키지 실행 경로를 정리했다. 기존 워크스페이스 루트 수집기는 수정하지 않았다. 이제 공유/실행할 기본 진입점은 api 폴더에서 `python -m app.collect_jobkorea`다. 기본 저장 위치는 ignored .collection/jobkorea이며 --sync-app을 지정하지 않으면 serving DB에 반영하지 않는다. 실제 대규모 수집은 이번에 실행하지 않았다.

본문과 iframe마다 detail_sources에 URL/정리된 HTML/SHA256을 저장한다. 스크립트 등은 기존 detail_data에서 제거하므로 원본 HTTP 바이트의 보존본이라고 부르지 않는다. importer는 fragment마다 독립적으로 표를 분석하며 ID에 f0:/f1:를 붙여 충돌을 방지한다. 출처는 청크까지 전달한다. 마감/미인식 응답은 이전 HTML이 남지 않도록 빈 source를 반환한다.

단건 검증 명령:

```powershell
.venv/Scripts/python.exe -m app.career.capture_jobkorea --url https://www.jobkorea.co.kr/Recruit/GI_Read/50370159 --output .collection/probes/husteel-source-20261130.json
```

robots 확인을 통과해 본문/iframe 2개 source를 확보했다. 기존 robots fail-closed, redirect/403/429 중단 동작을 유지한다. 단건 capture는 기존 파일을 덮어쓰지 않으며 DB sync가 없다. 해당 공고는 지원 마감일이 지난 검증 표본이다. requirements_found는 상세 텍스트 확보 상태이지 현재 지원 가능 상태가 아니다.

실제 모집표만 tests/fixtures/husteel_role_table.html과 출처 sidecar에 고정했다. 실제 표에는 직무7개, 각 duties/conditions 청크 총14개. 헤더가 '자격 및 우대사항'이므로 conditions로 보존하며 required/preferred로 강제 분리하지 않는다. 생산관리 보세사 조건과 설비전기의 실무 경력3년 조건을 서로 전파하지 않는 회귀 테스트를 추가했다.

저장 HTML → collector detail_sources → importer roleExtraction preview까지 통합 테스트 통과. robots 거부 시 본문을 요청하지 않는 테스트 포함. 전체 API220 passed/40 warnings/5.67초.

남은 일: 현재 serving 검색은 계속 기존 색인을 사용한다. v2 role 색인 저장/임베딩/롤백, 복합 헤더·이미지·혼합 조건의 의미 검증, 추가 실제 표본 평가는 아직 미완료다. 이 표본 한 건으로 전체 공고 정확도를 주장하지 않는다.
