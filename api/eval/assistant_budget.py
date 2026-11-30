"""Shared, persistent allowance for explicitly approved Gemini evaluation runs."""
import argparse
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import time

from filelock import FileLock

from app.assistant.errors import AssistantError

BASE_COOLDOWN = 60
MAX_COOLDOWN = 900
PROBE_LEASE = 120  # Longer than the evaluation request deadline.
POLICY_STATUSES = (401, 403, 429)


def _closed(window_start=0):
    return {"state": "closed", "window_start": window_start}


def _opened(window_start, reason, now, failures=0):
    delay = min(MAX_COOLDOWN, BASE_COOLDOWN * 2 ** min(failures, 4))
    return {"state": "open", "window_start": window_start, "reason": reason, "probe_failures": failures,
            "retry_at": now + delay if reason == "provider_503" else None}


class BudgetStopped(AssistantError):
    status = 503
    code = "evaluation_budget"


class Ledger:
    def __init__(self, path: Path, phase: str, *, clock=time, split_phases=False):
        if phase not in ("development", "final") or path.suffix.lower() != ".json":
            raise ValueError("평가 예산에는 JSON 경로와 올바른 검증 단계를 지정하세요.")
        self.path = path.resolve()
        self.phase = phase
        self.split_phases = split_phases
        self.clock = clock
        self.lock = FileLock(str(self.path) + ".lock", timeout=10)

    def _write(self, data):
        data["halted"] = data["circuit"]["state"] != "closed"
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as stream:
            pending = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2)
        try:
            pending.replace(self.path)
        finally:
            pending.unlink(missing_ok=True)

    def _read(self):
        if not self.path.is_file():
            raise BudgetStopped("승인된 평가 예산 파일이 필요해요.")
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if "circuit" not in data:
            data["circuit"] = self._legacy_circuit(data)
        circuit = data["circuit"]
        if circuit["state"] == "half-open" and self.clock() >= circuit["lease_until"]:
            data["attempts"][circuit["probe_ticket"]].update(outcome="abandoned", error_code="recovery_interrupted")
            data["circuit"] = _opened(circuit["window_start"], "provider_503", circuit["lease_until"],
                                      circuit["probe_failures"] + 1)
        return data

    def _legacy_circuit(self, data):
        if not data["halted"]:
            return _closed()
        statuses = [entry.get("status") for entry in data["attempts"]]
        if any(status in POLICY_STATUSES for status in statuses):
            reason = "provider_policy"
        elif any(first == second == 503 for first, second in zip(statuses, statuses[1:])):
            reason = "provider_503"
        else:
            reason = "legacy_unknown"
        return _opened(0, reason, self.path.stat().st_mtime)

    def initialize(self, limit, reserve):
        if not 0 <= reserve <= limit <= 200 or limit == 0:
            raise ValueError("총 예산은 1~200회이며 최종 검증 예산은 총 예산 이하여야 해요.")
        with self.lock:
            if self.path.exists():
                raise ValueError("이미 설정된 예산 파일은 초기화할 수 없어요.")
            self._write({"limit": limit, "final_reserve": reserve, "attempts": [], "circuit": _closed()})

    def _remaining_for(self, data, phase):
        total_left = data["limit"] - len(data["attempts"])
        reserve = data["final_reserve"]
        if not self.split_phases:
            return max(0, total_left - reserve if phase == "development" else total_left)
        cap = data["limit"] - reserve if phase == "development" else reserve
        used = sum(entry.get("phase", "development") == phase for entry in data["attempts"])
        return max(0, min(total_left, cap - used))

    def reserve(self, operation, retry, *, recovery=False):
        with self.lock:
            data = self._read()
            attempts = data["attempts"]
            circuit = data["circuit"]
            now = self.clock()
            if recovery:
                if self.phase != "development" or operation != "generateContent" or retry:
                    raise BudgetStopped("복구 확인은 개발 예산의 단일 생성 요청만 허용해요.")
                if circuit["state"] != "open" or circuit.get("retry_at") is None or now < circuit["retry_at"]:
                    raise BudgetStopped("현재 원장에서는 복구 확인 요청을 보낼 수 없어요.")
            elif circuit["state"] != "closed":
                raise BudgetStopped("Gemini 제공자 오류가 발생해 평가를 중단했어요.")
            if not self._remaining_for(data, self.phase):
                raise BudgetStopped("승인된 평가 요청 상한에 도달했어요.")
            ticket = len(attempts)
            attempt = {"phase": self.phase, "operation": operation, "retry": retry, "outcome": "pending"}
            if recovery:
                attempt["recovery"] = True
                data["circuit"] = {**circuit, "state": "half-open", "probe_ticket": ticket,
                                   "lease_until": now + PROBE_LEASE}
            attempts.append(attempt)
            self._write(data)
            return ticket

    def finish(self, ticket, *, status=None, usage=None, error_code=None, error_reason=None):
        with self.lock:
            data = self._read()
            attempts = data["attempts"]
            attempt = attempts[ticket]
            if attempt["outcome"] not in ("pending", "abandoned"):
                return
            circuit = data["circuit"]
            start = circuit["window_start"]
            now = self.clock()
            late = attempt["outcome"] == "abandoned"
            attempt.update(outcome="completed_late" if late else "completed", status=status, usage=usage,
                           error_code=error_code, error_reason=error_reason)
            if ticket >= start and status in POLICY_STATUSES:
                data["circuit"] = _opened(start, "provider_policy", now)
            elif ticket >= start and not late:
                if circuit["state"] == "half-open" and ticket == circuit["probe_ticket"]:
                    data["circuit"] = (_closed(ticket + 1) if status == 200 and not error_code else
                                       _opened(start, "provider_503", now, circuit["probe_failures"] + 1))
                elif circuit["state"] == "closed" and status == 503 and any(
                    start <= index < len(attempts) and attempts[index].get("status") == 503
                    for index in (ticket - 1, ticket + 1)
                ):
                    data["circuit"] = _opened(start, "provider_503", now)
            self._write(data)

    def summary(self):
        with self.lock:
            data = self._read()
        attempts = data["attempts"]
        circuit = data["circuit"]
        development = self._remaining_for(data, "development")
        retry_at = circuit.get("retry_at") if circuit["state"] == "open" else None
        return {
            "total": len(attempts), "limit": data["limit"], "final_reserve": data["final_reserve"],
            "remaining": data["limit"] - len(attempts), "halted": circuit["state"] != "closed",
            "development_remaining": development,
            "circuit_state": circuit["state"], "circuit_reason": circuit.get("reason"),
            "recovery_retry_at": retry_at,
            "recovery_available": bool(development and retry_at is not None and self.clock() >= retry_at),
            "recovery_attempts": sum(entry.get("recovery", False) for entry in attempts),
            "pending": sum(entry["outcome"] == "pending" for entry in attempts),
            "token_reporting_attempts": sum(bool(entry.get("usage")) for entry in attempts),
            "provider_503": sum(entry.get("status") == 503 for entry in attempts),
            "tokens": {key: sum((entry.get("usage") or {}).get(key, 0) for entry in attempts)
                       for key in ("promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount")},
        }


def main():
    parser = argparse.ArgumentParser(description="웹과 CLI 평가에서 공유하는 요청 예산을 조회하거나 최초 설정합니다.")
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--approved-limit", type=int, help="실제 호출 승인 후 최초 1회 설정")
    parser.add_argument("--final-reserve", type=int, default=0)
    options = parser.parse_args()
    ledger = Ledger(options.ledger, "development")
    if options.approved_limit is not None:
        ledger.initialize(options.approved_limit, options.final_reserve)
    print(json.dumps(ledger.summary(), ensure_ascii=False))


if __name__ == "__main__":
    main()
