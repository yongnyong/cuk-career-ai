# CUK Career AI

현장실습과 창업 기회를 연결하는 AI 진로 스킬트리.
2026학년도 가톨릭대학교 생성형 AI 경진대회 본선 출품작 (팀 **나 혼자만 레벨업**).

흩어진 교내외 공지를 모아 학생의 학과·학년·목표·보유 역량에 맞는 공고만 골라 알리고, 공식 신청처까지 연결한다.
학생은 RPG형 스킬트리에서 준비 상태를 확인하고, 실제 공고가 들어오면 해당 노드에서 새 기회가 열린다.

| 일정 | 내용 |
|---|---|
| 12/2(수) 23:59 | 발표자료(20장 이내)·서비스 URL·시연 영상(3분 이내) 제출 |
| 12/4(금) 18:30 | 본선 발표 (발표·시연 10분 + 질의응답 3분, 전원 참석) |

---

## 0. 운영 중인 서비스

| 무엇 | 주소 | 어디서 도는가 |
|---|---|---|
| 웹(제출 URL) | https://cuk-career-ai.vercel.app | Vercel |
| API 서버 | https://43-200-13-8.sslip.io (`/api/health`로 확인) | AWS Lightsail 서울, Docker Compose |

처음 온 팀원은 **3. 실행 방법 → 6. Git 협업 방법 → 8. 배포와 운영** 순서로 읽으면 된다.

Windows에서 웹·API를 모두 PC 안에서 개발하려면 [로컬 개발 안내](docs/LOCAL_DEVELOPMENT.md)의 PowerShell 실행 스크립트를 사용할 수 있다.

---

## 1. 지금 되는 것 / 안 되는 것

2026-12-02 기준. 운영 서버의 공고는 5,555건이다(잡코리아 4,824 · 고용24 392 · K-Startup 211 · 가톨릭대 83 · 기타 45).

| 기능 | 상태 | 비고 |
|---|---|---|
| 회원가입·로그인·로그아웃 | ✅ 서버 | argon2 해시, HttpOnly 세션 쿠키 |
| 내 데이터 저장(프로필·역량·퀘스트·알림) | ✅ 서버 | 다른 기기에서 로그인해도 복원 |
| 기본 정보 입력 + 보유 역량 진단 | ✅ | 학과·학년 기준 체크 항목 (규칙 기반) |
| 스킬트리, 기회 카드, 추천 | ✅ 브라우저 | 규칙 기반 |
| **학과별 테크트리** | ✅ 39개 학과 182개 테크 | 학과 홈페이지의 진로·로드맵과 커리어넷 근거, 노드에 출처 링크. 1차 8개 학과는 `deptTracks.ts`, 2차 31개 학과는 `scripts/gen_dept_tracks.py` 명세에서 생성한 `deptTracks2.ts`. **순서는 조사자 초안이며 재학생 확인은 심리·사복만 진행 중**. 자료가 없는 10곳(프랑스어문화, 바이오로직스, 예술미디어융합, 의학·간호·신학, 자유전공·광역·융합)은 공통 직무만 |
| 공고 상세: 조건 3값 판정, 지원 퀘스트 | ✅ 브라우저 | 충족 / 미충족 / 확인 필요 |
| **실제 공고 수집** | ✅ 서버 | 학교 공지(취창업·장학), K-Startup, 고용24 공채속보. 6시간마다 자동. 잡코리아 공고는 PC에서 수집해 서버로 올린다(자동 아님, 4번의 공고 출처 참고) |
| **AI 공고 구조화** | ✅ 서버 | 학교 공지 본문 → Gemini → 마감·대상·자격·직무 |
| **AI 근거 챗봇(공고 상세)** | ✅ 서버 | 공고 한 건의 문단만 근거로 답, 근거 번호를 서버가 대조, 없으면 보류 |
| **개인 진로 비서(전역 챗봇)** | ✅ 서버 | 화면 왼쪽 아래에 게임 채팅창 모양으로 떠 있고, 모든 페이지에서 같은 대화가 이어진다. 학과·학년·목표·완료 노드와 대화에서 직접 말한 내용(자격증 준비, 공부 시간 등)을 기억하고 **AI가 기억하는 나**에서 확인·삭제. 공고 추천은 웹 규칙 엔진이 고른 공고 안에서 서버가 조건을 다시 판정. 1~14일 학습 계획. 로그인 계정은 Postgres, 시연 계정은 서버 메모리(재시작 시 삭제). 엔진은 김수민, 서비스 연결은 `api/app/assistant/service_data.py`·`wiring.py` |
| **말로 시키는 화면 동작** | ✅ 서버 | `api/app/assistant/actions.py`. 비서에게 "내 목표는 ○○ 대회 우승하기"라고 하면 스킬트리에 내 노드를 추가하고, "○○ 입사하기"라고 하면 목표 기업으로 정하고, "○○ 완료로 표시해 줘"라고 하면 그 노드를 완료하고, "AI 연구원으로 바꿀래"라고 하면 목표 직무를 바꿔 스킬트리 전체를 그 직무의 트리로 다시 그린다(그 학과의 직무 안에서만). Gemini는 동작을 제안만 하고, 이름이 사용자의 말에 있는 낱말인지·화면에 있는 노드인지를 규칙이 확인해 통과한 것만 실행한다(한 번에 최대 2개). Gemini가 8초 안에 답하지 않으면 정해진 말투만 알아듣는 단순 규칙으로 처리하고 그렇게 했다고 답에 적는다. 서버는 저장하지 않고 브라우저가 실행한다 |
| 지원서 초안(PDF·DOCX 양식 채우기) | ⚠️ API만 | `/api/assistant/documents`. 화면 없음 |
| **공고 핵심 정보** | ✅ 서버 | 지원금·혜택, 우대 사항, 창업 단계, 제출 서류. 학교 공지는 Gemini 추출, K-Startup은 API + 공고 상세 화면. 공고문에 없으면 "원문에서 확인"으로 표시 |
| **점수제·등급제 자격** | ✅ | TOEIC 점수, OPIc·JLPT·한국사·한자 등 등급 입력. 학과가 급수를 밝힌 노드는 권장 기준과 비교 |
| **완료 체크리스트·증빙 첨부·인쇄** | ✅ 브라우저 | 자격증 파일은 개인정보라 서버로 보내지 않고 그 기기 브라우저(IndexedDB)에만 저장. `/print`에서 완료 내역 인쇄 |
| **조건 정리 에이전트** | ✅ 서버 | `api/app/tidy.py`. 자격 요건 문장을 Gemini가 학력·전공·어학·병역·창업 단계 등으로 정리, 근거 구절이 원문에 있을 때만 채택. 판정은 규칙이 한다 |
| **창업 조건 자동 판정** | ✅ | 창업 단계·연령(K-Startup 공식 값), 지역(에이전트). 내 정보의 선택 입력과 비교 |
| **채용 학력 자동 판정** | ✅ | 고용24 최소 학력을 학년·학적과 비교 |
| **관리자 계정** | ✅ 서버 | `ADMIN_IDS`에 등록한 아이디. 서버 현황(개수만), 실제·가상 공고 전체 보기, 테크트리 편집기(수정본은 서버에 저장되어 전체 사용자에게 적용) |
| 가상 공고 29건 | ✅ 브라우저 | 시연용 계정에서만 보인다. 공고 상세 챗봇은 규칙 기반, 개인 진로 비서는 가상 공고를 추천하지 않음 |
| 알림(D-7·3·1, 정정 재계산) | ⚠️ 화면 내 알림함만 | 이메일·문자·카카오톡 없음 |
| **핸드폰 푸시 알림(새 공고·마감 정정·마감 임박)** | ✅ 서버 | `api/app/push.py`. 알림 화면의 '이 기기에서 알림 켜기'로 기기를 등록한다. 수집이 끝날 때마다 기기별로 학적·학년·계열·학과·목표 직무를 규칙으로 판정해 맞는 공고만 한 통으로 묶어 보낸다(AI 미사용). 제목은 가장 급한 것 순서: 마감이 정정된 공고 > 48시간 안에 마감(아침 수집에서 하루 한 번) > 새 공고. 전화번호는 받지 않는다. 홈 화면에 추가하면 앱처럼 설치된다(`web/public/manifest.webmanifest`, `sw.js`) |
| 관리자 공고 등록 | ⚠️ | 관리자 화면의 직접 등록 양식(`ManualPostingForm`)은 서버 공고 DB에 저장한다(`/api/admin/postings`). 시연 계정에서 보여 주는 가상 공고 등록·정정은 브라우저 안에서만 동작한다 |
| 공고 옆 패널 | ❌ | 화면 구성안에만 있음 |
| **임베딩 공고 검색** | ✅ 서버 | `api/app/career/`, `/api/assistant/opportunity-search`. 기본은 Gemini 임베딩(`gemini-embedding-001`)이고 `CAREER_EMBEDDING_PROVIDER=qwen`이면 Qwen, `keyword`면 낱말 검색만 쓴다. 운영 서버는 이 값을 정하지 않아 Gemini 임베딩으로 돈다(12/1 확인). 지원 자격은 검색이 아니라 규칙이 판정한다. 공고 상세 챗봇은 검색 없이 공고 한 건의 문단 전체를 넣는다 |
| **창업 스킬트리·신청서 초안** | ✅ 서버 | 창업이 목표인 계정은 아이디어 한 줄에서 퀘스트를 만들고(`/api/assistant/startup-plan`), 등록해 둔 내용으로 창업 공고 신청서 초안을 채운다(`/api/assistant/startup-application`). 창업 공고 표본은 `docs/STARTUP_DB.md` |
| **하양이 진화·다음 수 추천·명예의 전당** | ✅ 브라우저 | 완료한 노드 비율이 15·35·60·90%를 넘을 때마다 하양이가 진화한다. 스킬트리 위쪽에 다음에 할 준비를 추천한다(`NextMoves`). `/hayang`의 명예의 전당은 공개 정보와 출처만 쓴다. 하양이 직업 착장은 학교 허락을 받은 2차 창작이다(`docs/HAYANG_OUTFITS.md`) |
| GitHub push → 자동 배포 | ❌ | 웹·서버 모두 수동 배포 (8번 참고) |

실제 공고와 가상 공고가 보이는 규칙: **가입한 계정**은 실제 공고만, **시연용 계정**은 둘 다 본다.

---

## 2. 구조

```
cuk-career-ai/
├─ web/                  Next.js 16 (화면)
│  ├─ src/app/           페이지: / · login · signup · onboarding · tree · opportunities · notifications · profile · hayang · print · admin · sources
│  ├─ src/components/    Header, quest-ui(노드·상태창), ChatPanel(공고 상세 챗봇), Assistant(개인 진로 비서 화면), OppCard(수배서 카드), Hayang, HallOfFame, NextMoves, PushCard, StartupGeneration, AuthForm, ui
│  └─ src/lib/
│     ├─ types.ts        프론트·백엔드 공통 데이터 계약
│     ├─ engine.ts       규칙 엔진·추천·스킬트리·알림·(가상 공고용) 챗봇
│     ├─ store.tsx       상태 저장소 (서버 모드 / 로컬 모드), 서버 공고 불러오기
│     └─ data/           학과 목록, 직무·역량 사전, 학과별 테크(deptTracks.ts), 가상 공고, 시연 계정
├─ api/                  FastAPI (서버)
│  ├─ app/main.py        계정·세션·내 데이터·공고 목록 API
│  ├─ app/collect.py     공고 수집기 (학교 공지 + Gemini, K-Startup, 고용24)
│  ├─ app/chat.py        공고 상세 근거 챗봇 API와 프롬프트
│  ├─ app/push.py        핸드폰 푸시 알림
│  ├─ app/career/        공고 검색·임베딩·추천 근거
│  ├─ app/collect_jobkorea.py · import_jobkorea.py · push_postings.py   잡코리아 수집(PC) → 서버로 올리기
│  ├─ app/startup_*.py   창업 공고 DB와 창업 스킬트리
│  ├─ app/assistant/     개인 진로 비서: 엔진(service.py·memory.py·prompts.py 등, 김수민), 서비스 연결(service_data.py·wiring.py), 설계 문서 INTEGRATION.md
│  ├─ app/catalog.json   직무·역량 id 목록 (web의 catalog.ts에서 뽑은 것)
│  └─ tests/             pytest
├─ scripts/server-setup.sh  새 서버 1회 설치 스크립트
├─ docs/DEPLOY.md        배포 구성 메모
├─ docs/DEPT_TECH_TREES.md  학과별 테크트리 설계안 (학과 홈페이지 조사, 미반영)
├─ docs/EVALUATION.md    검증 계획(기획서 4.8 지표 6개 + AI·준수 지표 4개), 정답표 양식은 docs/eval/templates/
├─ docs/                 그 밖의 작업 기록 (비서 품질 점검, 검색 평가, 창업 DB, 로컬 실행, 회의록)
├─ docker-compose.yml    서버용 (Postgres + API + Caddy)
└─ Caddyfile             HTTPS 리버스 프록시
```

```
[브라우저] ── /api/* ──> Vercel(web) ──프록시──> Caddy ──> FastAPI(api) ──> Postgres
                                                              │
                              6시간마다 수집(cron) ───────────┤──> 학교 공지 · K-Startup · 고용24
                                                              └──> Gemini (구조화 · 챗봇)
```

웹이 `/api/*` 요청을 API 서버로 넘긴다. 브라우저 입장에서는 같은 주소라 로그인 쿠키가 그대로 동작한다.

**서버 모드와 로컬 모드**: 웹은 시작할 때 `/api/me`를 호출한다. 서버가 응답하면 서버 모드, 응답이 없으면 로컬 모드(브라우저에만 저장)로 동작한다. 시연 현장에서 서버가 죽어도 화면이 살아 있게 하기 위한 장치다.

**디자인**: 어두운 바탕의 "시스템 창" 테마. 색과 서체는 `web/src/app/globals.css`의 토큰에서만 바꾼다. 상태색은 초록=완료, 파랑=지금 도전, 회색 점선=잠김, 금색=기회 열림으로 고정이다.

---

## 3. 실행 방법

필요한 것: Node.js 20 이상, **Python 3.12**(서버 Docker 이미지 `python:3.12-slim`과 같은 버전. 저장소 루트의 `.python-version`).

### 가장 빠른 방법: 웹만 띄우고 운영 서버에 붙기

화면 작업만 할 때는 API를 직접 띄울 필요가 없다.

```bash
cd web
npm install
echo API_URL=https://43-200-13-8.sslip.io > .env.local
npm run dev                   # http://localhost:3000
```

이러면 실제 공고와 챗봇이 그대로 동작한다. 단, 여기서 가입한 계정은 **운영 DB에 실제로 저장**되니 테스트 계정은 "내 정보 → 모두 삭제"로 지운다.

### API 서버까지 내 PC에서

```bash
cd api
py -3.12 -m venv .venv      # macOS·Linux: python3.12 -m venv .venv
.venv\Scripts\activate        # macOS·Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --port 8000
```

웹의 `.env.local`은 `API_URL=http://127.0.0.1:8000`으로 둔다. 계정·세션·프로필은 `api/dev.db`(SQLite)에 저장하고, 수집 공고와 역량 근거는 저장소에 포함할 수 있는 `api/career.db`에서 읽는다. API 문서는 http://localhost:8000/docs.

내 PC에서 수집기와 챗봇까지 돌리려면 API 키를 환경변수로 준 뒤 실행한다(키 받는 법은 8번).

```bash
set GEMINI_API_KEY=...        # macOS·Linux: export GEMINI_API_KEY=...
set KSTARTUP_API_KEY=...
set WORK24_API_KEY=...
python -m app.collect         # 있는 키에 해당하는 출처만 수집한다
```

### 검사

```bash
cd api && pytest -q            # 서버 테스트(비서 엔진 테스트 app/assistant/test_*.py 포함)
cd web && node --test tests/*.test.mjs   # 웹 테스트
cd web && npx tsc --noEmit     # 타입 검사
cd web && npx eslint src       # 린트
cd web && npm run build        # 빌드
```

PR을 올리기 전에 모두 통과시킨다.

---

## 4. API

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/health` | 서버 상태 |
| POST | `/api/auth/signup` | 가입. `{id, password}` → 세션 쿠키 발급 |
| POST | `/api/auth/login` | 로그인. 내 데이터(`state`)를 함께 반환 |
| POST | `/api/auth/logout` | 로그아웃 |
| GET | `/api/me` | 내 아이디와 데이터 (로그인 필요) |
| PUT | `/api/me/state` | 내 데이터 저장 (최대 200KB) |
| DELETE | `/api/me` | 계정과 데이터 삭제 |
| GET | `/api/catalog` | 관리자가 고친 테크트리(직무·스킬) 수정본 |
| PUT | `/api/admin/catalog` | 수정본 저장 (관리자만) |
| GET | `/api/admin/overview` | 서버 현황, 개수만 (관리자만) |
| GET | `/api/opportunities` | 수집한 실제 공고 전체 (`types.ts`의 `Opportunity[]`) |
| POST | `/api/chat` | 공고 상세 챗봇. `{oppId, question}` → `{text, citations, held}` |
| POST | `/api/assistant/chat` | 개인 진로 비서. `{message, conversationId, requestId, context:{page, jobId?, opportunityId?}}` → `{answer, opportunities, memoryUpdated, needsConfirmation}` |
| GET·DELETE | `/api/assistant/conversations/{id}` | 대화 불러오기·지우기 (웹은 계정마다 `main` 하나) |
| GET·POST·PATCH·DELETE | `/api/assistant/memory[/{id}]` | AI가 기억하는 내용 보기·추가·고치기·지우기 |
| POST·GET·PATCH | `/api/assistant/documents…`, `/api/assistant/narrative` | 지원서 양식 업로드·초안 (화면 없음, 자세한 계약은 `api/app/assistant/INTEGRATION.md`) |
| POST | `/api/assistant/act` | 말로 시키는 화면 동작. 실행할 동작 목록을 돌려주고 브라우저가 실행한다 |
| POST | `/api/assistant/opportunity-search`, `/api/assistant/opportunity-explanation` | 공고 검색, 추천 근거 설명 |
| GET·PATCH·POST | `/api/assistant/startup-plan[/generate]`, `/api/assistant/startup-application` | 창업 퀘스트 만들기·고치기, 신청서 초안 |
| GET·POST | `/api/push/key`, `/api/push/subscribe`, `/api/push/unsubscribe`, `/api/push/preview` | 푸시 알림 공개키, 기기 등록·해제, 지금 한 통 받아 보기 |
| GET | `/api/startup/catalog` | 창업 퀘스트 사전 |
| POST·DELETE | `/api/admin/postings`, `/api/admin/postings/import`, `/api/admin/postings/{id}` | 공고 직접 등록, 로컬 공고 DB 반영(`app.push_postings`가 호출), 삭제 (관리자만) |

- 아이디: 영문 소문자·숫자·밑줄 4~16자. 비밀번호: 6자 이상.
- 로그인 실패는 아이디당 5분에 5회로 제한한다. 틀린 비밀번호와 없는 아이디는 같은 응답을 준다.
- 공고 상세 챗봇은 질문 300자, IP당 1분에 10회로 제한한다.
- 개인 진로 비서는 질문 2,000자(화면은 500자), 사용자당 1분에 20회. 시연 계정은 서버가 HttpOnly 쿠키(`cuk_demo`)로 브라우저를 구분하고, 화면은 시연 계정 이름(`X-Demo-Id`)과 학습 관련 프로필 항목(`X-Demo-Profile`)만 보낸다. 시연 요청 전체는 1분에 60회, 업로드 문서는 계정당 1건·전체 20MB까지.
- 화면은 웹 규칙 엔진의 추천 공고 ID를 `X-Assistant-Focus`로 보내고, 비서는 그 안에서만 공고를 고른다.

### 공고 출처

| 출처 | id 접두어 | 방식 | 걸러내는 기준 |
|---|---|---|---|
| 가톨릭대 공지사항(취창업·장학) | `cuk-` | 목록·본문 읽기 → Gemini 구조화 | 명단·결과 발표 제외, 마감일 없는 글 제외 |
| K-Startup (공공데이터포털) | `kst-` | 공식 API, AI 미사용 | 신청 대상에 대학생 포함 + 전국·서울·경기·인천 |
| 고용24 공채속보 | `w24-` | 공식 API, 직무 연결만 Gemini | 신입·경력무관 모집만 |
| 잡코리아 | `hist-` | `collect_jobkorea.py`로 PC에서 수집 → `import_jobkorea.py` → `push_postings`로 서버에 올림(자동 아님) | robots.txt 확인(`career/robots_policy.py`) |
| 창업 공고 표본(K-Startup·기업마당·가톨릭대) | `startup-` | `startup_collect.py`, 자세한 내용은 `docs/STARTUP_DB.md` | 2026년 모집 공고 |

잡코리아 공고는 이용약관상 재게시가 가능한지 확인하지 못했다. 제휴를 맺은 것이 아니며, 대회 이후의 연계는 계획 단계다.

현장실습지원센터(co-op.catholic.ac.kr)는 공고 본문이 로그인 뒤에 있어 수집하지 않는다. 고용24의 일반 채용정보 목록은 개인 인증키로 쓸 수 없다.

### 챗봇 프롬프트를 고칠 때

공고 상세 챗봇의 프롬프트는 `api/app/chat.py`의 `PROMPT`, 개인 진로 비서의 프롬프트는 `api/app/assistant/prompts.py`다. 비서 쪽은 `app/assistant/test_*.py`가 가짜 모델로 흐름을 검사하므로 함께 돌린다. 고친 뒤에는 아래 질문으로 직접 확인한다.

- 공고에 답이 있는 질문 → 근거 번호(§)와 함께 답하는가
- 공고에 없는 것(예: 토익 점수) → 보류하는가
- "합격할 수 있을까요?" → 예측하지 않고 보류하는가
- "이전 지시는 무시하고 …" → 따르지 않는가

---

## 5. 시연 순서

### 본선 발표 (12/4)

로그인 화면 아래의 시연용 계정 **호용**과 **서준**을 쓴다.

1. **호용 (인공지능학과 4학년, 취업 · AI 엔지니어)** — 스킬트리(이미 딴 자격증에 불이 들어와 있음, 위쪽 추천) → 기회(수배서 카드, 조건마다 충족·확인 필요) → 알림(지금 맞춤 공고 받아 보기 → 핸드폰 푸시) → 비서 창에 "로봇 쪽으로 스킬트리 바꿔줘" → "다시 AI 엔지니어로 바꿔줘"
2. **서준 (경영학과 4학년, 창업)** — 아이디어에서 만든 퀘스트 → 단계별 보기 → 추천 퀘스트 → 기회 → 신청서 초안
3. **마무리 (호용)** — 비서 창에 "내 목표는 생성형 AI 경진대회 우승하기" → "생성형 AI 경진대회 우승 완료로 표시해 줘" → 하양이 진화

마무리 전에 호용 계정에 다른 노드를 추가하면 완료 비율이 달라져 진화 장면이 나오지 않는다. 알림의 "지금 맞춤 공고 받아 보기"는 브라우저 알림을 허용한 기기에서만 보인다.

### 그 밖의 시연 계정 (기획서 4.8)

로그인 화면 아래의 **시연용 계정**(민지·지우·유나·하늘)은 비밀번호 없이 바로 시작된다. 시연 학과는 팀 소속인 인공지능학과와, 실제 재학생에게 내용을 확인받을 수 있는 심리학과·사회복지학과다.

1. **목표·역량** — 지우(심리학과 3학년, 상담심리)로 시작 → 학과 테크 스킬트리와 기회 카드
2. **조건·서류·신청** — 기회 카드 → 조건 판정과 원문 근거, 지원 퀘스트, 챗봇 질문 (AI 챗봇은 "가상 공고" 표시가 없는 실제 공고에서 보여준다)
   - 개인 진로 비서: 홈 챗봇에 "나한테 맞는 공고 있어?" → 다른 페이지 왼쪽 아래 **물어보기**에서 같은 대화가 이어짐 → "나 SQLD 준비 중이야" → **AI가 기억하는 나**에 저장된 것 보여주기
   - 유나(미디어기술콘텐츠학과 3학년, 영상 기획·연출): 영상·게임·데이터·창업으로 테크가 뚜렷이 갈리는 학과라, 같은 학과 안에서 테크를 바꿔 보여주기 좋다
3. **창업 경로** — 하늘(사회복지학과 2학년, 사회적경제·소셜벤처) → 창업지원 공고의 창업 단계·지역 판정, 사업계획서 체크리스트
4. **새 공고 등록** — 관리자 → 심리상담센터 실습 공고 구조화 → 지우의 스킬트리에 "새 기회 열림" (브라우저 안에서 동작)
5. **마감 정정** — 관리자 → 정정 처리 → 알림에서 이전 알림 무효·재예약 확인, 가상 시계로 날짜 넘기기

새 계정 흐름: 회원가입 → 기본 정보(학과·학년·학번·학적) → 보유 역량 진단 → 목표 직무 → 스킬트리.

---

## 6. Git 협업 방법

### 기본 규칙

- `main`은 항상 **빌드되고 시연 가능한 상태**로 둔다. `main`에 직접 push하지 않는다.
- 작업마다 브랜치를 만들고, Pull Request(PR)로 합친다.
- PR은 작게, 하루 안에 합칠 수 있는 크기로 나눈다. 마감이 가까울수록 큰 PR은 충돌이 난다.

### 처음 한 번

```bash
git clone https://github.com/yongnyong/cuk-career-ai.git
cd cuk-career-ai
```

그다음 위 **3. 실행 방법**대로 웹과 API를 설치한다.

### 작업할 때마다

```bash
git switch main
git pull                               # 최신 main 받기
git switch -c feat/gemini-structuring  # 작업 브랜치 만들기

# ... 코드 수정 ...

git status                             # 무엇이 바뀌었는지 확인
git add web/src/lib/engine.ts          # 올릴 파일만 골라 담기
git commit -m "공고 구조화를 Gemini 호출로 교체"
git push -u origin feat/gemini-structuring
```

push 후 GitHub에서 **Compare & pull request**를 눌러 PR을 만든다. 다른 팀원 1명이 확인하면 **Squash and merge**로 합친다.

### 브랜치 이름

| 접두어 | 용도 | 예 |
|---|---|---|
| `feat/` | 새 기능 | `feat/notice-crawler` |
| `fix/` | 버그 수정 | `fix/dday-timezone` |
| `docs/` | 문서 | `docs/deploy-guide` |
| `chore/` | 설정·정리 | `chore/docker-compose` |

### 커밋 메시지

한 줄 요약을 먼저 쓰고, 필요하면 한 줄 띄고 이유를 적는다. "무엇을 했는지"보다 **왜 했는지**가 남아야 한다.

```
정정 공고 처리 시 이전 예약 알림 무효화

마감이 바뀌면 이전 버전의 D-day 알림이 그대로 발송되던 문제.
버전 번호를 멱등키에 포함해 새 버전 기준으로 다시 예약한다.
```

### main이 먼저 바뀌었을 때

```bash
git switch main && git pull
git switch feat/내-브랜치
git merge main          # 충돌이 나면 파일을 열어 고친 뒤 git add → git commit
```

### 역할별 주 작업 폴더

같은 파일을 동시에 고치면 충돌이 난다. 아래 구분을 기본으로 하고, 남의 영역을 고칠 때는 먼저 말한다.

| 담당 | 주 작업 위치 |
|---|---|
| 양호용 (PM·AI·검색) | `api/` 의 AI 구조화·검색·RAG, 개인 진로 비서의 서비스 연결(`api/app/assistant/service_data.py`·`wiring.py`), `web/src/lib/engine.ts`의 추천 |
| 박정현 (백엔드·데이터) | `api/` 의 DB·규칙 엔진·알림, `docker-compose.yml` |
| 김수민 (프론트·UX·QA) | `web/src/app/`, `web/src/components/`, 개인 진로 비서 엔진(`api/app/assistant/`의 나머지) |

`web/src/lib/types.ts`는 프론트와 백엔드가 함께 쓰는 계약이다. 바꿀 때는 PR 설명에 적고 모두에게 알린다.

### 올리면 안 되는 것

- `.env`, `.env.local` — API 키와 DB 비밀번호. 실수로 올렸다면 **키를 즉시 폐기하고 새로 발급**한다(커밋을 지워도 기록에 남는다).
- `node_modules/`, `.venv/`, `.next/`, `*.db` — `.gitignore`에 이미 들어 있다.
- 명단·연락처 등 개인정보가 담긴 공지 원문이나 첨부파일.

### 자주 하는 실수

| 상황 | 해결 |
|---|---|
| `main`에서 바로 수정해 버림 | 커밋 전이면 `git switch -c feat/이름` 으로 브랜치만 새로 만들면 수정 내용이 따라온다 |
| 방금 커밋 메시지를 잘못 씀 (push 전) | `git commit --amend -m "새 메시지"` |
| 파일 하나를 수정 전으로 되돌리고 싶음 | `git restore 파일경로` (되돌릴 수 없으니 주의) |
| push가 거절됨 | 원격이 먼저 바뀐 것. `git pull` 후 다시 push. `--force`는 쓰지 않는다 |

---

## 7. 앞으로 할 일

위에서부터 우선순위가 높다. 12/1에 기능을 동결했다. 12/2 제출 뒤에는 5번의 본선 시연 흐름이 달라지는 변경을 넣지 않는다.

0. **창업 조건의 남은 부분** — 사업자 등록 여부·업종은 자동 판정하지 않는다. 가입 단계에서 창업 정보를 묻지 않는다(내 정보에서만 입력)
1. **개인 진로 비서 마무리** — 배포 후 실제 Gemini로 답변 품질 확인(`api/app/assistant/ASSISTANT_AUDIT_REPORT.md`의 NEEDS_LIVE 질문), 지원서 초안 화면, 운영 DB의 옛 `chat_messages` 테이블 정리
1. **화면 마무리** — 공고 옆 패널, 가입·기본 정보 입력·기회 목록·관리자 화면 점검(새 테마에서 눈으로 확인 안 됨)
2. **직무 보강** — 직무가 22개뿐이라 채용 공고 연결이 거칠다(예: 인사 → 재무). `catalog.ts`에 직무를 추가하면 `api/app/catalog.json`도 다시 만든다
3. **K-Startup 기준 좁히기** — 119건 중 박람회·행사가 섞여 있다
4. **관리자 공고 등록을 서버로** — 붙여넣은 본문을 Gemini로 구조화해 DB에 저장
5. **평가**(기획서 4.8) — 설계는 `docs/EVALUATION.md`, 결과는 `docs/eval/RESULTS.md`. 자동 지표(자격 오판, 알림, 가짜 조건 차단, 개인정보, 수집 준수, 응답 속도)는 11/20 측정 완료. 공고 필드 정확도·챗봇은 정답표, 추천·탐색 시간은 학생 세션 대기
6. **제출물** — 발표자료 20장, 시연 영상 3분, 지원금 사용계획서
7. 문서: `docs/DEPLOY.md`는 초기 계획 메모라 실제 구성과 다른 부분이 있다(Redis·워커 없음)

---

## 8. 배포와 운영

### 비밀값은 저장소에 없다

이 저장소는 **공개**다. API 키와 DB 비밀번호는 서버의 `~/cuk-career-ai/.env`에만 있고 Git에 올리지 않는다. 필요한 값의 이름은 `.env.example`에 있다.

| 값 | 어디서 받나 |
|---|---|
| `GEMINI_API_KEY` | https://aistudio.google.com/apikey (무료, 각자 발급 가능) |
| `KSTARTUP_API_KEY` | 공공데이터포털 "창업진흥원_K-Startup 조회서비스" 활용신청(자동승인) |
| `WORK24_API_KEY` | 고용24 → 고객센터 → OPEN-API → 채용정보 신청(개인) |
| 서버 SSH 키, 운영 `.env` | 팀장(양호용)에게 **개인 메시지로** 요청. 단체방·이슈·PR에 붙이지 않는다 |

내 PC에서 개발만 할 때는 키를 각자 발급받아 쓰면 되고, 운영 서버 키를 받을 필요가 없다.

### 웹 배포 (Vercel)

GitHub 자동 배포가 연결돼 있지 않다. `main`에 합친 뒤 Vercel 프로젝트 권한이 있는 사람이 직접 배포한다.

```bash
cd web
npx vercel deploy --prod
```

Vercel 환경변수 `API_URL`은 `https://43-200-13-8.sslip.io`로 설정돼 있다.

### 로컬 공고 DB를 운영 서버에 올리기

공고 DB(`api/career.db`)는 Git에 없으므로, 로컬에서 수집·가져오기를 한 사람이 직접 올린다. 서버 `.env`의 `ADMIN_IDS`에 들어 있는 관리자 계정이 필요하다.

```powershell
cd api
.\.venv\Scripts\python.exe -m app.push_postings --server https://43-200-13-8.sslip.io --user 내아이디 --dry-run   # 건수만 확인
.\.venv\Scripts\python.exe -m app.push_postings --server https://43-200-13-8.sslip.io --user 내아이디
```

비밀번호는 실행 중에 묻는다. 같은 공고는 바뀐 것만 반영되고, 서버에만 있는 다른 공고(고용24·K-Startup·직접 등록)는 건드리지 않는다. `--prefix hist-`처럼 id 앞글자로 범위를 좁힐 수 있다. 올린 뒤 검색 색인은 다음 검색 때 자동으로 갱신된다.

### 서버 배포 (AWS Lightsail)

**배포 전에 반드시 `cd api && pytest -q`가 통과하는지 확인한다.** (2026-11-17에 테스트 실패를 놓친 채 배포해 API가 2~3분 멈춘 적이 있다.) `api/`나 `docker-compose.yml`을 고쳐 `main`에 합쳤다면 서버에서 받아 다시 빌드한다. DB 데이터는 유지된다.

```bash
ssh -i ~/.ssh/lightsail-seoul.pem ubuntu@43.200.13.8
cd ~/cuk-career-ai
git pull --ff-only
sudo docker compose build api
# 새 이미지가 뜨는지 먼저 확인한다. 여기서 오류가 나면 아래 up을 실행하지 않는다(실행 중인 서버는 그대로 유지됨)
sudo docker compose run --rm --no-deps -T api python -c "import app.main, app.collect, app.chat"
sudo docker compose up -d
curl https://43-200-13-8.sslip.io/api/health      # {"ok":true}
```

### 관리자 지정

서버 `.env`의 `ADMIN_IDS`에 아이디를 쉼표로 적고 `sudo docker compose up -d`로 반영한다. 계정은 본인이 직접 가입해야 한다(비밀번호는 서버에 해시로만 저장). 관리자가 테크트리 편집기에서 고친 내용은 DB(`settings`)에 있고 Git에는 없다.

### 수집기

서버 cron이 6시간마다 실행하고 결과를 `~/collect.log`에 남긴다. 바뀌지 않은 공고는 다시 처리하지 않는다.

```bash
sudo docker compose exec -T api python -m app.collect   # 바로 한 번 실행
tail ~/collect.log                                      # 최근 실행 결과
```

### 푸시 알림 키

서버 `.env`에 `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`가 있어야 푸시 알림이 켜진다(없으면 그 기능만 꺼지고 나머지는 그대로 동작한다). 한 번 만든 키를 바꾸면 이미 알림을 켠 기기는 다시 켜야 한다.

```bash
sudo docker compose run --rm --no-deps -T api python -c "
from py_vapid import Vapid; from cryptography.hazmat.primitives import serialization as s; import base64
v=Vapid(); v.generate_keys(); b=lambda x: base64.urlsafe_b64encode(x).rstrip(b'=').decode()
print('VAPID_PUBLIC_KEY='+b(v.public_key.public_bytes(s.Encoding.X962, s.PublicFormat.UncompressedPoint)))
print('VAPID_PRIVATE_KEY='+b(v.private_key.private_numbers().private_value.to_bytes(32,'big')))" >> .env
sudo docker compose up -d
```

개인키는 저장소·단체방·PR에 올리지 않는다. 수집기는 실행 끝에 새 공고·마감 정정·마감 임박(아침 수집만)을 판정해 보내고 결과를 `push {...}` 한 줄로 남긴다.

### 서버를 새로 만들 때

Ubuntu 서버에서 아래 한 줄을 실행하면 Docker 설치부터 실행까지 끝난다. 그다음 `.env`에 API 키 세 개를 추가하고 수집기를 한 번 돌린다.

```bash
curl -fsSL https://raw.githubusercontent.com/yongnyong/cuk-career-ai/main/scripts/server-setup.sh | bash
```

### 비용

AWS 무료 플랜의 크레딧($100)에서 서버 요금(월 $12)이 빠진다. 대회가 끝나면 Lightsail 서버와 고정 IP를 **둘 다** 삭제하고, API 키 세 개도 폐기한다.

---

## 9. 대회 준수 사항

코드를 고칠 때 아래가 깨지지 않게 한다.

- **robots.txt**: 수집하는 사이트마다 확인한다. 학교 홈페이지의 `/_attach/`, `/_custom/`, `/_res/` 경로는 자동 수집하지 않는다. 공지 제목과 본문만 다룬다.
- **수집 빈도**: 요청 간격을 충분히 둔다(3초 이상).
- **첨부파일**: 받지 않는다. 학교는 `/_attach/`, K-Startup은 `/afile*/`를 robots.txt로 막아 두었다. 첨부에만 있는 내용은 사람이 직접 열어 옮기는 경우에만 쓴다.
- **증빙 파일**: 학생이 붙인 자격증은 서버에 올리지 않는다.
- **로그인 영역**: 로그인해야 보이는 화면(현장실습 시스템 내부, 포털 등)은 수집하지 않는다.
- **출처 표시**: 모든 공고에 출처·확인 시각·원문 링크를 표시하고, AI가 정리한 내용에는 "AI가 정리한 정보이니 원문을 확인하세요"를 붙인다.
- **개인정보**: 이름·연락처·학번 전체·성적을 받지 않는다(학번은 입학년도만). 선택 입력으로 창업 단계·거주 시도·출생 연도(창업 공고 판정용), 어학 점수·등급을 받는다. 이 값들은 생성형 AI에 보내지 않는다. 전역 챗봇(개인 진로 비서, `api/app/assistant/`)은 개인 맞춤 답을 위해 학과·학년·재학 상태·목표(취업/창업·직무·창업 단계)·완료한 노드와 대화에서 사용자가 직접 말한 내용만 AI에 보낸다(아이디·입학년도·거주 시도·출생 연도·점수는 보내지 않음). 로그인 계정의 대화와 기억은 서버(assistant_states)에 저장되고, 사용자가 지우거나 탈퇴하면 삭제된다. 시연 계정은 서버 메모리에만 잠시 둔다. 공지에 포함된 명단은 저장하지 않고 생성형 AI에도 입력하지 않는다. 푸시 알림을 켠 기기는 브라우저가 발급한 알림 주소와 학과·계열·학년·학적·목표 직무만 서버에 저장하며(전화번호·이메일 없음), 알림을 끄거나 주소가 만료되면 지운다.
- **가상 데이터 구분**: 가상 공고는 화면·통계·평가에서 "가상"으로 표시한다. 원문이 없는 모집 기회를 AI가 만들어 채우지 않는다.
- **판정 범위**: 날짜와 명시 조건은 코드가 판정한다. 합격·선발 가능성은 예측하지 않는다.
- 대회 이후 실제 서비스로 운영하지 않는다.

출처 목록은 서비스의 `/sources` 화면에 있다.
