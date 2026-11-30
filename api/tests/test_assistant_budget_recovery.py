"""Recovery uses one shared, persistent ticket and the development allowance."""
import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.assistant import model
from app.assistant.errors import ModelInvalidResponse
from app.assistant.live_check import RequestBudget
from app.assistant.prompts import ANSWER_SCHEMA
from app.assistant.test_gemini_diagnostics import candidate
from eval.assistant_budget import BASE_COOLDOWN, PROBE_LEASE, BudgetStopped, Ledger
from eval.assistant_quality import EvaluationGemini


def legacy_ledger(path, *, limit=10, reserve=3, status=503):
    previous = [{"phase": "development", "operation": "generateContent", "retry": 0,
                 "outcome": "completed", "status": status} for _ in range(2)]
    path.write_text(json.dumps({"limit": limit, "final_reserve": reserve, "attempts": previous,
                                "halted": True}), encoding="utf-8")
    os.utime(path, (1000, 1000))
    return previous


def test_legacy_recovery_preserves_attempts_and_resumes_only_after_probe(tmp_path):
    path = tmp_path / "budget.json"
    previous = legacy_ledger(path)
    now = 1000
    ledger = Ledger(path, "development", clock=lambda: now)
    assert ledger.summary()["circuit_state"] == "open"
    with pytest.raises(BudgetStopped):
        ledger.reserve("generateContent", 0, recovery=True)
    now += BASE_COOLDOWN
    probe = ledger.reserve("generateContent", 0, recovery=True)
    restarted = Ledger(path, "development", clock=lambda: now)
    assert restarted.summary()["circuit_state"] == "half-open"
    for recovery in (False, True):
        with pytest.raises(BudgetStopped):
            restarted.reserve("generateContent", 0, recovery=recovery)
    restarted.finish(probe, status=200)
    assert restarted.summary()["circuit_state"] == "closed"
    # The pre-recovery pair remains in the history but does not reopen the breaker.
    restarted.finish(restarted.reserve("generateContent", 0), status=503)
    assert not restarted.summary()["halted"]
    restarted.finish(restarted.reserve("generateContent", 0), status=503)
    assert restarted.summary()["halted"]
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["attempts"][:2] == previous and saved["attempts"][probe]["recovery"]
    assert restarted.summary()["remaining"] == 5


def test_split_budgets_charge_interleaved_attempts_only_to_their_phase(tmp_path):
    path = tmp_path / "split.json"
    dev = Ledger(path, "development", split_phases=True)
    final = Ledger(path, "final", split_phases=True)
    dev.initialize(4, 2)
    final.finish(final.reserve("generateContent", 0), error_code="model_timeout")
    final.reserve("generateContent", 1)
    assert dev.summary()["development_remaining"] == 2
    with pytest.raises(BudgetStopped):
        final.reserve("generateContent", 0)
    assert Ledger(path, "development").summary()["development_remaining"] == 0
    dev.reserve("generateContent", 0)
    dev.reserve("generateContent", 0)
    with pytest.raises(BudgetStopped):
        dev.reserve("generateContent", 0)


def test_interrupted_probe_is_charged_and_late_result_cannot_clear_circuit(tmp_path):
    path = tmp_path / "budget.json"
    legacy_ledger(path)
    now = 1000 + BASE_COOLDOWN
    ledger = Ledger(path, "development", clock=lambda: now)
    abandoned = ledger.reserve("generateContent", 0, recovery=True)
    now += PROBE_LEASE
    restarted = Ledger(path, "development", clock=lambda: now)
    assert restarted.summary()["pending"] == 0 and not restarted.summary()["recovery_available"]
    restarted.finish(abandoned, status=200)
    assert restarted.summary()["halted"] and restarted.summary()["total"] == 3
    now += BASE_COOLDOWN * 2
    probe = restarted.reserve("generateContent", 0, recovery=True)
    restarted.finish(probe, status=503)
    assert restarted.summary()["recovery_retry_at"] == now + BASE_COOLDOWN * 4


def test_concurrent_workers_share_the_single_probe_ticket(tmp_path):
    path = tmp_path / "budget.json"
    legacy_ledger(path)

    def reserve():
        ledger = Ledger(path, "development", clock=lambda: 5000)
        try:
            return ledger.reserve("generateContent", 0, recovery=True)
        except BudgetStopped:
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        tickets = list(workers.map(lambda _: reserve(), range(2)))
    assert tickets.count(2) == tickets.count(None) == 1
    assert Ledger(path, "development", clock=lambda: 5000).summary()["recovery_attempts"] == 1


@pytest.mark.parametrize(("limit", "status"), [(5, 503), (10, 403), (10, 429)])
def test_cannot_spend_final_reserve_or_probe_policy_block(tmp_path, limit, status):
    path = tmp_path / "budget.json"
    legacy_ledger(path, limit=limit, status=status)
    for phase in ("development", "final"):
        ledger = Ledger(path, phase, clock=lambda: 5000)
        assert not ledger.summary()["recovery_available"]
        with pytest.raises(BudgetStopped):
            ledger.reserve("generateContent", 0, recovery=True)
    assert ledger.summary()["total"] == 2


def test_http_success_with_wrong_probe_answer_reopens_and_counts_usage(tmp_path, monkeypatch):
    path = tmp_path / "budget.json"
    legacy_ledger(path)
    ledger = Ledger(path, "development", clock=lambda: 5000)
    monkeypatch.setattr(model, "urlopen", lambda *args, **kwargs: candidate({"answer": "잘못된 응답"}))
    upstream = EvaluationGemini("fixture-key", "gemini-fixture", ledger=ledger, budget=RequestBudget(1),
                                recovery=True)
    with pytest.raises(ModelInvalidResponse):
        upstream.generate("Return OK", {}, ANSWER_SCHEMA)
    assert ledger.summary()["halted"] and ledger.summary()["recovery_attempts"] == 1
    [probe] = json.loads(path.read_text(encoding="utf-8"))["attempts"][2:]
    assert probe["status"] == 200 and probe["error_reason"] == "recovery_answer"

    later = Ledger(path, "development", clock=lambda: 5200)
    monkeypatch.setattr(model, "urlopen", lambda *args, **kwargs: candidate({"answer": "OK"}))
    upstream = EvaluationGemini("fixture-key", "gemini-fixture", ledger=later, budget=RequestBudget(1),
                                recovery=True)
    assert upstream.generate("Return OK", {}, ANSWER_SCHEMA) == {"answer": "OK"}
    assert later.summary()["circuit_state"] == "closed"
