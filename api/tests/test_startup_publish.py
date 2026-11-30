from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from datetime import datetime, timedelta

import pytest

from app import startup_publish
from app.career_db import CareerBase, Posting
from app.startup_db import initialize


@pytest.mark.parametrize("hour,legacy", [(15, True), (14, False)])
def test_collected_clock_survives_catalog_publish_and_chat(tmp_path, hour, legacy):
    from app.assistant.context import assess, describe_opportunity
    from app.assistant.service_data import ServiceCareerData, to_opportunity
    from app.startup_collect import build_posting, source_record
    from app.startup_db import connect, save_posting
    from app import startup_db
    from unittest.mock import patch

    path = tmp_path / "startup.db"
    initialize(path)
    url = "https://www.k-startup.go.kr/web/contents/test?pbancSn=100"
    now = "2026-11-20T08:00:00+00:00"
    body = (f"접수기간: 2026-11-20 ~ 2026-11-27 {hour}:00\n"
            f"신청기간: 2026.11.20(금) 10:00 ~ 2026.11.27(금) {hour}:00 까지\n신청대상: 예비창업자")
    source = source_record("kstartup-100", url, "html", body, now)
    posting, requirements = build_posting(url, "창업 교육", None, [source], [], now)
    assert posting["application_end_precision"] == "minute"
    expected = f"2026-11-27T{hour}:00:00+09:00"
    assert posting["application_end"] == expected
    if legacy:
        posting.update(application_start="2026-11-20", application_end="2026-11-27", application_end_precision="day")
    with connect(path) as db:
        save_posting(db, posting, [source], [], requirements)
    engine = create_engine("sqlite://")
    CareerBase.metadata.create_all(engine)
    sessions = sessionmaker(engine)
    try:
        assert startup_publish.publish(path, sessions)["added"] == 1
        with sessions.begin() as session:
            stored = session.get(Posting, "startup-kstartup-100")
            assert stored.data["versions"][-1]["deadline"] == expected
            assert stored.data["deadlineStatus"] == "announced"
            # Emulate the old published copy with exactly the same version and fetch time.
            stored.data = {**stored.data, "deadlineStatus": "date_only",
                           "versions": [{**stored.data["versions"][-1], "deadline": "2026-11-27"}]}
        with patch.object(startup_db, "DEFAULT_DB", path):
            data = ServiceCareerData(sessions, Posting, lambda uid: None)
            [row] = data.public_postings()
        item = to_opportunity(row)
        end = datetime.fromisoformat(expected)
        assert item.deadline == end
        assert item.opens_at.isoformat() == "2026-11-20T10:00:00+09:00"
        before = assess(item, [], item.opens_at - timedelta(seconds=1))
        assert before.upcoming and not before.open and "접수 시작 전" in describe_opportunity(before)
        assert assess(item, [], item.opens_at).open
        assert assess(item, [], end - timedelta(seconds=1)).open
        closed = assess(item, [], end)
        assert not closed.open and f"{hour}:00 KST" in describe_opportunity(closed)
    finally:
        engine.dispose()


def test_publish_adds_updates_and_removes_startup_rows_only(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'career.db').as_posix()}")
    CareerBase.metadata.create_all(engine)
    Session = sessionmaker(engine)
    with Session() as s:
        s.add(Posting(id="kst-1", raw_hash="x", data={"id": "kst-1"}, checked_at=1))
        s.add(Posting(id="startup-old", raw_hash="x", data={"id": "startup-old"}, checked_at=1))
        s.commit()
    initialize(tmp_path / "startup.db")
    opps = [{"id": "startup-cuk-1", "title": "A"}]
    monkeypatch.setattr(startup_publish, "catalog", lambda db: {"opportunities": opps})
    run = lambda: startup_publish.publish(tmp_path / "startup.db", Session)
    assert run() == {"startup": 1, "added": 1, "changed": 0, "removed": 1}
    assert run() == {"startup": 1, "added": 0, "changed": 0, "removed": 0}
    opps[0]["title"] = "B"
    assert run()["changed"] == 1
    with Session() as s:
        assert {r.id for r in s.query(Posting)} == {"kst-1", "startup-cuk-1"}
        assert s.get(Posting, "startup-cuk-1").data["title"] == "B"
