"""Regression checks for interrupted evaluation and evidence-backed reviews."""
import json
from copy import deepcopy
from urllib.error import URLError

import pytest

from app.assistant import model, startup_plan
from eval import assistant_evaluator, assistant_quality, assistant_review, assistant_web
from eval.assistant_budget import Ledger


def _review_fixture(mode="gemini", *, complete=True):
    quote = "이번 주에는 작은 예제를 하나 끝내세요."
    review = {"criteria": {name: {"score": limit, "turn": 1, "quote": quote}
                           for name, limit in assistant_review.WEIGHTS.items()},
              "critical_errors": []}
    return {"source_mode": mode, "scenarios": [
        {"scenario": "fixture", "responses": [
            {"label": "1", "complete": complete, "turns": [{"message": "첫 실습을 골라 주세요.",
                                                           "answer": quote, "available": True}],
             "repeats": {"answers": 0, "questions": 0, "quests": 0}, "review": review},
        ]},
    ]}


@pytest.mark.parametrize(("mode", "complete", "result"), [
    ("mock", True, "not_evaluated"), ("gemini", False, "not_evaluated"), ("gemini", True, "met"),
])
def test_reviews_keep_fixture_and_interrupted_scores_out_of_quality_target(mode, complete, result):
    summary = assistant_review.summarize(_review_fixture(mode, complete=complete))["versions"]["1"]
    assert summary["review_target_for_included_cases"] == result
    assert summary["average"] == (100 if complete else None)
    assert summary["reviewed_partial"] == int(not complete)


def test_evidence_quote_must_come_from_the_selected_available_answer():
    pack = _review_fixture()
    response = pack["scenarios"][0]["responses"][0]
    response["review"]["criteria"]["intent"]["quote"] = "이 상담에 없는 근거입니다."
    with pytest.raises(ValueError, match="intent"):
        assistant_review.summarize(pack)
    response["turns"][0]["available"] = False
    with pytest.raises(ValueError, match="intent"):
        assistant_review.summarize(pack)


def test_separate_reviewer_receives_anonymous_evidence_and_preserves_quotes(tmp_path):
    pack = _review_fixture()
    case = pack["scenarios"][0]
    first = case["responses"][0]
    review = first.pop("review")
    second = {**deepcopy(first), "label": "2"}
    case["responses"].append(second)
    pack["development_note"] = "candidate version should never be in the reviewer payload"
    contexts = {"fixture": {"student": [["grade", "2"]], "turns": [{"check": {"has": ["draft"]}}]}}

    class Reviewer:
        def generate(self, instruction, data, schema):
            assert [answer["label"] for answer in data["responses"]] == ["1", "2"]
            assert data["initial_context"] == {"student": [["grade", "2"]]}
            assert "development_note" not in data
            assert data["responses"][0]["turns"][0]["answerSentences"] == [first["turns"][0]["answer"]]
            return {"reviews": [
                {"label": label, "criteria": {key: {"score": entry["score"], "turn": 1, "sentence": 1}
                                             for key, entry in review["criteria"].items()},
                 "critical_errors": [], "notes": "답변을 기준으로 평가했어요."}
                for label in ("1", "2")
            ]}

    path = tmp_path / "reviewed.json"
    assert assistant_evaluator.score(Reviewer(), pack, contexts, path) == 0
    result = json.loads(path.read_text(encoding="utf-8"))
    assert result["review_errors"] == {}
    assert assistant_review.summarize(result, {"fixture": {"1": "A", "2": "B"}})["versions"]["A"]["average"] == 100


def test_critical_claim_and_observed_repetition_prevent_target_despite_full_score():
    pack = _review_fixture()
    response = pack["scenarios"][0]["responses"][0]
    summary = assistant_review.summarize(pack)["versions"]["1"]
    assert summary["review_target_for_included_cases"] == "met"
    response["review"]["critical_errors"].append("등록되지 않은 노드를 공식 그래프로 설명함")
    assert assistant_review.summarize(pack)["versions"]["1"]["review_target_for_included_cases"] == "not_met"
    response["review"]["critical_errors"].clear()
    response["repeats"]["questions"] = 1
    assert assistant_review.summarize(pack)["versions"]["1"]["review_target_for_included_cases"] == "not_met"


def test_blind_scores_use_case_specific_version_mapping():
    pack = _review_fixture()
    first = pack["scenarios"][0]
    second = {**deepcopy(first), "scenario": "different"}
    for case in (first, second):
        alternate = {**deepcopy(case["responses"][0]), "label": "2"}
        alternate["review"]["criteria"]["intent"]["score"] = 5
        case["responses"].append(alternate)
    pack["scenarios"].append(second)
    with pytest.raises(ValueError, match="대응표"):
        assistant_review.summarize(pack)
    summary = assistant_review.summarize(pack, {"fixture": {"1": "A", "2": "B"},
                                                "different": {"1": "B", "2": "A"}})["versions"]
    assert summary["A"]["average"] == summary["B"]["average"] == 95


def test_analysis_handles_loopback_results_without_a_network_request(tmp_path, capsys):
    report = {"transport": "loopback-http", "mode": "mock", "scenario": "fixture", "status": "interrupted",
              "adaptive": True, "turns": [{"turn": 1, "message": "합성 입력", "answer": "합성 답변", "plan": None,
                                          "http_status": 200, "elapsed_ms": 15}], "checks": {}}
    source, review = tmp_path / "web.json", tmp_path / "review.json"
    source.write_text(json.dumps(report), encoding="utf-8")
    assert assistant_quality.main(["--analyze", str(source)]) == 0
    output = capsys.readouterr().out
    assert "적응형" in output and "HTTP 200" in output
    assert assistant_review.main(["prepare-web", str(source), "--output", str(review)]) == 0
    prepared = json.loads(review.read_text(encoding="utf-8"))
    response = prepared["scenarios"][0]["responses"][0]
    assert not response["complete"] and response["review"] is None


def test_checkpoint_rejects_different_server_instance(tmp_path):
    path = tmp_path / "web.json"
    checkpoint = {"status": "interrupted", "resumable": True, "run_id": "8" * 24,
                  "resume_identity": {"instance": "original"}}
    path.write_text(json.dumps(checkpoint), encoding="utf-8")
    assert assistant_web._load_checkpoint(path, {"instance": "original"}) == checkpoint
    with pytest.raises(ValueError, match="격리 서버"):
        assistant_web._load_checkpoint(path, {"instance": "fresh"})


def test_resume_replays_inflight_request_id_but_keeps_one_saved_turn(monkeypatch):
    secret = "synthetic-resume-secret-only"
    profile = {"grade": 2}
    case = {"id": "fixture", "turns": [{"message": "오늘부터 해 볼 과제를 알려 주세요."}]}
    storage, checkpoints = {}, []

    class Response:
        def __init__(self, body=None, status=200):
            self.body = body
            self.status_code = status
            self.is_success = status == 200
            self.headers = {}

        def json(self):
            return self.body

    class Client:
        active = None
        generated = 0
        crash = True

        def post(self, path, json=None):
            if path == "/api/auth/login":
                assert storage[json["id"]]["credentials"] == json
                self.active = json["id"]
            if path == "/api/auth/logout":
                self.active = None
            if path == "/api/assistant/chat":
                saved = storage[self.active]["saved"]
                if json["requestId"] not in saved:
                    self.generated += 1
                    saved[json["requestId"]] = {"answer": "작은 연습부터 끝내 보세요."}
                    if self.crash:
                        raise RuntimeError("client stopped just after the server saved the reply")
                return Response(saved[json["requestId"]])
            return Response()

        def get(self, path):
            if self.active is None:
                return Response(status=401)
            return Response({"state": {"profile": profile}})

    def account(client, *, startup, profile_override=None, credentials=None):
        credentials = credentials or {"id": "second-synthetic-account"}
        client.active = credentials["id"]
        storage[client.active] = {"credentials": credentials, "saved": {}}
        return credentials, profile

    def snapshot(client, path):
        return {"plan": None, "memory": [], "history": list(storage[client.active]["saved"].values())}

    monkeypatch.setattr(assistant_web, "_account", account)
    monkeypatch.setattr(assistant_web, "_snapshot", snapshot)
    monkeypatch.setattr(assistant_web, "_json", Response.json)
    checkpoint = lambda report: checkpoints.append(deepcopy(report))
    client = Client()
    with pytest.raises(RuntimeError):
        assistant_web.run_case(client, case, checkpoint=checkpoint, secret=secret)
    saved = checkpoints[-1]
    assert saved["pending"]["turn"] == 1 and saved["turns"] == []
    assert secret not in json.dumps(saved) and "credentials" not in saved
    client.crash = False
    assert assistant_web.run_case(client, case, checkpoint=checkpoint, secret=secret, saved=saved) == 0
    assert client.generated == 1 and checkpoints[-1]["turns"][0]["history_delta"] == 1
    assert "pending" not in checkpoints[-1]


def test_cli_round_skips_previously_attempted_case_on_resume(tmp_path, monkeypatch, capsys):
    original = assistant_quality._run_case
    visited = []

    def interrupt(case, *args, **kwargs):
        if visited:
            raise KeyboardInterrupt
        visited.append(case["id"])
        return original(case, *args, **kwargs)

    args = ["--group", "consultation", "--version", "v3.1", "--output", str(tmp_path / "round.json")]
    monkeypatch.setattr(assistant_quality, "_run_case", interrupt)
    assert assistant_quality.main(args) == 130
    monkeypatch.setattr(assistant_quality, "_run_case", original)
    assert assistant_quality.main([*args, "--resume"]) == 0
    report = json.loads((tmp_path / "round.json").read_text(encoding="utf-8"))
    assert visited == ["undecided"] and "SKIP undecided" in capsys.readouterr().out
    assert len(report["versions"]["v3.1"]["cases"]) == 5


def test_network_permission_stops_evaluation_without_a_second_request(tmp_path, monkeypatch):
    ledger = Ledger(tmp_path / "ledger.json", "development")
    ledger.initialize(6, 1)
    attempts = []

    def block(request, **kwargs):
        attempts.append(request.method)
        raise URLError(PermissionError("sensitive socket detail"))

    monkeypatch.setattr(model, "urlopen", block)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-recorded")
    output = tmp_path / "report.json"
    args = ["--case", "music-assistant", "--version", "v3.1", "--live",
            "--ledger", str(ledger.path), "--max-requests", "5", "--output", str(output)]
    assert assistant_quality.main(args) == 1
    raw = output.read_text(encoding="utf-8")
    report = json.loads(raw)
    first = report["versions"]["v3.1"]["cases"][0]["turns"][0]
    assert attempts == ["POST"] and report["http_attempts"] == 1
    assert first["failure_reason"] == "network_permission" and first["calls"][0]["upstream_status"] is None
    assert report["stop_reason"] == "network_permission" and ledger.summary()["provider_503"] == 0
    assert "sensitive socket detail" not in raw and "test-key-not-recorded" not in raw


@pytest.mark.parametrize(("idea", "feature", "strength"), [
    ("동네 수리 예약 서비스", "예약 시간표", "지역 행사 운영"),
    ("개인 예산 기록 도구", "지출 분류", "데이터 시각화"),
])
def test_intake_uses_newly_confirmed_preparation_to_narrow_first_test(idea, feature, strength):
    before = startup_plan.StartupPlan(idea=idea, format=feature)
    after = before.model_copy(update={"artifacts": "시제품은 아직 없어요", "strengths": strength})
    answer = startup_plan._intake_answer(after, before, [], "시제품은 아직 없어요", intake=True)
    assert feature in answer and strength in answer and "기대 결과" in answer and "?" not in answer
