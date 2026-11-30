"""Public web contract for the startup catalog and its source-backed nodes."""
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException

from .startup_db import DEFAULT_DB, connect
from .startup_extract import KST, application_status, period_bounds
from .startup_nodes import load_graph


def eligibility_conditions(text):
    required = []
    for line in dict.fromkeys(text.splitlines()):
        field, _, value = line.partition(":")
        value = value.strip()
        if not value or value == "전체" or field.strip() == "지역" and value == "전국":
            continue
        condition = {"key": "other", "label": line.strip(), "src": "startup-body"}
        if field.strip() == "창업업력":
            stages = [s.replace(" ", "") for s in re.split("[,·/]", value)]
            if all(re.fullmatch(r"예비창업자|\d+년미만", s) for s in stages):
                condition.update(key="startup", stages=stages)
        elif field.strip() not in {"대상", "신청대상", "지원대상", "제외대상", "신청자격", "지원자격", "대상연령", "지역"}:
            continue
        required.append(condition)
    if not required and "\n" not in text.strip() and re.search(r"전용|만\s*(?:지원|신청|참여)\s*가능", text):
        required.append({"key": "other", "label": text.strip(), "src": "startup-body"})
    return required or [{"key": "other", "label": "소속·지역·창업 단계 등 원문 지원 자격 확인", "src": "startup-body"}]


def _kst(value):
    stamp = datetime.fromisoformat(value)
    return (stamp.replace(tzinfo=KST) if stamp.tzinfo is None else stamp.astimezone(KST)).isoformat()


def catalog(db):
    graph = load_graph(db)
    opportunities = []
    for row in db.execute("SELECT * FROM postings ORDER BY id"):
        source = db.execute("SELECT content FROM sources WHERE posting_id=? AND kind='html' AND current=1", (row["id"],)).fetchone()
        text = source[0] if source else row["eligibility_text"]
        requirements = [dict(r) for r in db.execute(
            "SELECT r.*, s.url AS evidence_url FROM submission_requirements r JOIN sources s ON s.id=r.source_id "
            "WHERE r.posting_id=? AND s.current=1 ORDER BY r.document_type,r.id", (row["id"],))]
        sections = [{"id": "startup-body", "title": "공고 본문", "text": text}]
        sections.extend({"id": r["id"], "title": r["document_type"], "text": r["evidence_quote"]} for r in requirements)
        start, end = row["application_start"], row["application_end"]
        precision = row["application_end_precision"]
        if end and precision not in {"minute", "hour", "second", "time", "datetime"}:
            # Older collectors retained the time in the period text only. A clock
            # in a normalized date column alone does not establish precision.
            start, end = period_bounds(row["application_period"], start, end[:10])
            if row["application_start"] and not start:
                end = None
        timed = bool(end and len(end) > 10)
        deadline = _kst(end) if timed else end or ""
        organizers = set(re.findall(r"^주관기관명:[ \t]*(\S[^\n]*)", text, re.M))
        organization = organizers.pop().strip() if len(organizers) == 1 else row["source_site"]
        status = row["application_status"]
        if status == "closed" and row["extractor_version"] == "1" and re.search(r"(?:모집|접수)\s*종료\s*시까지", text):
            status = application_status(start, end, text, row["fetched_at"])
        opportunities.append({
            "id": "startup-" + row["id"], "type": "창업지원", "title": row["title"], "org": organization,
            "source": {"name": row["source_site"], "url": row["source_url"]}, "isVirtual": False,
            "jobs": ["founder"], "required": eligibility_conditions(text),
            "preferred": [], "documents": sorted({r["document_type"] for r in requirements if r["necessity"] == "required" and r["stage"] == "application"}),
            "applyUrl": row["source_url"], "sections": sections,
            "versions": [{"version": 1, "checkedAt": row["fetched_at"], "deadline": deadline}],
            **({"opensAt": _kst(start)} if start else {}),
            "confidence": 1, "reviewed": False, "deadlineStatus": "announced" if timed else "date_only" if end else "unknown",
            "facts": [{"label": "지원 유형", "value": row["category"]}],
            "startup": {"postingId": row["id"], "category": row["category"], "status": status,
                        "eligibility": row["eligibility_text"], "support": row["support_text"],
                        "reviewNotes": json.loads(row["review_notes"]), "requirements": requirements},
        })
    return {**graph, "opportunities": opportunities}


router = APIRouter()


@router.get("/api/startup/catalog")
def startup_catalog():
    if not Path(DEFAULT_DB).is_file():
        raise HTTPException(503, "창업 공고 자료를 준비 중이에요.")
    try:
        with connect(DEFAULT_DB, readonly=True) as db:
            return catalog(db)
    except sqlite3.DatabaseError:
        raise HTTPException(503, "창업 공고 자료를 준비 중이에요.") from None
