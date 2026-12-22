"""Schema-driven rules extractor tests (SNL-105)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from conftest import make_document

from snail.domain.models import Document
from snail.errors import SchemaError
from snail.extraction import DEFAULT_SCHEMA, RegexRulesExtractor, load_schema
from snail.verification import verify_evidence

_SCHEMA_KEYS = {"$schema", "title", "type", "required", "properties"}


def test_default_schema_extracts_all_fields_with_verified_evidence() -> None:
    document = make_document()
    extractor = RegexRulesExtractor()

    fields = extractor.extract(document, load_schema(None))

    by_name = {field.name: field for field in fields}
    assert set(by_name) == {"reference", "title", "revision", "issue_date"}
    assert by_name["reference"].value == "SPC-2026-101"
    assert by_name["title"].value == "Thermal Control Specification"
    assert by_name["revision"].value == "2.1"
    assert by_name["issue_date"].value == "2026-12-22"
    for field in fields:
        assert field.status == "proposed"
        assert field.extractor == "rules:regex"
        assert field.evidence
        assert verify_evidence(document, field) == []
        span = field.evidence[0]
        assert span.quote == field.value
        block = next(
            block
            for page in document.pages
            for block in page.blocks
            if block.id == span.block_id
        )
        assert block.text[span.start_char : span.end_char] == field.value


def test_missing_required_field_abstains_and_routes_to_review() -> None:
    document = make_document().model_copy(
        update={
            "pages": [
                page.model_copy(
                    update={
                        "blocks": [
                            block
                            for block in page.blocks
                            if not block.text.startswith("Document ID:")
                        ]
                    }
                )
                for page in make_document().pages
            ]
        }
    )

    fields = RegexRulesExtractor().extract(document, DEFAULT_SCHEMA)

    reference = next(field for field in fields if field.name == "reference")
    assert reference.value is None
    assert reference.status == "needs_review"
    assert reference.evidence == []
    assert reference.metadata["reason"] == "missing_evidence"


def test_optional_property_without_rule_is_ignored() -> None:
    schema = copy.deepcopy(DEFAULT_SCHEMA)
    schema["properties"]["notes"] = {"type": "string"}

    names = [field.name for field in RegexRulesExtractor().extract(make_document(), schema)]

    assert "notes" not in names
    assert names == ["reference", "title", "revision", "issue_date"]


def test_missing_rule_for_required_property_raises() -> None:
    schema = copy.deepcopy(DEFAULT_SCHEMA)
    del schema["properties"]["reference"]["x-snail-extract"]

    with pytest.raises(SchemaError):
        RegexRulesExtractor().extract(make_document(), schema)


def test_required_property_must_exist_in_properties() -> None:
    schema = copy.deepcopy(DEFAULT_SCHEMA)
    schema["required"].append("unknown")

    with pytest.raises(SchemaError):
        RegexRulesExtractor().extract(make_document(), schema)


def test_invalid_regex_flag_and_strategy_raise() -> None:
    invalid_flag = copy.deepcopy(DEFAULT_SCHEMA)
    invalid_flag["properties"]["reference"]["x-snail-extract"]["flags"] = "z"
    invalid_pattern = copy.deepcopy(DEFAULT_SCHEMA)
    invalid_pattern["properties"]["reference"]["x-snail-extract"]["pattern"] = "("
    bad_strategy = copy.deepcopy(DEFAULT_SCHEMA)
    bad_strategy["properties"]["reference"]["x-snail-extract"]["strategy"] = "llm"
    empty_pattern = copy.deepcopy(DEFAULT_SCHEMA)
    empty_pattern["properties"]["reference"]["x-snail-extract"]["pattern"] = ""
    no_properties = {"type": "object"}

    for schema in (invalid_flag, invalid_pattern, bad_strategy, empty_pattern, no_properties):
        with pytest.raises(SchemaError):
            RegexRulesExtractor().extract(make_document(), schema)


def test_conflicting_values_require_review_and_keep_all_evidence() -> None:
    document = make_document().model_copy(
        update={
            "pages": [
                page.model_copy(
                    update={
                        "blocks": [
                            *page.blocks,
                            page.blocks[0].model_copy(
                                update={
                                    "id": "block-dup",
                                    "text": "Document ID: SPC-2026-999",
                                }
                            ),
                        ]
                    }
                )
                for page in make_document().pages
            ]
        }
    )

    field = next(
        field
        for field in RegexRulesExtractor().extract(document, DEFAULT_SCHEMA)
        if field.name == "reference"
    )

    assert field.status == "needs_review"
    assert field.value == "SPC-2026-101"
    assert field.metadata["conflict"] is True
    assert field.metadata["candidates"] == ["SPC-2026-101", "SPC-2026-999"]
    assert len(field.evidence) == 2
    assert verify_evidence(document, field) == []
    assert {span.quote for span in field.evidence} == {"SPC-2026-101", "SPC-2026-999"}


def test_group_one_and_whole_match_fallbacks() -> None:
    document = Document(
        source_uri="fixture://groups.pdf",
        filename="groups.pdf",
        media_type="application/pdf",
        sha256="e" * 64,
        page_count=1,
        pages=[
            {
                "number": 1,
                "width": 612,
                "height": 792,
                "blocks": [
                    {"id": "b1", "page_number": 1, "text": "Alpha=42 Beta=77"},
                ],
            }
        ],
    )
    schema = {
        "type": "object",
        "required": ["alpha", "beta"],
        "properties": {
            "alpha": {
                "x-snail-extract": {"strategy": "regex", "pattern": r"Alpha=(\d+)"}
            },
            "beta": {
                "x-snail-extract": {"strategy": "regex", "pattern": r"\d+"}
            },
        },
    }

    fields = RegexRulesExtractor().extract(document, schema)

    assert [(field.name, field.value) for field in fields] == [
        ("alpha", "42"),
        ("beta", "42"),
    ]


def test_load_schema_from_file_and_errors(tmp_path: Path) -> None:
    schema_path = tmp_path / "schema.json"
    custom = copy.deepcopy(DEFAULT_SCHEMA)
    custom["title"] = "Custom"
    schema_path.write_text(json.dumps(custom), encoding="utf-8")

    loaded = load_schema(schema_path)

    assert loaded["title"] == "Custom"
    assert set(loaded) == _SCHEMA_KEYS

    invalid_json = tmp_path / "broken.json"
    invalid_json.write_text("{not json", encoding="utf-8")
    with pytest.raises(SchemaError):
        load_schema(invalid_json)

    non_object = tmp_path / "list.json"
    non_object.write_text("[]", encoding="utf-8")
    with pytest.raises(SchemaError):
        load_schema(non_object)

    with pytest.raises(SchemaError):
        load_schema(tmp_path / "missing.json")


def test_default_schema_copy_is_not_shared() -> None:
    first = load_schema(None)
    first["title"] = "Mutated"

    assert load_schema(None)["title"] == "TechnicalDocument"
