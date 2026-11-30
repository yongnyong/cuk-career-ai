"""Exercise real adapter retries and live-check budgets without network or delays."""

import json
import logging
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Event
from urllib.error import HTTPError

import pytest

from . import live_check, model, router
from .contracts import ChatRequest
from .errors import ModelServiceUnavailable, ModelUnavailable
from .test_chat import make_assistant, update
from .test_documents import client_for
from .test_gemini_diagnostics import candidate, response


def http_error(status=503):
    return HTTPError("https://example.invalid", status, "private upstream details", {},
                     response({"error": {"status": "UNAVAILABLE" if status == 503 else "UNKNOWN"}}))


def install_transport(monkeypatch, *replies):
    pending = iter(replies)
    calls = []
    waits = []

    def fetch(request, timeout):
        calls.append(request)
        reply = next(pending)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(model, "urlopen", fetch)
    monkeypatch.setattr(model, "sleep", waits.append)
    return calls, waits


def test_provider_retries_503_with_exponential_backoff(monkeypatch):
    calls, waits = install_transport(monkeypatch, http_error(), http_error(), candidate({"answer": "모의 답변"}))
    client = model.GeminiModel("fixture-key", "gemini-fixture")
    assert client.generate("fixture instruction", {}, {}) == {"answer": "모의 답변"}
    assert len(calls) == 3 and waits == [1, 2]
    assert all(request.method == "POST" and request.data == calls[0].data for request in calls)


@pytest.mark.parametrize("status", [302, 400, 401, 403, 404, 429, 500, 504])
def test_other_http_failures_are_not_retried(monkeypatch, status):
    calls, waits = install_transport(monkeypatch, http_error(status))
    with pytest.raises(ModelUnavailable) as failure:
        model.GeminiModel("fixture-key", "gemini-fixture").generate("", {}, {})
    assert failure.value.upstream_status == status
    assert len(calls) == 1 and waits == []


def test_retrying_a_chat_request_commits_one_turn_and_one_memory(monkeypatch, tmp_path):
    message = "나 SQLD 취득했어."
    calls, waits = install_transport(
        monkeypatch,
        candidate({"updates": [update("certification", "add", "SQLD", message)]}),
        http_error(), http_error(), candidate({"answer": "취득했다고 알려주신 내용을 기억할게요."}),
    )
    assistant = make_assistant(tmp_path, model.GeminiModel("fixture-key", "gemini-fixture"))
    request = ChatRequest(message=message, request_id="fixture-turn")
    first = assistant.chat("alice", request)
    replayed = assistant.chat("alice", request)

    state = assistant.store.get_state("alice")
    assert first == replayed and first.memory_updated
    assert state.revision == 1 and [fact.value for fact in state.memory] == ["SQLD"]
    [turn] = state.conversations["default"].turns
    assert turn.request_id == "fixture-turn"
    assert len(calls) == 4 and waits == [1, 2]
    assert all(request.data == calls[1].data for request in calls[1:])


def test_failed_generation_after_last_retry_does_not_commit_the_turn(monkeypatch, tmp_path):
    message = "나 SQLD 취득했어."
    calls, waits = install_transport(
        monkeypatch,
        candidate({"updates": [update("certification", "add", "SQLD", message)]}),
        http_error(), http_error(), http_error(),
    )
    assistant = make_assistant(tmp_path, model.GeminiModel("fixture-key", "gemini-fixture"))
    with pytest.raises(ModelServiceUnavailable) as failure:
        assistant.chat("alice", ChatRequest(message=message))

    assert failure.value.upstream_status == 503 and failure.value.retries_taken == 2
    assert assistant.store.get_state("alice").revision == 0
    assert not assistant.memory("alice")
    assert not assistant.store.get_state("alice").conversations
    assert len(calls) == 4 and waits == [1, 2]


def test_probing_plain_text_and_stored_memory_use_distinct_payloads(monkeypatch, capsys):
    plain = response({"candidates": [{"content": {"parts": [{"text": "OK"}]}}]})
    calls, waits = install_transport(monkeypatch, plain, candidate({"answer": "말씀하신 자격증은 SQLD예요."}))

    assert live_check.run_live("fixture-key", "gemini-fixture", scope="probe") == 0
    assert live_check.run_live("fixture-key", "gemini-fixture", scope="recall") == 0

    plain_request, recall_request = [json.loads(request.data) for request in calls]
    assert "systemInstruction" not in plain_request
    assert "responseSchema" not in plain_request["generationConfig"]
    assert "systemInstruction" in recall_request
    assert "responseSchema" in recall_request["generationConfig"]
    facts = json.loads(recall_request["contents"][0]["parts"][0]["text"])["facts"]
    assert any(fact["value"] == "SQLD" and fact["source"] == "user_claim" for fact in facts)
    assert len(calls) == 2 and waits == []
    output = capsys.readouterr().out
    assert "짧은 일반 텍스트 생성" in output and "저장된 사용자 정보로 새 대화 답변" in output
    assert "SQLD" not in output and "fixture-key" not in output


def test_repeated_503_fetches_one_metadata_page_within_the_probe_budget(monkeypatch, capsys):
    alternatives = response({"models": [
        {"name": "models/gemini-fixture", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-3.1-flash-lite", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-3.1-flash-image", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-no-generation", "supportedGenerationMethods": ["countTokens"]},
        {"name": "models/untrusted model name", "supportedGenerationMethods": ["generateContent"]},
    ], "nextPageToken": "private page cursor"})
    calls, waits = install_transport(monkeypatch, http_error(), http_error(), http_error(), alternatives)

    assert live_check.run_live("fixture-key", "gemini-fixture", scope="probe") == 1

    assert [request.method for request in calls] == ["POST", "POST", "POST", "GET"]
    assert calls[-1].data is None and "/models?" in calls[-1].full_url
    assert all("/models/gemini-fixture:generateContent" in request.full_url for request in calls[:3])
    assert waits == [1, 2]
    output = capsys.readouterr().out
    assert "대체 후보 · gemini-3.1-flash-lite" in output
    assert "Gemini 요청 시도 4회 / 상한 4회" in output
    assert "재시도 2회, 메타데이터 1회" in output
    assert "private page cursor" not in output and "private upstream details" not in output


def test_full_run_stops_at_eight_requests_including_a_retry(monkeypatch, capsys):
    calls, waits = install_transport(
        monkeypatch,
        candidate({"updates": [update("certification", "add", "SQLD", "나 SQLD 자격증을 취득했어.")]}),
        candidate({"answer": "기억해 둘게요."}),
        http_error(),
        candidate({"answer": "SQLD 자격증이에요."}),
        candidate({"answer": "별빛노트"}),
        candidate({"answer": "별빛노트"}),
        candidate({"answer": "데이터 분석의 선수학습은 Python 기초예요."}),
        candidate({"preparationIds": ["documents"]}),
    )

    assert live_check.run_live("fixture-key", "gemini-fixture") == 1

    assert len(calls) == 8 and waits == [1]
    output = capsys.readouterr().out
    assert "Gemini 요청 상한 8회에 도달" in output
    assert "Gemini 요청 시도 8회 / 상한 8회" in output
    assert "재시도 1회, 메타데이터 0회" in output


def test_candidate_lookup_never_bypasses_the_memory_mode_budget(monkeypatch, capsys):
    calls, waits = install_transport(monkeypatch, http_error(), http_error())
    assert live_check.run_live("fixture-key", "gemini-fixture", memory_only=True, retries=1) == 1

    assert [request.method for request in calls] == ["POST", "POST"] and waits == [1]
    output = capsys.readouterr().out
    assert "대체 모델 조회를 생략" in output
    assert "Gemini 요청 시도 2회 / 상한 2회" in output


def test_model_listing_has_an_independent_one_request_limit(monkeypatch, capsys):
    calls, waits = install_transport(monkeypatch, http_error())
    assert live_check.run_model_check("fixture-key", "gemini-fixture", list_models=True) == 1
    assert [request.method for request in calls] == ["GET"] and waits == []
    assert "models.list / Gemini HTTP 503" in capsys.readouterr().out


def test_preflight_shows_hard_limits_without_requests(monkeypatch, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-key")
    calls, waits = install_transport(monkeypatch)

    assert live_check.main([]) == 0
    assert live_check.main(["--probe"]) == 0
    assert live_check.main(["--recall-only", "--retries", "0"]) == 0

    output = capsys.readouterr().out
    assert all(f"총 요청 상한 {limit}회" in output for limit in (8, 4, 1))
    assert "fixture-key" not in output
    assert calls == [] and waits == []


_STARTUP_BODY = {
    "message": "독립서점의 재고를 예측하는 웹 서비스를 만들고 있어요.",
    "context": {"page": "onboarding"}, "mode": "startup_intake", "requestId": "fixture-startup",
}
_STARTUP_IDEA = "재고를 예측하는 웹 서비스"


def test_startup_schema_rejection_is_logged_safely_and_same_request_can_succeed(monkeypatch, tmp_path, caplog):
    rejected = HTTPError("https://example.invalid", 400, "private HTTP reason", {}, response({"error": {
        "status": "INVALID_ARGUMENT",
        "message": "* GenerateContentRequest.generation_config.response_schema.properties[action].enum[0]: "
                   "cannot be empty (private person and prompt)",
        "details": [{"fieldViolations": [
            {"field": "generation_config.response_schema.additionalProperties",
             "description": 'Unknown name "additionalProperties" (private raw description)'},
            {"field": "generationConfig.responseSchema.properties[private_person_field]",
             "description": 'Unknown name "private_property"'},
        ]}],
    }}))
    calls, waits = install_transport(monkeypatch, rejected, candidate({"idea": _STARTUP_IDEA}))
    service = make_assistant(tmp_path, model.GeminiModel("fixture-secret", "gemini-3.1-flash-lite"))
    with client_for(service) as http, caplog.at_level(logging.INFO, logger=model.__name__):
        http.cookies.set("cuk_session", "alice-session")
        failure = http.post("/api/assistant/chat", json=_STARTUP_BODY, headers={"X-Request-ID": "private incoming ID"})
        assert failure.status_code == 502 and failure.json()["detail"]["code"] == "model_schema_rejected"
        assert not service.store.get_state("alice").conversations and service.store.get_state("alice").startup_plan is None
        success = http.post("/api/assistant/chat", json=_STARTUP_BODY)
        assert success.status_code == 200 and success.json()["startupPlanUpdated"]
        assert "누가 어떤 상황" in success.json()["answer"]
        assert http.post("/api/assistant/chat", json=_STARTUP_BODY).json() == success.json()
        assert service.store.get_state("alice").revision == 1
    assert len(calls) == 2 and not waits
    schema = json.loads(calls[0].data)["generationConfig"]["responseSchema"]
    assert schema["type"] == "OBJECT" and "additionalProperties" not in schema and "required" not in schema
    assert schema["properties"]["idea"] == {"type": "STRING"}
    assert schema["properties"]["action"]["enum"] and all(schema["properties"]["action"]["enum"])
    assert f'request_id={failure.headers["x-request-id"]} model=gemini-3.1-flash-lite stage=startup_fields' in caplog.text
    assert "upstream_status=400 reason=INVALID_ARGUMENT" in caplog.text
    assert "schema_path=generationConfig.responseSchema.properties.action.enum[0] schema_issue=empty_value" in caplog.text
    assert "schema_issue=unsupported_attribute unsupported_attribute=additionalProperties" in caplog.text
    assert "phase=candidate_json parsed=true" in caplog.text and "phase=schema_validation valid=true" in caplog.text
    assert "stage=chat elapsed_ms=" in caplog.text
    for private in ("private HTTP reason", "private person and prompt", "fixture-secret", "private incoming ID",
                    "private raw description", "private_person_field", "private_property",
                    _STARTUP_BODY["message"], "학생이 이번 답변"):
        assert private not in caplog.text + failure.text


@pytest.mark.parametrize("fields", [
    {"idea": None}, {"idea": "x" * 241}, {"unknown": "value"}, {"action": "unknown"}, {"action": ""},
    {"customer": "언급하지 않은 고객"},
])
def test_invalid_startup_schema_does_not_save_and_manual_entry_survives_generation_failure(monkeypatch, tmp_path, fields):
    # main과 합친 뒤: 저장할 때 맞춤 노드 생성(startup_generation)이 모델을 한 번 더 부른다.
    # 그 호출이 쓸 수 없는 답을 내도 직접 입력한 내용은 저장돼야 한다.
    calls, waits = install_transport(monkeypatch, candidate(fields), candidate({"nodes": []}))
    service = make_assistant(tmp_path, model.GeminiModel("fixture-key", "gemini-fixture"))
    with client_for(service) as http:
        http.cookies.set("cuk_session", "alice-session")
        failed = http.post("/api/assistant/chat", json=_STARTUP_BODY)
        assert failed.status_code == 502 and failed.json()["detail"]["code"] == "model_invalid_schema"
        assert http.get("/api/assistant/startup-plan").json()["plan"] is None
        saved = http.patch("/api/assistant/startup-plan", json={
            "revision": 0, "fields": {"idea": "재고 예측 서비스", "customer": "서점 운영자"},
        })
        assert saved.status_code == 200 and saved.json()["plan"]["idea"] == "재고 예측 서비스"
        assert saved.json()["plan"]["generation_status"] == "fallback"
    assert len(calls) == 2 and not waits and not service.store.get_state("alice").conversations


def test_simultaneous_startup_replay_shares_one_generation_and_commit(monkeypatch, tmp_path):
    generating, replay_waiting = Event(), Event()
    calls = []

    class ObservedFuture(Future):
        def result(self, timeout=None):
            replay_waiting.set()
            return super().result(timeout)

    def fetch(request, timeout):
        calls.append(request)
        generating.set()
        assert replay_waiting.wait(5)
        return candidate({"idea": _STARTUP_IDEA})

    monkeypatch.setattr(router, "Future", ObservedFuture)
    monkeypatch.setattr(model, "urlopen", fetch)
    service = make_assistant(tmp_path, model.GeminiModel("fixture-key", "gemini-fixture"))
    with client_for(service) as http, ThreadPoolExecutor(max_workers=2) as workers:
        http.cookies.set("cuk_session", "alice-session")
        first = workers.submit(http.post, "/api/assistant/chat", json=_STARTUP_BODY)
        assert generating.wait(5)
        duplicate = workers.submit(http.post, "/api/assistant/chat", json=_STARTUP_BODY)
        assert first.result(timeout=10).json() == duplicate.result(timeout=10).json()
    state = service.store.get_state("alice")
    assert len(calls) == 1 and state.revision == 1 and len(state.conversations["default"].turns) == 1


def test_startup_intake_stores_grounded_fields_and_keeps_team_facts_on_correction(monkeypatch, tmp_path):
    from .startup_plan import FACT_FIELDS

    supplied = {
        "idea": "재고 예측 서비스", "customer": "독립서점 점주", "artifacts": "작동하는 시제품",
        "goal": "다음 주에 고객에게 시연", "action": "demo", "problem": "재고 부족",
        "format": "웹 서비스", "differentiator": "매일 자동으로 예측", "strengths": "데이터 분석",
        "gaps": "디자인 역량", "support": "사용성 평가 지원",
    }
    calls, waits = install_transport(
        monkeypatch, candidate(supplied),
        candidate({"idea": "매출 리포트", "customer": "", "support": "언급하지 않은 자금 지원", "action": "launch"}),
    )
    service = make_assistant(tmp_path, model.GeminiModel("fixture-key", "gemini-fixture"))
    first = {
        **_STARTUP_BODY, "message": (
            "재고 예측 서비스를 만들고 있어요. 대상은 독립서점 점주예요. 작동하는 시제품이 있어요. "
            "다음 주에 고객에게 시연하는 게 목표예요. 재고 부족 문제를 해결하는 웹 서비스예요. "
            "매일 자동으로 예측하는 게 차별점이에요. 데이터 분석을 할 수 있고 디자인 역량이 부족해요. "
            "사용성 평가 지원이 필요해요."
        ),
    }
    correction = {
        **_STARTUP_BODY, "message": "아이템은 재고 예측 서비스가 아니라 매출 리포트예요.",
        "requestId": "fixture-correction",
    }
    with client_for(service) as http:
        http.cookies.set("cuk_session", "alice-session")
        first_response = http.post("/api/assistant/chat", json=first)
        assert first_response.status_code == 200
        original = http.get("/api/assistant/startup-plan").json()["plan"]
        assert {key: original[key] for key in supplied} == supplied
        corrected_response = http.post("/api/assistant/chat", json=correction)
        assert corrected_response.status_code == 200
        latest = http.get("/api/assistant/startup-plan").json()["plan"]
        assert {key: latest[key] for key in supplied} == {**supplied, "idea": "매출 리포트"}
        assert latest["project_id"] == original["project_id"] and latest["nodes"]
    schema = json.loads(calls[0].data)["generationConfig"]["responseSchema"]
    assert set(schema["properties"]) == {*FACT_FIELDS, "evidence"}
    assert all(set(schema["properties"][key]) <= {"type", "enum"} and schema["properties"][key]["type"] == "STRING"
               for key in FACT_FIELDS)
    assert schema["properties"]["evidence"] == {
        "type": "OBJECT", "properties": {key: {"type": "STRING"} for key in FACT_FIELDS if key != "action"},
    }
    assert len(calls) == 2 and not waits


def test_startup_evidence_excludes_questions_and_retracted_ideas(monkeypatch, tmp_path):
    calls, _ = install_transport(monkeypatch, candidate({"idea": "재고 예측 서비스", "customer": "고등학생"}))
    service = make_assistant(tmp_path, model.GeminiModel("fixture-key", "gemini-fixture"))
    request = {
        **_STARTUP_BODY, "message": (
            "재고 예측 서비스가 아니라 예약 관리 앱을 만들고 있어요. 고객이 고등학생이면 어떨까요?"
        ),
    }
    with client_for(service) as http:
        http.cookies.set("cuk_session", "alice-session")
        result = http.post("/api/assistant/chat", json=request)
        assert result.status_code == 502 and result.json()["detail"]["code"] == "model_invalid_schema"
    state = service.store.get_state("alice")
    assert len(calls) == 1 and state.startup_plan is None and not state.conversations


def test_memory_read_timeout_reserves_time_for_consultation(monkeypatch, tmp_path, caplog):
    class SlowBody:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, size):
            raise TimeoutError("private timeout detail")

    replies = iter([SlowBody(), candidate({"answer": "정보를 저장했어요. 작은 데이터셋으로 실습해 보세요."})])
    timeouts = []

    def fetch(request, timeout):
        timeouts.append(timeout)
        return next(replies)

    monkeypatch.setattr(model, "urlopen", fetch)
    client = model.GeminiModel("fixture-key", "gemini-fixture", timeout=30, request_budget=90, memory_budget=12)
    service = make_assistant(tmp_path, client)
    with caplog.at_level(logging.INFO, logger=model.__name__):
        reply = service.chat("alice", ChatRequest(message="나 SQLD 자격증을 취득했어."))
    assert 0 < timeouts[0] <= 12 and timeouts[1:] == [model.INTERACTIVE_TIMEOUT]
    assert "작은 데이터셋" in reply.answer and "저장할 수 없었어요" in reply.answer
    assert "저장했어요" not in reply.answer and not reply.memory_updated and service.memory("alice") == []
    assert "stage=memory phase=upstream_read" in caplog.text and "reason=socket_timeout" in caplog.text
    assert "private timeout detail" not in caplog.text


def test_unavailable_memory_is_not_automatically_retried(monkeypatch, tmp_path):
    calls, waits = install_transport(monkeypatch, http_error(), candidate({"answer": "실습부터 시작해 보세요."}))
    client = model.GeminiModel("fixture-key", "gemini-fixture", timeout=30, request_budget=90, memory_budget=12)
    service = make_assistant(tmp_path, client)
    result = service.chat("alice", ChatRequest(message="나 SQLD 자격증을 취득했어."))
    assert not result.memory_updated and "실습부터" in result.answer
    assert len(calls) == 2 and waits == []


def test_invalid_combined_json_falls_back_to_consultation_without_memory(monkeypatch, tmp_path):
    malformed = response({"candidates": [{"content": {"parts": [{"text": "{bad json"}]}}]})
    calls, waits = install_transport(monkeypatch, malformed, candidate({"answer": "두 직무의 업무 범위를 비교해 보세요."}))
    service = make_assistant(tmp_path, model.GeminiModel("fixture-key", "gemini-fixture"))
    request = ChatRequest(message="나 SQLD 자격증을 취득했어. 데이터 분석가와 데이터 엔지니어를 비교해 줘.",
                          request_id="comparison")
    result = service.chat("alice", request)
    assert not result.memory_updated and "업무 범위" in result.answer
    assert not service.memory("alice") and service.store.get_state("alice").revision == 1
    schemas = [json.loads(call.data)["generationConfig"]["responseSchema"]["properties"] for call in calls]
    assert [set(fields) for fields in schemas] == [{"answer", "updates"}, {"answer"}]
    assert not waits


@pytest.mark.parametrize(("scope", "reply", "expected_schema_key"), [
    ("minimal_json", {"answer": "OK"}, "answer"),
    ("memory_schema", {"updates": [update("certification", "add", "SQLD", "나 SQLD 자격증을 취득했어.")]}, "updates"),
    ("startup_schema", {"idea": _STARTUP_IDEA}, "idea"),
    ("startup_onboarding", {"idea": _STARTUP_IDEA}, "idea"),
])
def test_each_isolated_diagnostic_plans_and_sends_one_request(monkeypatch, capsys, scope, reply, expected_schema_key):
    calls, waits = install_transport(monkeypatch, candidate(reply))
    assert live_check.main(["--" + scope.replace("_", "-"), "--retries", "0"]) == 0
    assert not calls and "총 요청 상한 1회" in capsys.readouterr().out
    assert live_check.run_live("fixture-key", "gemini-3.1-flash-lite", scope=scope, retries=0) == 0
    [request] = calls
    schema = json.loads(request.data)["generationConfig"]["responseSchema"]
    assert expected_schema_key in schema["properties"] and not waits
    assert "Gemini 요청 시도 1회 / 상한 1회" in capsys.readouterr().out


def test_stalled_response_is_resent_once_without_waiting(monkeypatch):
    calls, waits = install_transport(monkeypatch, TimeoutError("stalled"), candidate({"answer": "모의 답변"}))
    client = model.GeminiModel("fixture-key", "gemini-fixture", timeout=30, request_budget=90)
    assert client.generate("fixture instruction", {}, {}) == {"answer": "모의 답변"}
    assert len(calls) == 2 and not waits


def test_two_stalled_responses_end_as_a_timeout_and_slow_stages_keep_the_long_limit(monkeypatch):
    limits = []

    def fetch(request, timeout):
        limits.append(timeout)
        raise TimeoutError("stalled")

    monkeypatch.setattr(model, "urlopen", fetch)
    client = model.GeminiModel("fixture-key", "gemini-fixture", timeout=30, request_budget=90)
    with pytest.raises(model.ModelTimeout):
        client.generate("fixture instruction", {}, {})
    assert limits == [model.INTERACTIVE_TIMEOUT] * 2
    limits.clear()
    with pytest.raises(model.ModelTimeout):
        model.generate_for(client, "startup_nodes", "fixture instruction", {}, {})
    assert limits == [30, 30]
