"""Collecteur BOAMP sur des réponses réelles enregistrées (sans réseau, sans Kafka)."""

from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from ingestion.boamp.client import BoampClient, parse_jsonl
from ingestion.boamp.collector import RAW_TOPIC, BoampCollector
from ingestion.common.http import PoliteClient, RateLimiter
from ingestion.common.publisher import InMemoryPublisher
from ingestion.common.state import CollectorState

FIXTURE = Path(__file__).parents[1] / "fixtures/recorded/boamp/export_2026-11-13_sample.json"


def recorded_records() -> list[dict]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["records"]


class FakeClient:
    def __init__(self, by_day: dict[date, list[dict]]) -> None:
        self.by_day = by_day
        self.calls: list[tuple[date, str | None]] = []

    def export_day(self, day: date, extra_where: str | None = None) -> list[dict]:
        self.calls.append((day, extra_where))
        return copy.deepcopy(self.by_day.get(day, []))

    def export_where(self, where: str) -> list[dict]:
        return [copy.deepcopy(r) for records in self.by_day.values() for r in records]


@pytest.fixture
def lake(tmp_path: Path) -> str:
    return f"file://{tmp_path / 'lake'}"


def make_collector(client, lake_uri, tmp_path):
    publisher = InMemoryPublisher()
    state = CollectorState(tmp_path / "state.sqlite")
    return BoampCollector(client, publisher, state, lake_uri=lake_uri), publisher, state


DAY = date(2026, 11, 13)


def test_first_collection_publishes_every_record_and_writes_raw_bronze(tmp_path, lake):
    records = recorded_records()
    collector, publisher, _ = make_collector(FakeClient({DAY: records}), lake, tmp_path)

    report = collector.run(DAY, DAY)

    assert report.records == len(records) == report.published
    assert {t for t, _ in publisher.events} == {RAW_TOPIC}
    assert [e.source_id for _, e in publisher.events] == [r["idweb"] for r in records]
    assert all(e.event_type == "tender.published" for _, e in publisher.events)
    bronze = list((tmp_path / "lake/bronze/boamp/date=2026-11-13").glob("*.jsonl"))
    assert len(bronze) == 1
    assert [json.loads(line) for line in bronze[0].read_text().splitlines()] == records
    reports = list((tmp_path / "lake/_reports/boamp").glob("*.json"))
    assert json.loads(reports[0].read_text())["published"] == len(records)


def test_recollecting_identical_records_emits_nothing(tmp_path, lake):
    collector, publisher, _ = make_collector(FakeClient({DAY: recorded_records()}), lake, tmp_path)
    collector.run(DAY, DAY)
    publisher.events.clear()

    report = collector.run(DAY, DAY)

    assert publisher.events == []
    assert report.unchanged == report.records


def test_modified_record_emits_tender_updated(tmp_path, lake):
    records = recorded_records()
    client = FakeClient({DAY: records})
    collector, publisher, _ = make_collector(client, lake, tmp_path)
    collector.run(DAY, DAY)
    publisher.events.clear()
    client.by_day[DAY][0] = {**records[0], "datelimitereponse": "2026-12-31T12:00:00+00:00"}

    report = collector.run(DAY, DAY)

    assert report.updated == 1 and report.published == 0
    [(_, event)] = publisher.events
    assert event.event_type == "tender.updated"
    assert event.source_id == records[0]["idweb"]


def test_record_without_idweb_goes_to_dead_letter(tmp_path, lake):
    records = recorded_records()
    broken = {k: v for k, v in records[0].items() if k != "idweb"}
    collector, publisher, _ = make_collector(
        FakeClient({DAY: [broken, records[1]]}), lake, tmp_path
    )

    report = collector.run(DAY, DAY)

    assert report.dead_letters == 1 and report.published == 1
    [dead] = publisher.dead_letters
    assert dead.origin_topic == "collector.boamp"
    assert "idweb" in dead.error_message
    assert json.loads(dead.original_value)["objet"] == records[0]["objet"]


def test_incremental_restarts_from_last_day_with_overlap(tmp_path, lake):
    client = FakeClient({})
    collector, _, state = make_collector(client, lake, tmp_path)
    state.set_last_day("boamp", date(2026, 11, 10))

    collector.run_incremental(date(2026, 11, 12))

    assert [d for d, _ in client.calls] == [
        date(2026, 11, 8),
        date(2026, 11, 9),
        date(2026, 11, 10),
        date(2026, 11, 11),
        date(2026, 11, 12),
    ]
    assert state.last_day("boamp") == date(2026, 11, 12)


def test_targeted_collection_does_not_move_the_incremental_cursor(tmp_path, lake):
    collector, _, state = make_collector(FakeClient({}), lake, tmp_path)
    state.set_last_day("boamp", date(2026, 11, 1))

    collector.run(date(2026, 11, 2), date(2026, 11, 5), extra_where="nature='ATTRIBUTION'")

    assert state.last_day("boamp") == date(2026, 11, 1)


def test_targeted_query_partitions_bronze_by_publication_date(tmp_path, lake):
    records = recorded_records()
    older = {**records[1], "dateparution": "2025-01-08"}
    undated = {**records[2], "dateparution": None}
    client = FakeClient({DAY: [records[0], older, undated]})
    collector, _, state = make_collector(client, lake, tmp_path)

    report = collector.run_query("nature='ATTRIBUTION'")

    assert report.published == 2 and report.dead_letters == 1
    assert (report.first_day, report.last_day) == ("2025-01-08", "2026-11-13")
    assert list((tmp_path / "lake/bronze/boamp/date=2025-01-08").glob("*.jsonl"))
    assert list((tmp_path / "lake/bronze/boamp/date=2026-11-13").glob("*.jsonl"))
    assert state.last_day("boamp") is None


def test_a_failing_day_is_reported_and_the_next_days_still_run(tmp_path, lake):
    class Flaky(FakeClient):
        def export_day(self, day, extra_where=None):
            if day == DAY:
                raise httpx.ConnectError("boom")
            return super().export_day(day, extra_where)

    client = Flaky({date(2026, 11, 14): recorded_records()[:1]})
    collector, _, _ = make_collector(client, lake, tmp_path)

    report = collector.run(DAY, date(2026, 11, 14))

    assert len(report.errors) == 1 and report.errors[0].startswith("2026-11-13")
    assert report.published == 1


# --- client HTTP ---------------------------------------------------------------


def test_client_builds_the_export_query_and_parses_jsonl():
    seen = {}
    body = "\n".join(json.dumps(r) for r in recorded_records()) + "\n"

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = request.url
        seen["ua"] = request.headers["User-Agent"]
        return httpx.Response(200, text=body)

    http = PoliteClient(requests_per_second=100, transport=httpx.MockTransport(handler))
    records = BoampClient(http, base_url="https://example.test/api").export_day(
        DAY, "nature='ATTRIBUTION'"
    )

    assert len(records) == len(recorded_records())
    assert seen["url"].path == "/api/catalog/datasets/boamp/exports/jsonl"
    assert seen["url"].params["where"] == (
        "dateparution=date'2026-11-13' and (nature='ATTRIBUTION')"
    )
    assert seen["ua"].startswith("TenderGraphAI")


def test_client_retries_on_429_and_5xx_then_succeeds():
    statuses = iter([429, 503, 200])
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(next(statuses), text='{"idweb": "1"}\n')

    http = PoliteClient(
        requests_per_second=1000,
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
        backoff_base=1.0,
    )
    response = http.get("https://example.test/x")

    assert response.status_code == 200
    assert len([s for s in sleeps if s >= 0.5]) == 2  # deux backoffs (1 s puis 2 s, avec gigue)


def test_client_gives_up_after_max_retries():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    http = PoliteClient(
        requests_per_second=1000,
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        max_retries=2,
    )
    with pytest.raises(httpx.HTTPStatusError):
        http.get("https://example.test/x")


def test_client_does_not_retry_a_client_error():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(400, json={"error_code": "InvalidRESTParameterError"})

    http = PoliteClient(
        requests_per_second=1000, transport=httpx.MockTransport(handler), sleep=lambda _: None
    )
    with pytest.raises(httpx.HTTPStatusError):
        http.get("https://example.test/x")
    assert len(calls) == 1


def test_rate_limiter_spaces_requests():
    now = [0.0]
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(2.0, clock=lambda: now[0], sleep=sleep)
    limiter.wait()
    limiter.wait()
    now[0] += 0.2
    limiter.wait()

    assert slept == pytest.approx([0.5, 0.3])


def test_parse_jsonl_ignores_blank_lines():
    assert parse_jsonl('{"a": 1}\n\n{"a": 2}\n') == [{"a": 1}, {"a": 2}]
