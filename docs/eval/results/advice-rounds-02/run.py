"""Replay a frozen synthetic conversation on a disposable authenticated HTTP server.

Run from the repository root with api/.venv/Scripts/python.exe -B <this file>.
init freezes the original employment prompt. run PHASE VERSION CASE... reuses
completed results. Append @2 etc. for an explicitly budgeted retry or repeat.
"""

import hashlib
import importlib.util
import json
import os
import runpy
import socket
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

import httpx
import uvicorn
from dotenv import dotenv_values
from filelock import FileLock

OUT = Path(__file__).resolve().parent
API = OUT.parents[3] / "api"
sys.path.insert(0, str(API))
from app.assistant.model import _STAGE
from eval.assistant_budget import BudgetStopped, Ledger
from eval.assistant_quality import EvaluationGemini, _write_report
from eval.assistant_web import _account

MODEL = "gemini-3.1-flash-lite"
NOW = datetime(2026, 11, 30, 1, tzinfo=timezone.utc)


def read(path):
    return json.loads((OUT / path).read_text(encoding="utf-8-sig"))


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def seed(case):
    from app.assistant.contracts import ChatResult, Conversation, Screen, Turn, UserState
    from app.assistant.history import append_turn
    from app.assistant.startup_plan import StartupPlan, update_plan

    conversation = Conversation()
    for i, (scope, q, a) in enumerate(case["history"]):
        append_turn(
            conversation,
            Turn(
                consultation_scope=scope,
                timestamp=NOW + timedelta(minutes=i),
                message=q,
                result=ChatResult(answer=a, conversation_id="main"),
                context=Screen(page={"startup": "onboarding", "skill": "tree"}.get(scope, "home")),
            ),
        )
    plan = StartupPlan(**case["plan"]) if case.get("plan") else None
    if plan and case.get("mode") == "startup_intake":
        plan = update_plan(StartupPlan(), case["plan"])
    return UserState(
        conversations={"main": conversation},
        startup_plan=plan,
    )


def run(phase, version, names):
    from app.assistant import service, startup_plan

    versions = read("versions.json")
    v = versions[version]
    service.CONSULTATION = v.get("consultation", versions["original"].get("consultation", service.CONSULTATION))
    if "quest" in v:
        startup_plan._QUEST_INSTRUCTION = v["quest"]
    if v.get("fresh_quest"):
        previous_design = startup_plan.design_quests

        def design(model, message, plan, context):
            if not (plan.opportunity or plan.application or any(n.active and n.action == "personal" for n in plan.nodes)):
                context = {k: value for k, value in context.items() if k != "nextQuest"}
            return previous_design(model, message, plan, context)

        startup_plan.design_quests = design
    service.EMPLOYMENT_CONSULTATION = v["employment"]
    if not v.get("project_choice"):
        service.continues_project_choice = lambda message, screen, previous: False
    elif v["project_choice"] is True:
        service.continues_project_choice = runpy.run_path(str(OUT / "project_choice_v1.py"))["continues_project_choice"]
    snapshot_name = "original_consultation.py" if v.get("history", "original") == "original" else "candidate_consultation.py"
    spec = importlib.util.spec_from_file_location("app.assistant._experiment_scope", OUT / snapshot_name)
    snapshot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(snapshot)
    service.scoped_history = snapshot.scoped_history
    cases = read("sealed.json" if phase == "final" else "development.json")
    if phase == "final":
        for filename, field in [
            ("sealed.json", "sha256"), ("extra-sealed.json", "extra_sha256"),
            ("startup-sealed.json", "startup_sha256"),
            ("quest-sealed.json", "quest_sha256"),
        ]:
            assert (
                hashlib.sha256((OUT / filename).read_bytes()).hexdigest() == read("sealed-hash.json")[field]
            )
        cases.update(read("extra-sealed.json"))
        cases.update(read("startup-sealed.json"))
        cases.update(read("quest-sealed.json"))
    ledger = Ledger(OUT / "ledger.json", phase, split_phases=True)
    settings = dotenv_values(API / ".env", interpolate=False)
    assert (settings.get("GEMINI_CONSULTATION_MODEL") or settings["GEMINI_MODEL"]) == MODEL

    class TracedModel(EvaluationGemini):
        def _reserve(self, operation, retry):
            if phase == "final" and sum(a["phase"] == "final" for a in read("ledger.json")["attempts"]) >= 16:
                raise BudgetStopped("최종 비교 16회 상한")
            return super()._reserve(operation, retry)

        def _generate(self, body):
            item = {
                "stage": _STAGE.get(),
                "system": body["systemInstruction"]["parts"][0]["text"],
                "data": json.loads(body["contents"][0]["parts"][0]["text"]),
                "config": body["generationConfig"],
            }
            calls.append(item)
            try:
                payload, status = super()._generate(body)
                item.update(
                    status=status,
                    model=payload.get("modelVersion"),
                    usage=payload.get("usageMetadata"),
                    parts=payload.get("candidates", [{}])[0].get("content", {}).get("parts", []),
                )
                return payload, status
            finally:
                _write_report(path, record)

    with TemporaryDirectory(prefix="cuk-round-pair-") as folder:
        root = Path(folder)
        os.environ.update(
            DATABASE_URL=f"sqlite:///{(root/'accounts.db').as_posix()}",
            CAREER_DATABASE_URL=f"sqlite:///{(root/'career.db').as_posix()}",
            STARTUP_DB_PATH=str(root / "startup.db"),
            GEMINI_API_KEY="",
            KSTARTUP_API_KEY="",
            WORK24_API_KEY="",
            COOKIE_SECURE="0",
            ADMIN_IDS="",
        )
        from app.main import app, assistant_service, engine
        from app.career_db import career_engine

        assistant_service.model = assistant_service.documents.model = TracedModel(
            settings["GEMINI_API_KEY"], MODEL, ledger=ledger
        )
        assistant_service.clock = lambda: NOW + timedelta(hours=1)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="error"))
            thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                while not server.started and thread.is_alive():
                    time.sleep(0.02)
                for name in names:
                    case = cases[name.split("@")[0]]
                    path = OUT / f"{phase}-{version}-{name}.json"
                    if path.exists():
                        print("skip saved", name, flush=True)
                        continue
                    if ledger.summary()["halted"]:
                        print("circuit open", flush=True)
                        break
                    calls = []
                    state = seed(case)
                    with httpx.Client(
                        base_url=f"http://127.0.0.1:{sock.getsockname()[1]}", trust_env=False, timeout=100
                    ) as c:
                        credentials, _ = _account(
                            c, startup=case["profile"]["careerInterest"] == "startup", profile_override=case["profile"]
                        )
                        assistant_service.store.save_state(credentials["id"], state)
                        screen = case.get("screen", {"page": "home"}).copy()
                        retrieval = {"query": "", "postingIds": [], "scope": "suggested"}
                        if screen.get("programId") or screen.get("skillId"):
                            key = "program" if screen.get("programId") else "skill"
                            observed = read("ui-" + v["ui"] + ".json")[key]["request"]
                            assert observed["context"]["jobId"] == screen["jobId"]
                            screen = observed["context"]
                            retrieval = observed["retrieval"]
                        req = {
                            "message": case["question"],
                            "context": screen,
                            "conversationId": "main",
                            "requestId": "sample",
                            "retrieval": retrieval,
                        }
                        if case.get("mode") == "startup_intake":
                            req.pop("retrieval")
                            req["mode"] = "startup_intake"
                        record = {
                            "case": name,
                            "version": version,
                            "phase": phase,
                            "model": MODEL,
                            "state": digest([case["profile"], state.model_dump(mode="json")]),
                            "request": req,
                            "before": ledger.summary()["total"],
                            "calls": calls,
                        }
                        _write_report(path, record)
                        res = c.post("/api/assistant/chat", json=req)
                        body = res.json()
                        if res.is_success and any(call["stage"] == "startup_quests" for call in calls):
                            saved = assistant_service.store.get_state(credentials["id"]).startup_plan
                            record["saved_nodes"] = [node.model_dump(mode="json") for node in saved.nodes]
                        record.update(
                            status=res.status_code,
                            answer=body.get("answer"),
                            error=body.get("detail"),
                            after=ledger.summary()["total"],
                        )
                        _write_report(path, record)
                        print(name, res.status_code, record["after"], flush=True)
            finally:
                server.should_exit = True
                thread.join()
                engine.dispose()
                career_engine.dispose()


if __name__ == "__main__":
    command = sys.argv[1]
    with FileLock(str(OUT / "session.lock"), timeout=5):
        if command == "init":
            from app.assistant.prompts import EMPLOYMENT_CONSULTATION

            Ledger(OUT / "ledger.json", "development").initialize(80, 16)
            _write_report(
                OUT / "versions.json", {"original": {"employment": EMPLOYMENT_CONSULTATION, "ui": "original"}}
            )
            _write_report(
                OUT / "sealed-hash.json",
                {"sha256": hashlib.sha256((OUT / "sealed.json").read_bytes()).hexdigest()},
            )
        elif command == "run":
            run(sys.argv[2], sys.argv[3], sys.argv[4:])
        elif command == "recover":
            from app.assistant.prompts import ANSWER_SCHEMA
            from app.assistant.errors import AssistantError

            l = Ledger(OUT / "ledger.json", "development", split_phases=True)
            if l.summary()["recovery_available"]:
                key = dotenv_values(API / ".env", interpolate=False)["GEMINI_API_KEY"]
                try:
                    EvaluationGemini(key, MODEL, ledger=l, recovery=True).generate(
                        "Return exactly OK in the answer field.", {}, ANSWER_SCHEMA
                    )
                except AssistantError as e:
                    print(e.code)
            print(l.summary())
