from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

from ai.profiles.from_awards import _is_awardee, derive_skills
from ai.rag.chunking import MAX_CHARS, chunk_tender, split_field
from storage.loaders.silver_loader import to_tender_values
from streaming.normalization.boamp import normalize_boamp

FIXTURE = Path(__file__).parents[1] / "fixtures/recorded/boamp/export_2026-11-13_sample.json"


def records() -> dict[str, dict]:
    rows = json.loads(FIXTURE.read_text(encoding="utf-8"))["records"]
    return {r["idweb"]: r for r in rows}


def test_every_passage_is_an_exact_slice_of_the_source_text():
    for record in records().values():
        tender = normalize_boamp(record, datetime.now(UTC))
        sources = {"title": tender.title, "description": tender.description or ""}
        for passage in chunk_tender(tender.title, tender.description):
            source = sources[passage.field]
            assert source[passage.char_start : passage.char_end] == passage.text
            assert len(passage.text) <= MAX_CHARS


def test_lots_become_separate_passages():
    text = "Travaux (2 lots) LOT 01 - ELECTRICITE CFO CFA LOT 02 - MENUISERIES INTERIEURES"
    texts = [p.text for p in split_field("description", text)]
    assert any(t.startswith("LOT 01") for t in texts)
    assert any(t.startswith("LOT 02") for t in texts)


def test_long_sentence_without_boundary_is_cut_on_spaces():
    text = " ".join(["mot"] * 400)
    passages = split_field("description", text)
    assert len(passages) > 1
    assert all(len(p.text) <= MAX_CHARS and not p.text.startswith(" ") for p in passages)
    assert " ".join(p.text for p in passages) == text


def test_empty_description_gives_title_only():
    passages = chunk_tender("Refonte du site", None)
    assert [(p.field, p.text) for p in passages] == [("title", "Refonte du site")]


def test_awardee_match_is_case_insensitive_and_on_word_boundaries():
    assert _is_awardee({"titulaire": ["Groupement X", "Adimeo SAS"]}, "ADIMEO")
    assert _is_awardee({"titulaire": "['Gpt Adimeo / Ability']"}, "ADIMEO")
    assert not _is_awardee({"titulaire": ["ADIMEOS CONSEIL"]}, "ADIMEO")
    assert not _is_awardee({"titulaire": None}, "ADIMEO")


def test_skills_are_counted_per_award_and_sourced():
    award = normalize_boamp(records()["26-109796"], datetime.now(UTC))
    skills = derive_skills([award, award.model_copy(update={"tender_uid": "boamp:other"})])
    by_label = {s["label"]: s for s in skills}
    for descriptor in award.descriptors:
        assert by_label[descriptor]["occurrences"] == 2
        assert by_label[descriptor]["kind"] == "descriptor"
        assert by_label[descriptor]["source"] == "2 avis d'attribution BOAMP remportés"


def test_loader_maps_silver_rows_without_extra_fields():
    tender = normalize_boamp(records()["26-110493"], datetime.now(UTC)).model_dump()
    values = to_tender_values({**tender, "version_number": 3})
    assert values["current_version_hash"] == tender["version_hash"]
    assert values["version_count"] == 3
    assert values["published_on"] == date(2026, 11, 13)
    assert "collected_at" not in values and "version_hash" not in values
