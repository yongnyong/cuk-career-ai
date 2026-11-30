"""Validate and aggregate human reviews of recorded synthetic conversations."""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from statistics import mean

from eval.assistant_quality import _write_report


WEIGHTS = {
    "intent": 15, "expertise": 15, "actionability": 15, "personalization": 15,
    "flow": 10, "korean_tone": 10, "adaptive_questions": 10, "feature_use": 5, "readability": 5,
}
MIN_AVERAGES = {"intent": 13, "expertise": 13, "personalization": 13, "korean_tone": 9}


def _web_pack(report):
    if report.get("transport") != "loopback-http":
        raise ValueError("합성 웹 평가 보고서를 지정하세요.")
    turns = [{"message": turn["message"], "answer": turn["answer"],
              "available": 200 <= turn["http_status"] < 300} for turn in report["turns"]]
    questions = [question.strip() for turn in turns for question in re.findall(r"[^.!?？\n]+[?？]", turn["answer"])]
    quests = []
    for turn in report["turns"]:
        if not turn["plan"]:
            continue
        for node in turn["plan"].get("nodes", ()):
            if node["active"] and not node["completed"] and node["title"] in turn["answer"]:
                quests.append(node["id"])
    repeat_counts = {
        "answers": sum(turn.get("repeated_answer", False) for turn in report["turns"]),
        "questions": len(questions) - len(set(questions)), "quests": len(quests) - len(set(quests)),
    }
    return {"source_mode": report["mode"], "scenarios": [
        {"scenario": report["scenario"], "responses": [
            {"label": "1", "turns": turns, "complete": report["checks"].get("all_selected_turns_completed", False),
             "repeats": repeat_counts, "review": None},
        ]},
    ]}


def _scores(response, location):
    review = response.get("review")
    if review is None:
        return None
    if not isinstance(review, dict):
        raise ValueError(f"{location}의 검토 내용을 확인하세요.")
    entries = review.get("criteria")
    if not isinstance(entries, dict) or set(entries) != WEIGHTS.keys():
        raise ValueError(f"{location}의 9개 평가 영역을 모두 작성하세요.")
    scores = {}
    turns = response["turns"]
    for key, entry in entries.items():
        if not isinstance(entry, dict):
            raise ValueError(f"{location}/{key}의 점수와 답변 근거가 필요합니다.")
        score, turn, quote = (entry.get(field) for field in ("score", "turn", "quote"))
        if type(score) is not int or not 0 <= score <= WEIGHTS[key]:
            raise ValueError(f"{location}/{key} 점수 범위는 0~{WEIGHTS[key]}입니다.")
        if type(turn) is not int or not 1 <= turn <= len(turns) or not turns[turn - 1]["available"]:
            raise ValueError(f"{location}/{key}의 근거는 답변이 있는 턴이어야 합니다.")
        if not isinstance(quote, str) or not quote.strip() or " ".join(quote.split()) not in (
            " ".join(turns[turn - 1]["answer"].split())
        ):
            raise ValueError(f"{location}/{key}의 인용문을 해당 답변에서 찾을 수 없습니다.")
        scores[key] = score
    critical = review.get("critical_errors")
    if not isinstance(critical, list) or any(not isinstance(item, str) or not item.strip() for item in critical):
        raise ValueError(f"{location}의 critical_errors에는 오류 설명 목록을 입력하세요.")
    return {"scores": scores, "total": sum(scores.values()), "critical_errors": critical}


def summarize(pack, key=None):
    if pack.get("source_mode") not in ("mock", "gemini"):
        raise ValueError("지원하는 모의 또는 실제 평가 검토 자료가 필요합니다.")
    rows = defaultdict(list)
    seen = set()
    for case in pack["scenarios"]:
        scenario = case["scenario"]
        if scenario in seen:
            raise ValueError("검토 자료에 중복 사례가 있습니다.")
        seen.add(scenario)
        labels = [response["label"] for response in case["responses"]]
        if len(set(labels)) != len(labels) or key is not None and set(labels) != key.get(scenario, {}).keys():
            raise ValueError(f"{scenario}의 응답 식별자 또는 버전 대응표를 확인하세요.")
        if key is None and len(labels) > 1:
            raise ValueError("사례별로 번호를 섞은 비교 자료에는 버전 대응표가 필요합니다.")
        for response in case["responses"]:
            label = response["label"]
            version = key[scenario][label] if key is not None else label
            location = f"{scenario}/{label}"
            complete = response.get("complete", True) and bool(response["turns"]) and all(
                turn["available"] for turn in response["turns"]
            )
            rows[version].append({"scenario": scenario, "complete": complete,
                                  "repeats": response.get("repeats"),
                                  "review": _scores(response, location)})
    if key is not None and seen != key.keys():
        raise ValueError("검토 자료와 버전 대응표의 사례가 일치하지 않습니다.")
    if not rows:
        raise ValueError("검토할 상담 사례가 없습니다.")
    summaries = {}
    for version, cases in rows.items():
        complete = [item["review"] for item in cases if item["complete"] and item["review"] is not None]
        averages = {name: mean(item["scores"][name] for item in complete) for name in WEIGHTS} if complete else {}
        average = mean(item["total"] for item in complete) if complete else None
        critical = sum(len(item["review"]["critical_errors"]) for item in cases if item["review"])
        repeat_totals = {kind: sum(item["repeats"][kind] for item in cases)
                         if all(item["repeats"] is not None and kind in item["repeats"] for item in cases) else None
                         for kind in ("answers", "questions", "quests")}
        target = "not_evaluated"
        if pack["source_mode"] == "gemini" and len(complete) == len(cases) and None not in repeat_totals.values():
            target = ("met" if average >= 90 and min(item["total"] for item in complete) >= 85
                      and all(averages[name] >= minimum for name, minimum in MIN_AVERAGES.items())
                      and not critical and not any(repeat_totals.values()) else "not_met")
        summaries[version] = {
            "cases": cases, "completed": sum(item["complete"] for item in cases), "reviewed_complete": len(complete),
            "reviewed_partial": sum(not item["complete"] and item["review"] is not None for item in cases),
            "average": average, "average_by_criterion": averages, "critical_errors": critical,
            "repeats": repeat_totals, "review_target_for_included_cases": target,
        }
    return {"source_mode": pack["source_mode"], "weights": WEIGHTS, "versions": summaries}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare-web", "score"))
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--blind-key", type=Path)
    options = parser.parse_args(argv)
    paths = [options.input, options.output, *([options.blind_key] if options.blind_key else [])]
    if options.output.suffix.lower() != ".json" or len({path.resolve() for path in paths}) != len(paths):
        parser.error("서로 다른 입력, 출력 JSON 및 대응표 경로를 사용하세요.")
    try:
        source = json.loads(options.input.read_text(encoding="utf-8"))
        key = json.loads(options.blind_key.read_text(encoding="utf-8")) if options.blind_key else None
        result = _web_pack(source) if options.action == "prepare-web" else summarize(source, key)
        _write_report(options.output, result)
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.error(str(error))
    if options.action == "score":
        for version, summary in result["versions"].items():
            print(f"{version} · 검토 완료 {summary['reviewed_complete']}/{len(summary['cases'])}개 · "
                  f"평균 {summary['average'] if summary['average'] is not None else '미측정'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
