# 상담 자율 개선과 재현

Round 10의 연속 503 및 기존 평가 이력을 보존했다. [Round 8~10 평가](ASSISTANT_QUALITY_HISTORY.md)

Round 11~15에서 반영한 코드와 프롬프트, 오프라인 검증 및 재개 명령을 정리했다. [야간 상담 품질 개선 기록](ASSISTANT_OVERNIGHT_OPTIMIZATION.md)

## Gemini 503 복구

기존 원장의 두 연속 503은 Open 상태로 읽는다. 최초 60초 대기 후 개발 예산이 남아 있으면 계정·상담 데이터 없는 구조화 생성 한 건으로 복구를 확인할 수 있다. 원장 파일 잠금으로 해당 시도 하나만 Half-open으로 예약한다. 유효한 HTTP 200과 정확한 확인 응답이 모두 들어오면 Closed로 돌아간다. 실패 시 다시 Open으로 전환하고 120초부터 최대 15분까지 대기 시간을 늘린다. 중단된 복구 요청도 예산에 포함하며 120초가 지나면 확인 권한이 만료된다. 늦게 도착한 성공은 차단을 해제할 수 없다. 401·403·429와 원인이 확인되지 않은 차단에는 자동 복구를 허용하지 않는다.

api 디렉터리에서 기존 원장의 상태를 확인한다. recovery_available이 true일 때만 아래 복구 명령을 실행한다. 원장에 남은 30회의 최종 확보분은 복구에 쓰지 않는다.

~~~powershell
$runRoot = 'C:/Users/soomin/AppData/Local/Temp/cuk-assistant-approved'
$ledger = Join-Path $runRoot 'budget.json'
.\.venv\Scripts\python.exe -B -m eval.assistant_budget $ledger
$stamp = [guid]::NewGuid().ToString('N')
.\.venv\Scripts\python.exe -B -m eval.assistant_evaluator recover --ledger $ledger --max-requests 1 --output (Join-Path $runRoot "recovery-$stamp.json")
~~~

## 재개 지점

| 라운드 | 진행 상태 | 관찰 및 변경 |
|---|---|---|
| 1. 기준 확인 | v3.1 실모델 평가 재개 | 현재 Windows 샌드박스에서 TCP 443을 확인했다. 기준 CLI에서 5개 사례와 6턴을 완주했다. 이전에 연결이 막혔던 격리 FastAPI 경로에서 HTTP 200과 재로그인 후 이름 확인을 검증했다. |
| 2. 정확성과 안정성 | 코드와 회귀 검증 | 명시적 지원 요청이 있어야 필요한 지원으로 저장. 호출 원장을 CLI와 격리 웹 서버가 공유 |
| 3. 어투와 반복 | 코드와 회귀 검증 | 목표 또는 문제를 새로 받으면 대응하는 행동을 제시. 동일 답변 반복을 평가 결과에 기록 |
| 4. 상담 판단 | 후보 구현 | 온보딩의 조언형 질문을 상담 경로로 연결. 명시적 정보 제공·정정은 검증·저장 경로를 유지 |
| 5. 개인화 | 일반 상담 평가 완료 | 고정 상담 사례에서 개인화는 10.2/15에서 13.4/15로 개선됐다. 공고와 스킬트리의 실모델 검증은 대기 중이다. |
| 최종 | 별도 검증 대기 | 평균 89.8/100으로 개발 평가 목표 90점에 미달했다. 미공개 사례, 브라우저 UI, 별도 평가 및 최종 채택은 대기 중이다. |

현재 프롬프트와 워크플로 후보는 v3.1이다. v1~v3 원본은 스냅샷으로 보관한다. CLI에서 v3와 v3.1을 비교할 때 공통 서버 로직은 v3.1이다. 백엔드 동작 전후 비교에는 기존 v3 보고서를 참고하고 장애와 초기 상태 차이를 기록한다. 가장 높은 실제 점수를 받은 버전은 아직 선정하지 않았다.

사용자가 총 200회와 최대 10개 라운드를 승인했다. 기존 원장 `%TEMP%\cuk-assistant-approved\budget.json`의 잔여 199회에서 재개했다. 라운드 1~7, 격리 FastAPI 확인과 단일 사례 복구에 41회를 기록했다. 누적 42회, 잔여 158회이며 최종 검증용 30회를 확보했다. 제공자 503 두 건 연속, 제공자 401·403·429 또는 상한 도달 시 원장이 새 요청을 차단한다. 네트워크 권한 거부 시 현재 평가 프로세스가 추가 연결을 차단하고 원장에 오류를 남긴다. 실서비스의 30초 모델, 90초 요청, 12초 기억 한도와 제한된 재시도를 사용한다. 평가 도구의 자동 재시도는 0회다.

격리 서버는 임시 계정·취업·창업 DB를 사용한다. 공고 검증이 필요할 때 `--copy-postings`로 공유 DB 복제본을 준비할 수 있다. 활성 WAL 파일이 있는 스냅샷은 거부한다. 실제 평가에서는 환경 변수의 API 키를 우선하고 변수가 없을 때만 `api/.env`에서 키를 읽는다. 라운드를 완료하면 사례, 점수와 답변 근거, 결과 파일, 요청·토큰·오류, 수정 내용과 다음 라운드를 [품질 이력](ASSISTANT_QUALITY_HISTORY.md)에 기록한다.

이전 점검에서 격리 Next.js의 홈과 온보딩 경로는 HTTP 200이었으며, 합성 세션은 프록시로 가입·상담·저장·재로그인·복원·계정 분리를 확인했다. 공고 복제본에서도 목록 API가 HTTP 200을 반환했다. 이번에는 격리 FastAPI에서 실제 Gemini 응답을 받고 재로그인 후 대화 복원과 계정 분리를 확인했다. 브라우저 렌더링과 실모델 공고 적합성은 별도 검증 대상이다.

전체 백엔드 회귀는 530개 통과다. 이전 체크포인트의 527개에 이름 확인의 응답 길이, 대화 복원 시 생성 호출 생략, 앞선 대화가 없는 경우의 확인 질문을 검증하는 테스트 3개를 추가했다. v1·v2·v3·v3.1은 모의 평가에서 각각 21개 사례와 27턴을 통과했다. 프록시에서 적응형 모의 대화를 첫 턴에서 중단한 뒤 같은 합성 계정으로 세 번째 턴까지 이어갔다.

## 모의 상담과 격리 웹 확인

첫 번째 CMD 창에서 모의 평가와 격리 백엔드를 실행한다.

```cmd
cd /d C:\Users\soomin\PycharmProjects\cuk-career-ai\api
set "PYTHONUTF8=1"
.venv\Scripts\python.exe -B -m eval.assistant_quality --version all-with-candidate --output "%TEMP%\cuk-assistant-fixtures.json"
.venv\Scripts\python.exe -B -m eval.assistant_web serve --port 8298
```

두 번째 CMD 창에서 Next.js를 해당 백엔드에 연결한다. 같은 작업공간에서 기존 Next 개발 서버가 실행 중이면 개발 캐시의 동시 사용을 피한다.

```cmd
cd /d C:\Users\soomin\PycharmProjects\cuk-career-ai\web
set "API_URL=http://127.0.0.1:8298"
set "NEXT_TELEMETRY_DISABLED=1"
npm.cmd run dev -- --hostname 127.0.0.1 --port 3298
```

세 번째 CMD 창에서 프록시를 통해 합성 계정과 세션을 검증한다. FastAPI에 직접 연결하려면 포트를 `8298`로 바꾼다.

```cmd
cd /d C:\Users\soomin\PycharmProjects\cuk-career-ai\api
set "PYTHONUTF8=1"
.venv\Scripts\python.exe -B -m eval.assistant_web run --url http://127.0.0.1:3298 --case music-assistant --output "%TEMP%\cuk-assistant-web-music.json"
.venv\Scripts\python.exe -B -m eval.assistant_web run --url http://127.0.0.1:3298 --case certificate-preparation --output "%TEMP%\cuk-assistant-web-memory.json"
.venv\Scripts\python.exe -B -m eval.assistant_web run --url http://127.0.0.1:3298 --case history-follow-up --relogin-between-turns --output "%TEMP%\cuk-assistant-web-history.json"
```

브라우저에서 `http://127.0.0.1:3298`에 접속해 새 합성 계정으로 가입한다. 창업을 선택하고 음악 창업 5턴을 보낸 뒤 스킬트리의 개인 시제품 퀘스트를 확인한다. 새로고침과 재로그인 후 같은 대화와 계획이 표시되는지 확인한다. 별도 계정에서는 첫 계정의 계획과 기억이 보이지 않아야 한다. 모의 서버에서는 등록된 발언을 사용한다.

## 전체 백엔드 회귀 테스트

테스트 전용 CMD 창에서 임시 DB를 지정한다.

```cmd
cd /d C:\Users\soomin\PycharmProjects\cuk-career-ai\api
set "PYTHONUTF8=1"
set "CUK_TEST_TMP=%TEMP%\cuk-assistant-tests-%RANDOM%-%RANDOM%"
mkdir "%CUK_TEST_TMP%"
set "DATABASE_URL=sqlite:///%CUK_TEST_TMP:\=/%/account.db"
set "CAREER_DATABASE_URL=sqlite:///%CUK_TEST_TMP:\=/%/career.db"
set "STARTUP_DB_PATH=%CUK_TEST_TMP%\startup.db"
set "GEMINI_API_KEY="
set "KSTARTUP_API_KEY="
set "WORK24_API_KEY="
.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --disable-warnings --basetemp "%CUK_TEST_TMP%\pytest"
```

## 실행 계획과 결과 조회

```cmd
cd /d C:\Users\soomin\PycharmProjects\cuk-career-ai\api
set "PYTHONUTF8=1"
.venv\Scripts\python.exe -B -m eval.assistant_quality --live --dry-run --case music-assistant --version v3-v3.1 --max-requests 10
.venv\Scripts\python.exe -B -m eval.assistant_quality --live --dry-run --group startup --version v3.1 --max-requests 12
.venv\Scripts\python.exe -B -m eval.assistant_quality --live --dry-run --group consultation --version v3.1 --max-requests 14
.venv\Scripts\python.exe -B -m eval.assistant_quality --analyze "%TEMP%\cuk-quality-v3.json"
```

## 실제 Gemini 연결이 가능한 환경에서 라운드 1 재개

아래 명령은 이미 초기화한 승인 원장을 사용한다. 최초 연결 시도 기록이 있는 경로를 그대로 쓰고 잔여량부터 조회한다. `r01-v31-consultation.json`은 완료된 기준 결과다. 새로 평가할 때는 기존 결과를 보존하도록 새로운 출력 파일명을 지정한다. 현재 셸의 환경 변수보다 `api/.env`에 설정된 키를 사용하려면 다음처럼 환경 변수를 비운다. 명시적으로 환경 변수에서 키를 주입한 경우에는 해당 줄을 생략한다.

```cmd
cd /d C:\Users\soomin\PycharmProjects\cuk-career-ai\api
set "PYTHONUTF8=1"
set "GEMINI_API_KEY="
set "CUK_EVAL_DIR=%TEMP%\cuk-assistant-approved"
.venv\Scripts\python.exe -B -m eval.assistant_budget "%CUK_EVAL_DIR%\budget.json"
.venv\Scripts\python.exe -B -m eval.assistant_quality --live --group consultation --version v3.1 --max-requests 12 --ledger "%CUK_EVAL_DIR%\budget.json" --output "%CUK_EVAL_DIR%\r01-v31-consultation.json"
.venv\Scripts\python.exe -B -m eval.assistant_quality --live --case music-assistant --version v3.1 --max-requests 5 --ledger "%CUK_EVAL_DIR%\budget.json" --output "%CUK_EVAL_DIR%\music-v31.json"
.venv\Scripts\python.exe -B -m eval.assistant_quality --live --case music-assistant --version v3-v3.1 --max-requests 10 --ledger "%CUK_EVAL_DIR%\budget.json" --output "%CUK_EVAL_DIR%\music-compare.json"
.venv\Scripts\python.exe -B -m eval.assistant_quality --blind-from "%CUK_EVAL_DIR%\music-compare.json" --output "%CUK_EVAL_DIR%\music-review.json" --blind-key "%CUK_EVAL_DIR%\music-review-key.json"
```

브라우저로 실제 모델을 확인할 때는 모의 백엔드를 중지하고 아래 격리 서버를 실행한다. 프록시와 브라우저 호출도 이 원장을 공유한다.

```cmd
.venv\Scripts\python.exe -B -m eval.assistant_web serve --port 8298 --live --max-requests 10 --ledger "%CUK_EVAL_DIR%\budget.json"
```

별도 CMD 창의 클라이언트에서 앞선 답변을 읽고 다음 합성 발언을 입력한다. 고정 시나리오 비교에서는 `--adaptive`를 생략한다.

```cmd
cd /d C:\Users\soomin\PycharmProjects\cuk-career-ai\api
set "PYTHONUTF8=1"
.venv\Scripts\python.exe -B -m eval.assistant_web run --url http://127.0.0.1:3298 --case music-assistant --live --adaptive --output "%TEMP%\cuk-assistant-adaptive.json"
```

일반 상담처럼 시작 입력이 한 턴인 사례도 `--adaptive --turns 5`로 이어갈 수 있다. 중단 후 같은 합성 계정으로 돌아오려면 처음 실행 전 CMD에서 아래 임의 값을 한 번 생성한다. 빈 줄로 일시 중단할 수 있으며, 같은 CMD와 격리 서버를 유지한 상태에서 같은 명령에 `--resume`을 붙인다. 완료된 턴은 건너뛰고 처리 중이던 턴은 같은 요청 ID로 복구한다. 임시 DB를 사용하는 격리 서버를 재시작하면 해당 세션은 종료된다.

```cmd
for /f "delims=" %R in ('.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(24))"') do @set "CUK_EVAL_RESUME_SECRET=%R"
.venv\Scripts\python.exe -B -m eval.assistant_web run --url http://127.0.0.1:3298 --case undecided --live --adaptive --turns 5 --output "%TEMP%\cuk-assistant-adaptive-r01.json"
.venv\Scripts\python.exe -B -m eval.assistant_web run --url http://127.0.0.1:3298 --case undecided --live --adaptive --turns 5 --output "%TEMP%\cuk-assistant-adaptive-r01.json" --resume
```

CLI 일괄 평가도 동일한 명령에 `--resume`을 붙이면 실행을 마친 사례를 보존한다. 중단 당시 일부 턴만 기록된 사례는 원본을 보고서에 보관한 뒤 처음부터 실행한다. 기존 시도는 한도에 포함한다. 실행 옵션에서 같은 사례, 버전과 원장을 유지한다.

```cmd
.venv\Scripts\python.exe -B -m eval.assistant_quality --live --group consultation --version v3.1 --max-requests 12 --ledger "%CUK_EVAL_DIR%\budget.json" --output "%CUK_EVAL_DIR%\r01-v31-consultation.json" --resume
.venv\Scripts\python.exe -B -m eval.assistant_quality --analyze "%CUK_EVAL_DIR%\r01-v31-web-undecided.json"
.venv\Scripts\python.exe -B -m eval.assistant_review prepare-web "%TEMP%\cuk-assistant-adaptive-r01.json" --output "%CUK_EVAL_DIR%\adaptive-review.json"
.venv\Scripts\python.exe -B -m eval.assistant_review score "%CUK_EVAL_DIR%\adaptive-review.json" --output "%CUK_EVAL_DIR%\adaptive-scores.json"
.venv\Scripts\python.exe -B -m eval.assistant_review score "%CUK_EVAL_DIR%\music-review.json" --blind-key "%CUK_EVAL_DIR%\music-review-key.json" --output "%CUK_EVAL_DIR%\music-scores.json"
```

채점 명령을 실행하기 전에 평가표에 따라 각 응답의 `review`를 작성한다. 모의 평가와 미완주 대화가 실제 품질 목표를 충족한 사례로 집계되지 않는지 확인한다.

별도 평가자가 준비한 합성 비공개 사례는 `api/eval/assistant_cases.json`과 같은 형식을 사용한다. 최종 데이터에는 실패 복구와 기억 활용을 포함하고, 정성 평가에서 공식 카탈로그와 공고를 확인한다. 브라우저 저장소에만 있는 맞춤 노드의 검증은 팀의 서버 계약 협의가 필요하다.

```cmd
.venv\Scripts\python.exe -B -m eval.assistant_quality --live --dry-run --cases-file "%CUK_EVAL_DIR%\holdout.json" --version v3.1 --max-requests 30
.venv\Scripts\python.exe -B -m eval.assistant_quality --live --cases-file "%CUK_EVAL_DIR%\holdout.json" --version v3.1 --max-requests 30 --ledger "%CUK_EVAL_DIR%\budget.json" --budget-phase final --output "%CUK_EVAL_DIR%\final.json"
```
