from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

import geo_paper_master
from geo_paper_master.models import (
    Anchor,
    ApprovalRecord,
    ArticleCard,
    ClaimEvidence,
    DocumentManifest,
    ExternalSource,
    ReviewFinding,
    RuleCard,
    SemanticItem,
)

FIXTURE = Path(__file__).parents[1] / "fixtures" / "valid_finding.json"
HASH = "a" * 64
PROMPT_HASH = "b" * 64
NOW = datetime(2026, 8, 5, tzinfo=UTC)


def anchor(**changes: object) -> Anchor:
    data: dict[str, object] = {
        "document_id": "doc-001",
        "source_hash": HASH,
        "parser_version": "engine-1",
        "locator": "section:methods",
        "anchor_type": "section",
        "anchor_precision": "section",
        "section": "Methods",
    }
    data.update(changes)
    return Anchor.model_validate(data)


def manuscript_evidence(**changes: object) -> ClaimEvidence:
    data: dict[str, object] = {
        "evidence_id": "ev-001",
        "origin": "manuscript",
        "claim_type": "method",
        "statement": "The method uses monitored settlement data.",
        "excerpt": "Settlement was monitored daily.",
        "support_status": "supports",
        "confidence": 0.9,
        "anchor": anchor(),
    }
    data.update(changes)
    return ClaimEvidence.model_validate(data)


def semantic(
    label: str,
    claim_type: str = "discussion",
    evidence_id: str = "ev-001",
) -> SemanticItem:
    return SemanticItem(
        label=label,
        claim_type=claim_type,
        statement=f"{label} statement",
        evidence_ids=[evidence_id],
    )


def article_card(**changes: object) -> ArticleCard:
    data: dict[str, object] = {
        "article_id": "article-001",
        "document_id": "doc-001",
        "title": "A geotechnical monitoring study",
        "source_hash": HASH,
        "parser_version": "engine-1",
        "anchors": [anchor()],
        "research_type": semantic("research type"),
        "domain_relevance": semantic("domain relevance"),
        "scientific_questions": [semantic("question", "research_question")],
        "contributions": [semantic("contribution", "contribution")],
        "evidence_chain": [manuscript_evidence()],
        "model_id": "review-model-1",
        "prompt_hash": PROMPT_HASH,
        "generated_at": NOW,
    }
    data.update(changes)
    return ArticleCard.model_validate(data)


def rule_card(**changes: object) -> RuleCard:
    data: dict[str, object] = {
        "rule_id": "rule-001",
        "title": "Trace parameter sources",
        "rule_type": "EMPIRICAL",
        "research_types": ["field-monitoring"],
        "claim": "Parameters need traceable sources.",
        "rationale": "Evidence provenance is reviewable.",
        "support_count": 3,
        "counterexample_count": 0,
        "journal_count": 2,
        "year_start": 2020,
        "year_end": 2026,
        "supporting_dois": ["10.1000/example"],
        "confidence": 0.8,
        "review_rationale": "Candidate awaiting host review.",
        "reviewer": "reviewer-1",
    }
    data.update(changes)
    return RuleCard.model_validate(data)


def test_document_manifest_validity_timezone_and_public_path_boundary() -> None:
    manifest = DocumentManifest(
        document_id="doc-001",
        source_label="paper.pdf",
        source_hash=HASH,
        format="pdf",
        parse_engine="manual-fixture",
        parse_status="partial",
        parser_version="engine-1",
        text_coverage=0.75,
        page_count=12,
        created_at=NOW,
        warnings=["OCR pending"],
    )
    assert manifest.source_label == "paper.pdf"
    with pytest.raises(ValidationError, match="source_path"):
        DocumentManifest.model_validate(
            {**manifest.model_dump(), "source_path": "C:/private/paper.pdf"}
        )
    with pytest.raises(ValidationError, match="timezone"):
        DocumentManifest.model_validate(
            {**manifest.model_dump(), "created_at": NOW.replace(tzinfo=None)}
        )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"anchor_type": "bbox", "bbox": None}, "bbox"),
        ({"anchor_type": "line", "line_index": None}, "line_index"),
        ({"anchor_precision": "paragraph", "paragraph_index": None}, "paragraph_index"),
        ({"anchor_precision": "block", "block_index": None}, "block_index"),
        (
            {"anchor_type": "bbox", "bbox": (2, 1, 1, 3), "page_number": 1, "block_index": 0},
            "ordered",
        ),
        (
            {
                "anchor_type": "bbox",
                "bbox": (0, 0, float("inf"), 1),
                "page_number": 1,
                "block_index": 0,
            },
            "finite",
        ),
        ({"anchor_type": "page", "page_number": 0}, "greater than or equal"),
        ({"paragraph_index": -1}, "greater than or equal"),
    ],
)
def test_anchor_validates_structural_requirements(changes: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        anchor(**changes)


def test_claim_evidence_enforces_origin_dependencies() -> None:
    assert manuscript_evidence().anchor is not None
    source = ExternalSource(
        source_id="ext-1",
        source_label="standard",
        doi="10.1000/standard",
        accessed_at=NOW,
        verification_status="VERIFIED",
    )
    external = ClaimEvidence(
        evidence_id="ext-ev",
        origin="external_source",
        claim_type="conclusion",
        statement="The standard is cited.",
        excerpt="See standard X.",
        support_status="supports",
        confidence=0.8,
        external_source=source,
        linked_claim_ids=["claim-1"],
    )
    assert external.external_source is source
    with pytest.raises(ValidationError, match="requires an Anchor"):
        manuscript_evidence(anchor=None)
    with pytest.raises(ValidationError, match="requires an ExternalSource"):
        ClaimEvidence(
            evidence_id="bad-ext",
            origin="external_source",
            claim_type="conclusion",
            statement="x",
            excerpt="x",
            support_status="supports",
            confidence=0.5,
        )
    with pytest.raises(ValidationError, match="linked_evidence_ids"):
        ClaimEvidence(
            evidence_id="bad-model",
            origin="model_inference",
            claim_type="discussion",
            statement="x",
            excerpt="x",
            support_status="not_verified",
            confidence=0.5,
        )


def test_review_finding_fixture_and_statuses_are_validated() -> None:
    finding = ReviewFinding.model_validate(json.loads(FIXTURE.read_text(encoding="utf-8")))
    assert finding.status == "UNSUPPORTED"
    finding.status = "OCR_REQUIRED"
    assert finding.status == "OCR_REQUIRED"
    with pytest.raises(ValidationError):
        ReviewFinding.model_validate({**finding.model_dump(), "status": "open"})


def test_article_card_requires_known_evidence_and_matching_anchor() -> None:
    assert article_card().research_type.evidence_ids == ["ev-001"]
    with pytest.raises(ValidationError, match="unknown evidence"):
        article_card(contributions=[semantic("unsupported", "contribution", "unknown")])
    with pytest.raises(ValidationError, match="card document_id"):
        article_card(anchors=[anchor(document_id="other-document")])
    with pytest.raises(ValidationError, match="timezone"):
        article_card(generated_at=NOW.replace(tzinfo=None))


def test_article_card_enforces_cross_record_evidence_and_anchor_integrity() -> None:
    model_evidence = ClaimEvidence(
        evidence_id="ev-002",
        origin="model_inference",
        claim_type="discussion",
        statement="Inference based on the manuscript evidence.",
        excerpt="Derived from ev-001.",
        support_status="partially_supports",
        confidence=0.6,
        linked_evidence_ids=["ev-001"],
    )
    card = article_card(evidence_chain=[manuscript_evidence(), model_evidence])
    assert card.evidence_chain[1] == model_evidence
    with pytest.raises(ValidationError, match="globally unique"):
        article_card(evidence_chain=[manuscript_evidence(), manuscript_evidence()])
    with pytest.raises(ValidationError, match="linked_evidence_ids"):
        invalid_model_evidence = model_evidence.model_copy(
            update={"linked_evidence_ids": ["missing"]}
        )
        article_card(evidence_chain=[manuscript_evidence(), invalid_model_evidence])
    with pytest.raises(ValidationError, match="research_question"):
        article_card(scientific_questions=[semantic("question", "discussion")])
    with pytest.raises(ValidationError, match="contribution"):
        article_card(contributions=[semantic("contribution", "discussion")])
    with pytest.raises(ValidationError, match="source_hash"):
        article_card(evidence_chain=[manuscript_evidence(anchor=anchor(source_hash="c" * 64))])
    mismatched_finding = ReviewFinding(
        finding_id="finding-anchor-mismatch",
        module="provenance",
        claim="Claim needs an anchor.",
        excerpt="Excerpt.",
        severity="NOTE",
        status="NOT_CHECKED",
        evidence=[manuscript_evidence(evidence_id="finding-ev")],
        manuscript_anchor=anchor(document_id="other-document"),
        confidence=0.5,
        rejection_risk=0.0,
        recommendation="Check the source.",
    )
    with pytest.raises(ValidationError, match="card document_id"):
        article_card(findings=[mismatched_finding])


@pytest.mark.parametrize(
    ("anchor_changes", "message"),
    [
        ({"document_id": "other-document"}, "card document_id"),
        ({"source_hash": "c" * 64}, "source_hash and parser_version"),
        ({"parser_version": "engine-other"}, "source_hash and parser_version"),
    ],
)
def test_article_card_rejects_finding_evidence_anchor_identity_mismatch(
    anchor_changes: dict[str, object], message: str
) -> None:
    finding = ReviewFinding(
        finding_id="finding-evidence-anchor-mismatch",
        module="provenance",
        claim="Claim needs a matching evidence anchor.",
        excerpt="Excerpt.",
        severity="NOTE",
        status="NOT_CHECKED",
        evidence=[
            manuscript_evidence(
                evidence_id="finding-evidence",
                anchor=anchor(**anchor_changes),
            )
        ],
        confidence=0.5,
        rejection_risk=0.0,
        recommendation="Check the source.",
    )
    with pytest.raises(ValidationError, match=message):
        article_card(findings=[finding])


def test_rule_card_counts_years_dois_and_illegal_promotion() -> None:
    assert rule_card().support_count == 3
    with pytest.raises(ValidationError, match="ApprovalRecord"):
        rule_card(lifecycle="approved")
    with pytest.raises(ValidationError, match="deduplicated"):
        rule_card(supporting_dois=["10.1000/A", "10.1000/a"])
    assert rule_card(supporting_dois=["https://doi.org/10.1000/Example"]).supporting_dois == [
        "10.1000/example"
    ]
    with pytest.raises(ValidationError, match="year_start"):
        rule_card(year_start=2027, year_end=2026)
    with pytest.raises(ValidationError, match="greater than or equal"):
        rule_card(journal_count=-1)
    with pytest.raises(ValidationError):
        rule_card(rule_type="traceability")
    with pytest.raises(ValidationError, match="EMPIRICAL"):
        rule_card(support_count=0)
    with pytest.raises(ValidationError, match="EMPIRICAL"):
        rule_card(supporting_dois=[])
    with pytest.raises(ValidationError, match="EMPIRICAL"):
        rule_card(journal_count=0)
    with pytest.raises(ValidationError, match="NORMATIVE"):
        rule_card(rule_type="NORMATIVE")
    normative_source = ExternalSource(
        source_id="standard-1",
        source_label="verified standard",
        doi="10.1000/standard",
        accessed_at=NOW,
        verification_status="VERIFIED",
    )
    normative_evidence = ClaimEvidence(
        evidence_id="normative-ev",
        origin="external_source",
        claim_type="conclusion",
        statement="The source supports the normative requirement.",
        excerpt="Verified requirement.",
        support_status="supports",
        confidence=0.8,
        external_source=normative_source,
    )
    assert rule_card(rule_type="NORMATIVE", evidence=[normative_evidence]).rule_type == "NORMATIVE"
    with pytest.raises(ValidationError, match="HEURISTIC"):
        rule_card(rule_type="HEURISTIC")
    assert rule_card(rule_type="HEURISTIC", heuristic_disclosure=True).heuristic_disclosure


def test_external_source_requires_auditable_retrieval_metadata() -> None:
    source = ExternalSource(
        source_id="ext-1",
        source_label="journal article",
        url="https://example.org/article",
        accessed_at=NOW,
        verification_status="NOT_VERIFIED",
    )
    assert source.verification_status == "NOT_VERIFIED"
    with pytest.raises(ValidationError, match="timezone"):
        ExternalSource.model_validate(
            {**source.model_dump(), "accessed_at": NOW.replace(tzinfo=None)}
        )
    with pytest.raises(ValidationError, match="at least one"):
        ExternalSource(
            source_id="ext-2",
            source_label="untraceable source",
            accessed_at=NOW,
            verification_status="NOT_VERIFIED",
        )


def test_approval_record_is_audit_only_and_package_exports_no_activation_capability() -> None:
    record = ApprovalRecord(
        approval_id="approval-1",
        rule_id="rule-001",
        actor_type="user",
        approved_by="reviewer",
        approved_at=NOW,
        confirmation_event_id="host-event-001",
        confirmation_source="host-ui",
    )
    assert record.decision == "approved"
    assert "active" not in record.model_dump()
    assert not hasattr(geo_paper_master, "approval_is_effective")
    assert "confirmation_token" not in ApprovalRecord.model_fields
    assert "confirmation_token" not in ApprovalRecord.model_json_schema()["properties"]


@pytest.mark.parametrize(
    "field,value",
    [("document_id", "   "), ("source_hash", "z" * 64), ("text_coverage", 1.1)],
)
def test_blank_hash_and_confidence_rejected(field: str, value: object) -> None:
    data: dict[str, object] = {
        "document_id": "doc-001",
        "source_label": "paper.pdf",
        "source_hash": HASH,
        "format": "pdf",
        "parse_engine": "fixture",
        "parse_status": "parsed",
        "parser_version": "v1",
        "text_coverage": 1.0,
        "page_count": 1,
        "created_at": NOW,
    }
    data[field] = value
    with pytest.raises(ValidationError):
        DocumentManifest.model_validate(data)


def test_document_manifest_accepts_ocr_required_status() -> None:
    manifest = DocumentManifest(
        document_id="doc-ocr",
        source_label="scan.pdf",
        source_hash=HASH,
        format="pdf",
        parse_engine="fixture",
        parse_status="ocr_required",
        parser_version="v1",
        text_coverage=0.0,
        page_count=1,
        created_at=NOW,
    )
    assert manifest.parse_status == "ocr_required"
