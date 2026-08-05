from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from geo_paper_master.models import ReviewFinding
from geo_paper_master.schema_export import SCHEMA_MODELS, export_schemas, schema_for


def test_export_is_deterministic_and_all_schemas_self_validate(tmp_path: Path) -> None:
    first = export_schemas(tmp_path / "first")
    second = export_schemas(tmp_path / "second")
    assert [path.name for path in first] == [path.name for path in second]
    assert [path.read_bytes() for path in first] == [
        (tmp_path / "second" / path.name).read_bytes() for path in first
    ]
    assert {path.stem.removesuffix(".schema") for path in first} == set(SCHEMA_MODELS)
    for name in SCHEMA_MODELS:
        Draft202012Validator.check_schema(schema_for(name))


def test_review_finding_schema_validates_fixture() -> None:
    fixture_path = Path(__file__).parents[1] / "fixtures" / "valid_finding.json"
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert not list(Draft202012Validator(schema_for("review_finding")).iter_errors(payload))


def test_jsonl_roundtrip_preserves_public_finding() -> None:
    fixture_path = Path(__file__).parents[1] / "fixtures" / "valid_finding.json"
    finding = ReviewFinding.model_validate_json(fixture_path.read_text(encoding="utf-8"))
    jsonl = finding.model_dump_json() + "\n"
    parsed = [ReviewFinding.model_validate_json(line) for line in jsonl.splitlines()]
    assert parsed == [finding]


def test_stage2a_schema_includes_frozen_exchange_fields_and_mixed_citation_style() -> None:
    rendered = json.dumps(schema_for("parsed_document"), sort_keys=True)
    assert '"mixed"' in rendered
    for field in ("normalized_label", "detection_method", "parse_confidence", "format_signature"):
        assert field in rendered
    assert "rules_version" in json.dumps(schema_for("sanity_report"), sort_keys=True)
