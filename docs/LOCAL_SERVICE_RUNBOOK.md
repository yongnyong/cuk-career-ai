# 로컬 실행·검증·복구

현재 branch/folder를 유지한다. 실제 운영 배포는 수행하지 않았다.

## 실행

저장소 루트의 PowerShell:

```powershell
.\scripts\dev-api.ps1 -EmbeddingProvider qwen
```

다른 터미널:

```powershell
.\scripts\dev-web.ps1
```

웹 http://127.0.0.1:3000/tree, API 준비 상태 http://127.0.0.1:8000/ready.
이미 같은 포트로 실행 중이면 중복 실행하지 않는다.

dev-api는 api/dev.db와 api/career.db를 명시해 부모 셸의 원격 DATABASE_URL을 사용하지 않는다. api/.env에서는 GEMINI_API_KEY/GEMINI_MODEL만 읽으며 기존 프로세스 환경이 우선이다. 키를 출력하지 않는다. .env/DB/모델 캐시를 Git에 추가하지 않는다.

- 검색 임베딩: Qwen. api/requirements-embeddings-local.txt 및 api/.model-cache, api/qwen-vectors.db 필요.
- 대화/모델 기반 노드 생성: 기존 Gemini 어댑터. api/.env의 GEMINI_API_KEY 사용. 키가 없으면 해당 기능은 모델 불가 경로를 사용하며 검색 키워드/Qwen 및 규칙 기반 초안과 구분한다.
- `-EmbeddingProvider keyword`: 원격 임베딩을 사용하지 않는 대체 검색. 키워드 모드 별도 포트 시작 및 /ready 검증 완료.
- `-EmbeddingProvider gemini`: 명시적으로 Gemini 임베딩 선택. 요청 한도/기존 벡터 모델 일치 검증 필요.
- 기본 auto는 기존 CAREER_EMBEDDING_PROVIDER 환경을 유지하며 없으면 로컬 Qwen DB 존재 여부로 qwen/keyword를 고른다.
- 자동 재로딩은 기본 끔. 코드 자동 반영이 필요할 때만 `-Reload`. Qwen 모드는 재시작 때마다 모델 준비 비용이 생긴다.

## 준비와 자원

lifespan은 실제 serving search의 색인/벡터/모델을 준비한 뒤 요청을 받는다. 누락 벡터·모델 실패 시 해당 프로세스는 keyword로 전환한다. /ready의 degraded를 운영 성공으로 숨기지 않는다. 준비 중에는 연결이 아직 열리지 않을 수 있다.

현재 단일 API 프로세스 실측: 준비19.77초, WorkingSet 약3.02GB, PrivateMemory 약4.30GB. 이는 한 시점 측정이며 최대값이나 AWS 필요 용량 확정치가 아니다. worker를 늘리면 모델 메모리도 복제된다. 실제 AWS 인스턴스 접근/자원 검증은 수행하지 않았다.

## 검증 명령

api 폴더:

```powershell
.venv/Scripts/python.exe -m pytest tests -q --disable-warnings
.venv/Scripts/python.exe -m app.career.evaluate_role_index
.venv/Scripts/python.exe -m app.career.benchmark_api
```

benchmark_api는 임시 DB/고정 계정으로 실제 FastAPI route를 측정하며 TCP/실제 인증은 제외한다. TestClient가 Windows socketpair 초기화에서 멈추면 실행 환경의 소켓 제한을 확인한다. 일반 애플리케이션 로직 실패로 단정하지 않는다.

web 폴더:

```powershell
node --test --test-reporter=dot tests/*.test.mjs
$env:CAREER_WEB_DIST_DIR='.next-verify'
node node_modules/next/dist/bin/next build
```

기존 .next 산출물로 CSS worker가 종료되던 환경에서 새 .next-verify 빌드는 통과했다. 근본 원인을 특정한 것은 아니다. 기본 개발 경로는 .next를 유지한다. Next가 관리하는 경로에는 DB/사용자 파일을 두지 않는다. 설정은 .next 또는 .next-verify 두 경로만 허용한다.

## v2 실험 색인·복구

api/.collection/role-v2.db는 별도 namespace/meta를 가진 실험 DB다. 기존 career.db/qwen-vectors.db를 잘못 지정하면 거부한다. 새 벡터 생성이 끝난 뒤 문서를 트랜잭션으로 공개하며 실패하면 이전 공개 문서를 유지한다. 누적 미사용 벡터의 정리 정책은 아직 구현하지 않았다.

현재 serving 검색은 v2를 사용하지 않는다. v2 실험을 중단해도 기본 검색에 전환 작업이 필요 없다. 실제 전환은 추가 형식 표본/독립 평가/지원조건 확인 후 별도 구현해야 한다. 현재 v2 환경 변수 스위치가 있다고 가정하지 않는다.

기존 DB4개는 api/.local-backups/20261130-202518에 SQLite backup API로 보존했다. 복원이 필요하면 서버를 먼저 종료하고 현재 DB도 별도로 보존한 뒤 백업으로 교체한다. 실행 중인 SQLite를 파일 단순 복사로 덮어쓰지 않는다.

공개 공고 Git 배포는 기존 data/public 스냅샷 경로를 사용한다. 학생 DB/대화/키/임베딩 캐시를 공개 스냅샷으로 취급하지 않는다.
