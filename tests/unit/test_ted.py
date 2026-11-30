"""Source TED : client, collecteur, normalisation (avis réels enregistrés), dédoublonnage."""

from __future__ import annotations

import copy
import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from ingestion.common.events import TenderEvent
from ingestion.common.http import PoliteClient
from ingestion.common.publisher import InMemoryPublisher
from ingestion.common.state import CollectorState
from ingestion.ted.client import FIELDS, PAGE_SIZE, SCOPE, TedClient
from ingestion.ted.collector import RAW_TOPIC, TedCollector
from streaming.normalization.boamp import eforms_notice_id
from streaming.normalization.canonical import SPARK_DDL, CanonicalTender
from streaming.normalization.ted import (
    department_of_postcode,
    localized,
    normalize_ted,
    nuts_departments,
)
from streaming.spark.common import normalize_partition

ROOT = Path(__file__).parents[1] / "fixtures/recorded"
FIXTURE = json.loads((ROOT / "ted/search_2026-11_sample.json").read_text(encoding="utf-8"))
BOAMP = json.loads((ROOT / "boamp/export_2026-11-13_sample.json").read_text(encoding="utf-8"))
COLLECTED = datetime(2026, 11, 30, 23, 0, tzinfo=UTC)


def case(name: str) -> dict:
    number = FIXTURE["_meta"]["cases"][name]
    return copy.deepcopy(next(n for n in FIXTURE["notices"] if n["publication-number"] == number))


# --- normalisation ---------------------------------------------------------------


def test_call_for_tender_aligned_on_boamp_vocabulary():
    tender = normalize_ted(case("cn_postcode_tender_deadline"), COLLECTED)
    assert tender.tender_uid == "ted:756664-2026" and tender.source == "ted"
    assert tender.notice_type == "APPEL_OFFRE" and tender.payload_format == "cn-standard"
    assert tender.notice_type_label == "Avis de marché"
    assert tender.procedure == "Procédure Ouverte"
    assert tender.contract_types == ["SERVICES"] and tender.cpv_codes == ["50710000"]
    assert tender.deadline_at == datetime(2026, 11, 30, 11, 0, tzinfo=UTC)
    assert tender.estimated_amount_eur == 5_910_400.0
    assert tender.departments == ["74"]  # code postal 74055
    assert tender.official_url == "https://ted.europa.eu/fr/notice/-/detail/756664-2026"
    assert tender.notice_identifier and len(tender.notice_identifier) == 36


def test_restricted_procedure_uses_the_request_to_participate_deadline():
    tender = normalize_ted(case("cn_restricted_request_deadline"), COLLECTED)
    assert tender.procedure == "Procédure Restreinte"
    assert tender.deadline_at == datetime(2026, 12, 4, 10, 0, tzinfo=UTC)  # 12:00+02:00


def test_department_from_nuts_table_when_no_postcode():
    raw = case("cn_nuts_only")
    assert not raw.get("place-of-performance-post-code-lot")
    assert normalize_ted(raw, COLLECTED).departments == ["19"]  # FRI21 (Corrèze)


def test_amount_is_the_sum_of_lots_only_when_all_in_euros():
    raw = case("cn_lot_values")
    assert normalize_ted(raw, COLLECTED).estimated_amount_eur == 900_000.0
    raw["estimated-value-cur-lot"] = ["EUR", "CHF"]
    assert normalize_ted(raw, COLLECTED).estimated_amount_eur is None


@pytest.mark.parametrize(
    ("name", "nature", "departments"),
    [
        ("can_standard", "ATTRIBUTION", ["71"]),
        ("veat", "EX_ANTE_VOLONTAIRE", ["49"]),
        ("corsica", "APPEL_OFFRE", ["2B"]),
        ("overseas", "APPEL_OFFRE", ["973"]),
        ("foreign_place", "ATTRIBUTION", []),  # lieu « 00 » : jamais deviné
    ],
)
def test_types_and_departments_on_real_notices(name, nature, departments):
    tender = normalize_ted(case(name), COLLECTED)
    assert tender.notice_type == nature
    assert tender.departments == departments


def test_every_recorded_notice_fits_the_canonical_schema_and_spark_ddl():
    ddl = {part.strip().split(" ")[0] for part in SPARK_DDL.replace("\n", " ").split(",")}
    assert ddl == set(CanonicalTender.model_fields)
    for raw in FIXTURE["notices"]:
        normalize_ted(raw, COLLECTED)


def test_invalid_notices_are_refused():
    raw = case("can_standard")
    with pytest.raises(ValueError, match="publication-number"):
        normalize_ted({**raw, "publication-number": " "}, COLLECTED)
    with pytest.raises(ValueError, match="sans titre"):
        normalize_ted({**raw, "title-proc": None, "title-lot": None}, COLLECTED)
    with pytest.raises(ValueError, match="date de publication"):
        normalize_ted({**raw, "publication-date": "n/a"}, COLLECTED)


def test_unknown_notice_type_is_kept_not_guessed():
    tender = normalize_ted({**case("can_standard"), "notice-type": "new-type"}, COLLECTED)
    assert tender.notice_type == "NEW-TYPE" and tender.notice_type_label == "new-type"


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("75008", "75"), ("01000", "01"), ("20090", "2A"), ("20200", "2B"), ("20600", "2B"),
        ("97400", "974"), ("97600", "976"), ("97133", "971"), ("98000", None), ("00000", None),
        ("7500", None), ("ABCDE", None), (None, None),
    ],
)  # fmt: skip
def test_department_of_postcode(code, expected):
    assert department_of_postcode(code) == expected


def test_postcodes_ignored_when_a_place_is_abroad():
    raw = {**case("cn_lot_values"), "place-of-performance": ["FRK26", "BE100"]}
    assert normalize_ted(raw, COLLECTED).departments == ["69"]  # NUTS seulement


def test_localized_prefers_french_then_english_then_any():
    assert localized({"fra": "Titre", "eng": "Title"}) == ["Titre"]
    assert localized({"eng": ["A", "B"], "deu": "C"}) == ["A", "B"]
    assert localized({"deu": "C"}) == ["C"]
    assert localized(None) == []


def test_nuts_table_is_learned_and_covers_metropolitan_and_overseas_departments():
    table = nuts_departments()
    assert len(table) >= 96
    assert {table["FR101"], table["FRM01"], table["FRM02"], table["FRY10"]} == {
        "75",
        "2A",
        "2B",
        "971",
    }


# --- dédoublonnage BOAMP / TED -----------------------------------------------------


def test_boamp_eforms_notice_carries_the_identifier_shared_with_ted():
    by_id = {r["idweb"]: r for r in BOAMP["records"]}
    assert eforms_notice_id(by_id["26-109796"]["donnees"]) == "c12d96cb-a82a-4f74-b803-bdd077d8147b"
    fnsimple = next(r for r in BOAMP["records"] if '"FNSimple' in r["donnees"][:20])
    assert eforms_notice_id(fnsimple["donnees"]) is None
    assert eforms_notice_id("{pas du json") is None


# --- Spark : même fonction pour les deux sources -----------------------------------


def test_spark_partition_dispatches_on_source():
    ted = json.dumps(case("can_standard"))
    boamp = json.dumps(BOAMP["records"][0])
    rows = list(
        normalize_partition([(ted, COLLECTED, "ted"), (boamp, COLLECTED), (ted, COLLECTED, "x")])
    )
    assert [ok for ok, _ in rows] == [True, True, False]
    assert rows[0][1]["source"] == "ted" and rows[1][1]["source"] == "boamp"
    assert rows[2][1]["source_id"] is None and "source inconnue" in rows[2][1]["error_message"]


def test_spark_reject_keeps_the_ted_publication_number():
    bad = {**case("can_standard"), "title-proc": None, "title-lot": None}
    [(ok, reject)] = normalize_partition([(json.dumps(bad), COLLECTED, "ted")])
    assert not ok and reject["source_id"] == "756387-2026"


# --- client et collecteur ----------------------------------------------------------


def test_client_pages_through_results_with_the_france_scope():
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        start = (body["page"] - 1) * PAGE_SIZE
        notices = [
            {"publication-number": f"{i}-2026"} for i in range(start, min(start + PAGE_SIZE, 260))
        ]
        return httpx.Response(200, json={"notices": notices, "totalNoticeCount": 260})

    http = PoliteClient(requests_per_second=100, transport=httpx.MockTransport(handler))
    notices = TedClient(http=http, base_url="https://ted.test").search_day(date(2026, 11, 20))
    assert len(notices) == 260 and [b["page"] for b in bodies] == [1, 2]
    assert bodies[0]["query"] == f"{SCOPE} AND publication-date=20261120"
    assert bodies[0]["fields"] == list(FIELDS)
    assert not any("contact" in f or "email" in f or "phone" in f for f in FIELDS)


class FakeTed:
    def __init__(self, by_day: dict[date, list[dict]]) -> None:
        self.by_day = by_day

    def search_day(self, day: date, extra_query: str | None = None) -> list[dict]:
        return copy.deepcopy(self.by_day.get(day, []))


def test_collector_writes_raw_bronze_publishes_events_and_skips_unchanged(tmp_path):
    day = date(2026, 11, 20)
    lake = f"file://{tmp_path / 'lake'}"
    notices = [case("can_standard"), case("veat"), {"notice-type": "cn-standard"}]
    publisher, state = InMemoryPublisher(), CollectorState(tmp_path / "state.sqlite")
    collector = TedCollector(FakeTed({day: notices}), publisher, state, lake_uri=lake)

    report = collector.run(day, day)
    assert (report.records, report.published, report.dead_letters) == (3, 2, 1)
    assert {t for t, _ in publisher.events} == {RAW_TOPIC}
    event: TenderEvent = publisher.events[0][1]
    assert event.source == "ted" and event.tender_uid == "ted:756387-2026"
    assert event.official_url == "https://ted.europa.eu/fr/notice/-/detail/756387-2026"
    [bronze] = (tmp_path / "lake/bronze/ted/date=2026-11-20").glob("*.jsonl")
    assert [json.loads(line) for line in bronze.read_text().splitlines()] == notices
    assert state.last_day("ted") == day

    again = collector.run(day, day)
    assert (again.published, again.unchanged) == (0, 2)
