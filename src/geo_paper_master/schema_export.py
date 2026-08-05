"""Deterministic JSON Schema export for public Stage 1 and frozen Stage 2A models."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TypeAlias

from pydantic import BaseModel

from .models import (
    Anchor,
    ApprovalRecord,
    ArticleCard,
    CitationOccurrence,
    ClaimEvidence,
    DocumentManifest,
    ExternalSource,
    ObjectDefinition,
    ObjectReference,
    ParsedBlock,
    ParsedDocument,
    ParseWarning,
    ReferenceEntry,
    ReviewFinding,
    RuleCard,
    SanityReport,
)

ModelType: TypeAlias = type[BaseModel]

SCHEMA_MODELS: dict[str, ModelType] = {
    "anchor": Anchor,
    "approval_record": ApprovalRecord,
    "article_card": ArticleCard,
    "citation_occurrence": CitationOccurrence,
    "claim_evidence": ClaimEvidence,
    "document_manifest": DocumentManifest,
    "external_source": ExternalSource,
    "object_definition": ObjectDefinition,
    "object_reference": ObjectReference,
    "parse_warning": ParseWarning,
    "parsed_block": ParsedBlock,
    "parsed_document": ParsedDocument,
    "reference_entry": ReferenceEntry,
    "review_finding": ReviewFinding,
    "rule_card": RuleCard,
    "sanity_report": SanityReport,
}


def schema_for(model_name: str) -> dict[str, object]:
    """Return one schema, or raise KeyError with a stable selection message."""
    try:
        return SCHEMA_MODELS[model_name].model_json_schema()
    except KeyError as error:
        choices = ", ".join(sorted(SCHEMA_MODELS))
        raise KeyError(f"unknown model '{model_name}'; choose one of: {choices}") from error


def export_schemas(output_dir: Path) -> list[Path]:
    """Write canonical JSON for every public model and return paths in name order."""
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name in sorted(SCHEMA_MODELS):
        path = output_dir / f"{name}.schema.json"
        rendered = json.dumps(schema_for(name), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        path.write_text(rendered, encoding="utf-8")
        written.append(path)
    return written
