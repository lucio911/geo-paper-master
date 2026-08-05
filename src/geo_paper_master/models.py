"""Stage 1 provenance contracts; they do not parse documents or approve rules."""

from __future__ import annotations

import math
import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

SchemaVersion = Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$")]
Sha256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
NonEmptyText = Annotated[str, Field(min_length=1, pattern=r"\S")]
Confidence = Annotated[float, Field(ge=0, le=1)]
NonNegativeInt = Annotated[int, Field(ge=0)]
PositiveInt = Annotated[int, Field(ge=1)]


class ContractModel(BaseModel):
    """Reject unknown fields and require explicitly declared provenance."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class EvidenceOrigin(StrEnum):
    MANUSCRIPT = "manuscript"
    EXTERNAL_SOURCE = "external_source"
    MODEL_INFERENCE = "model_inference"
    RULE = "rule"


class ClaimType(StrEnum):
    RESEARCH_QUESTION = "research_question"
    HYPOTHESIS = "hypothesis"
    CONTRIBUTION = "contribution"
    METHOD = "method"
    DATA = "data"
    RESULT = "result"
    DISCUSSION = "discussion"
    CONCLUSION = "conclusion"


class ExternalVerificationStatus(StrEnum):
    VERIFIED = "VERIFIED"
    PARTIAL = "PARTIAL"
    NOT_VERIFIED = "NOT_VERIFIED"
    INACCESSIBLE = "INACCESSIBLE"
    RETRACTED = "RETRACTED"


class RuleType(StrEnum):
    NORMATIVE = "NORMATIVE"
    EMPIRICAL = "EMPIRICAL"
    HEURISTIC = "HEURISTIC"


class AnchorPrecision(StrEnum):
    DOCUMENT = "document"
    PAGE = "page"
    SECTION = "section"
    PARAGRAPH = "paragraph"
    SENTENCE = "sentence"
    SPAN = "span"
    BLOCK = "block"


class AnchorType(StrEnum):
    SECTION = "section"
    SUBSECTION = "subsection"
    PARAGRAPH = "paragraph"
    LINE = "line"
    PAGE = "page"
    BLOCK = "block"
    BBOX = "bbox"


class DocumentManifest(ContractModel):
    """Public document identity; a local ``source_path`` is intentionally absent."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, frozen=True)

    schema_version: SchemaVersion = "1.0.0"
    document_id: NonEmptyText
    source_label: NonEmptyText
    source_hash: Sha256
    format: Literal["pdf", "docx", "txt", "md", "tex", "html", "unknown"]
    parse_engine: NonEmptyText
    parse_status: Literal["not_run", "parsed", "partial", "ocr_required", "failed"]
    parser_version: NonEmptyText
    text_coverage: Confidence
    page_count: NonNegativeInt
    created_at: datetime
    warnings: tuple[NonEmptyText, ...] = ()

    @field_validator("created_at")
    @classmethod
    def created_at_must_include_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must include a timezone offset")
        return value


class Anchor(ContractModel):
    """A locator stable only for the same source hash and parser version."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, frozen=True)

    schema_version: SchemaVersion = "1.0.0"
    document_id: NonEmptyText
    source_hash: Sha256
    parser_version: NonEmptyText
    locator: NonEmptyText
    anchor_type: AnchorType
    anchor_precision: AnchorPrecision
    section: NonEmptyText | None = None
    subsection: NonEmptyText | None = None
    paragraph_index: NonNegativeInt | None = None
    line_index: NonNegativeInt | None = None
    page_number: PositiveInt | None = None
    block_index: NonNegativeInt | None = None
    bbox: tuple[float, float, float, float] | None = None
    quoted_text: str | None = None

    @model_validator(mode="after")
    def validate_structure(self) -> Anchor:
        requirements: dict[AnchorType, tuple[str, ...]] = {
            AnchorType.SECTION: ("section",),
            AnchorType.SUBSECTION: ("section", "subsection"),
            AnchorType.PARAGRAPH: ("paragraph_index",),
            AnchorType.LINE: ("line_index",),
            AnchorType.PAGE: ("page_number",),
            AnchorType.BLOCK: ("block_index",),
            AnchorType.BBOX: ("page_number", "block_index", "bbox"),
        }
        missing = [name for name in requirements[self.anchor_type] if getattr(self, name) is None]
        if missing:
            raise ValueError(f"anchor_type {self.anchor_type} requires: {', '.join(missing)}")
        precision_requirements: dict[AnchorPrecision, tuple[str, ...]] = {
            AnchorPrecision.DOCUMENT: (),
            AnchorPrecision.PAGE: ("page_number",),
            AnchorPrecision.SECTION: ("section",),
            AnchorPrecision.PARAGRAPH: ("paragraph_index",),
            AnchorPrecision.SENTENCE: ("paragraph_index",),
            AnchorPrecision.SPAN: ("line_index",),
            AnchorPrecision.BLOCK: ("block_index",),
        }
        missing_precision = [
            name
            for name in precision_requirements[self.anchor_precision]
            if getattr(self, name) is None
        ]
        if missing_precision:
            raise ValueError(
                f"anchor_precision {self.anchor_precision} requires: {', '.join(missing_precision)}"
            )
        if self.bbox is not None:
            x0, y0, x1, y1 = self.bbox
            if not all(math.isfinite(value) for value in self.bbox):
                raise ValueError("bbox coordinates must be finite")
            if x0 > x1 or y0 > y1:
                raise ValueError("bbox must be ordered as x0, y0, x1, y1")
        return self


class ExternalSource(ContractModel):
    schema_version: SchemaVersion = "1.0.0"
    source_id: NonEmptyText
    source_label: NonEmptyText
    doi: NonEmptyText | None = None
    source_hash: Sha256 | None = None
    url: HttpUrl | None = None
    accessed_at: datetime
    verification_status: ExternalVerificationStatus

    @field_validator("accessed_at")
    @classmethod
    def accessed_at_must_include_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("accessed_at must include a timezone offset")
        return value

    @model_validator(mode="after")
    def require_retrieval_identity(self) -> ExternalSource:
        if self.doi is None and self.url is None and self.source_hash is None:
            raise ValueError("external source requires at least one of doi, url, or source_hash")
        return self


class ClaimEvidence(ContractModel):
    schema_version: SchemaVersion = "1.0.0"
    evidence_id: NonEmptyText
    origin: EvidenceOrigin
    claim_type: ClaimType
    statement: NonEmptyText
    excerpt: NonEmptyText
    support_status: Literal["supports", "partially_supports", "contradicts", "not_verified"]
    confidence: Confidence
    anchor: Anchor | None = None
    external_source: ExternalSource | None = None
    linked_claim_ids: list[NonEmptyText] = Field(default_factory=list)
    linked_evidence_ids: list[NonEmptyText] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_origin_requirements(self) -> ClaimEvidence:
        if self.origin is EvidenceOrigin.MANUSCRIPT and self.anchor is None:
            raise ValueError("manuscript evidence requires an Anchor")
        if self.origin is EvidenceOrigin.EXTERNAL_SOURCE and self.external_source is None:
            raise ValueError("external_source evidence requires an ExternalSource")
        if self.origin is EvidenceOrigin.MODEL_INFERENCE and not self.linked_evidence_ids:
            raise ValueError("model_inference requires linked_evidence_ids")
        return self


class ReviewFinding(ContractModel):
    schema_version: SchemaVersion = "1.0.0"
    finding_id: NonEmptyText
    module: NonEmptyText
    claim: NonEmptyText
    excerpt: NonEmptyText
    severity: Literal["BLOCKER", "MAJOR", "MINOR", "NOTE"]
    status: Literal[
        "SUPPORTED",
        "PARTIAL",
        "UNSUPPORTED",
        "NOT_VERIFIED",
        "NOT_CHECKED",
        "OCR_REQUIRED",
        "INCONCLUSIVE",
    ]
    evidence: list[ClaimEvidence] = Field(min_length=1)
    manuscript_anchor: Anchor | None = None
    external_sources: list[ExternalSource] = Field(default_factory=list)
    confidence: Confidence
    rejection_risk: Confidence
    recommendation: NonEmptyText
    resolution_status: Literal["OPEN", "RESOLVED", "DISMISSED"] = "OPEN"


class SemanticItem(ContractModel):
    """A generated semantic statement with explicit links into an evidence chain."""

    label: NonEmptyText
    claim_type: ClaimType
    statement: NonEmptyText
    evidence_ids: list[NonEmptyText] = Field(min_length=1)


class ArticleCard(ContractModel):
    schema_version: SchemaVersion = "1.0.0"
    article_id: NonEmptyText
    document_id: NonEmptyText
    title: NonEmptyText
    source_hash: Sha256
    parser_version: NonEmptyText
    anchors: list[Anchor] = Field(default_factory=list)
    findings: list[ReviewFinding] = Field(default_factory=list)
    research_type: SemanticItem
    domain_relevance: SemanticItem
    scientific_questions: list[SemanticItem] = Field(min_length=1)
    contributions: list[SemanticItem] = Field(min_length=1)
    evidence_chain: list[ClaimEvidence] = Field(min_length=1)
    methodology_features: list[SemanticItem] = Field(default_factory=list)
    calibration_validation_sensitivity: list[SemanticItem] = Field(default_factory=list)
    limitations: list[SemanticItem] = Field(default_factory=list)
    overclaim_candidates: list[SemanticItem] = Field(default_factory=list)
    figure_citation_features: list[SemanticItem] = Field(default_factory=list)
    model_id: NonEmptyText
    prompt_hash: Sha256
    generated_at: datetime

    @field_validator("generated_at")
    @classmethod
    def generated_at_must_include_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must include a timezone offset")
        return value

    @model_validator(mode="after")
    def validate_evidence_references_and_anchors(self) -> ArticleCard:
        evidence_ids = [item.evidence_id for item in self.evidence_chain]
        all_evidence = [*self.evidence_chain]
        for finding in self.findings:
            all_evidence.extend(finding.evidence)
        all_evidence_ids = [item.evidence_id for item in all_evidence]
        if len(all_evidence_ids) != len(set(all_evidence_ids)):
            raise ValueError("ArticleCard evidence_id values must be globally unique")
        evidence_id_set = set(evidence_ids)
        semantic_items = [self.research_type, self.domain_relevance]
        semantic_items.extend(self.scientific_questions)
        semantic_items.extend(self.contributions)
        semantic_items.extend(self.methodology_features)
        semantic_items.extend(self.calibration_validation_sensitivity)
        semantic_items.extend(self.limitations)
        semantic_items.extend(self.overclaim_candidates)
        semantic_items.extend(self.figure_citation_features)
        unknown_evidence = {
            evidence_id
            for item in semantic_items
            for evidence_id in item.evidence_ids
            if evidence_id not in evidence_id_set
        }
        if unknown_evidence:
            raise ValueError(
                f"semantic items reference unknown evidence: {sorted(unknown_evidence)}"
            )
        if any(
            item.claim_type is not ClaimType.RESEARCH_QUESTION for item in self.scientific_questions
        ):
            raise ValueError("scientific_questions must use claim_type research_question")
        if any(item.claim_type is not ClaimType.CONTRIBUTION for item in self.contributions):
            raise ValueError("contributions must use claim_type contribution")
        for evidence in all_evidence:
            unknown_links = set(evidence.linked_evidence_ids) - evidence_id_set
            if unknown_links:
                raise ValueError(
                    f"linked_evidence_ids must reference evidence_chain: {sorted(unknown_links)}"
                )
        anchors = [*self.anchors]
        for evidence in self.evidence_chain:
            if evidence.anchor is not None:
                anchors.append(evidence.anchor)
        for finding in self.findings:
            if finding.manuscript_anchor is not None:
                anchors.append(finding.manuscript_anchor)
            for evidence in finding.evidence:
                if evidence.anchor is not None:
                    anchors.append(evidence.anchor)
        for anchor in anchors:
            if anchor.document_id != self.document_id:
                raise ValueError("ArticleCard anchors must use the card document_id")
            if (
                anchor.source_hash != self.source_hash
                or anchor.parser_version != self.parser_version
            ):
                raise ValueError("ArticleCard anchors must match source_hash and parser_version")
        return self


RuleLifecycle = Literal["candidate", "model_reviewed", "rejected", "deprecated"]


class RuleCard(ContractModel):
    """A draft rule; this package intentionally provides no activation mechanism."""

    schema_version: SchemaVersion = "1.0.0"
    rule_id: NonEmptyText
    title: NonEmptyText
    rule_type: RuleType
    research_types: list[NonEmptyText] = Field(min_length=1)
    claim: NonEmptyText
    lifecycle: RuleLifecycle = "candidate"
    rationale: NonEmptyText
    support_count: NonNegativeInt
    counterexample_count: NonNegativeInt
    journal_count: NonNegativeInt
    year_start: Annotated[int, Field(ge=1600, le=3000)]
    year_end: Annotated[int, Field(ge=1600, le=3000)]
    supporting_dois: list[NonEmptyText] = Field(default_factory=list)
    confidence: Confidence
    review_rationale: NonEmptyText
    reviewer: NonEmptyText
    heuristic_disclosure: bool = False
    evidence: list[ClaimEvidence] = Field(default_factory=list)

    @field_validator("lifecycle", mode="before")
    @classmethod
    def reject_approval_state(cls, value: object) -> object:
        if value == "approved":
            raise ValueError("RuleCard cannot be approved; create an ApprovalRecord instead")
        return value

    @field_validator("supporting_dois", mode="before")
    @classmethod
    def normalize_dois(cls, values: object) -> object:
        if not isinstance(values, list):
            return values
        normalized: list[str] = []
        for value in values:
            if not isinstance(value, str):
                raise ValueError("supporting_dois must contain strings")
            doi = value.strip()
            for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
                if doi.casefold().startswith(prefix):
                    doi = doi[len(prefix) :]
                    break
            doi = doi.casefold()
            if re.fullmatch(r"10\.\d{4,9}/\S+", doi) is None:
                raise ValueError("supporting_dois must contain basic DOI values")
            normalized.append(doi)
        if len(normalized) != len(set(normalized)):
            raise ValueError("supporting_dois must be deduplicated")
        return normalized

    @model_validator(mode="after")
    def validate_year_range(self) -> RuleCard:
        if self.year_start > self.year_end:
            raise ValueError("year_start must not exceed year_end")
        if self.rule_type is RuleType.EMPIRICAL:
            if self.support_count == 0 or not self.supporting_dois or self.journal_count == 0:
                raise ValueError(
                    "EMPIRICAL rules require support_count > 0, supporting_dois, "
                    "and journal_count >= 1"
                )
        if self.rule_type is RuleType.NORMATIVE:
            has_verified_external = any(
                evidence.origin is EvidenceOrigin.EXTERNAL_SOURCE
                and evidence.external_source is not None
                and evidence.external_source.verification_status
                in {ExternalVerificationStatus.VERIFIED, ExternalVerificationStatus.PARTIAL}
                for evidence in self.evidence
            )
            if not has_verified_external:
                raise ValueError(
                    "NORMATIVE rules require VERIFIED or PARTIAL external_source evidence"
                )
        if self.rule_type is RuleType.HEURISTIC and not self.heuristic_disclosure:
            raise ValueError("HEURISTIC rules require heuristic_disclosure=True")
        return self


class ApprovalRecord(ContractModel):
    """Audits a user decision; schema/CLI validation cannot activate a rule."""

    schema_version: SchemaVersion = "1.0.0"
    approval_id: NonEmptyText
    rule_id: NonEmptyText
    actor_type: Literal["user"]
    approved_by: NonEmptyText
    approved_at: datetime
    confirmation_event_id: NonEmptyText
    confirmation_source: NonEmptyText
    decision: Literal["approved", "withdrawn"] = "approved"
    note: str | None = None

    @field_validator("approved_at")
    @classmethod
    def approved_at_must_include_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("approved_at must include a timezone offset")
        return value


class FrozenContractModel(ContractModel):
    """Immutable Stage 2 interchange records with no hidden mutation path."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class ParsedBlock(FrozenContractModel):
    block_id: NonEmptyText
    block_type: Literal[
        "heading", "paragraph", "caption", "table_cell", "reference", "code", "other"
    ]
    text: NonEmptyText
    anchor: Anchor
    heading_level: NonNegativeInt | None = None
    parent_section_id: NonEmptyText | None = None


class ObjectDefinition(FrozenContractModel):
    object_id: NonEmptyText
    object_type: Literal["figure", "table"]
    label: NonEmptyText
    normalized_label: NonEmptyText
    detection_method: NonEmptyText
    confidence: Confidence
    anchor: Anchor
    caption: str | None = None


class ObjectReference(FrozenContractModel):
    reference_id: NonEmptyText
    object_type: Literal["figure", "table"]
    label: NonEmptyText
    normalized_label: NonEmptyText
    text: NonEmptyText
    raw_text: NonEmptyText
    anchor: Anchor


class CitationOccurrence(FrozenContractModel):
    citation_id: NonEmptyText
    reference_keys: tuple[NonEmptyText, ...] = Field(min_length=1)
    text: NonEmptyText
    anchor: Anchor
    citation_style: Literal["numeric", "author_year", "unknown"]
    parse_confidence: Confidence


class ReferenceEntry(FrozenContractModel):
    reference_key: NonEmptyText
    raw_text: NonEmptyText
    anchor: Anchor
    reference_style: NonEmptyText
    numeric_index: PositiveInt | None = None
    author_key: NonEmptyText | None = None
    year: Annotated[int, Field(ge=1600, le=3000)] | None = None
    year_suffix: NonEmptyText | None = None
    doi: NonEmptyText | None = None
    format_signature: NonEmptyText
    parse_confidence: Confidence


class ParseWarning(FrozenContractModel):
    code: NonEmptyText
    message: NonEmptyText
    anchor: Anchor | None = None
    severity: Literal["NOTE", "WARNING", "ERROR"] = "WARNING"


class ParsedDocument(FrozenContractModel):
    schema_version: SchemaVersion = "1.0.0"
    manifest: DocumentManifest
    blocks: tuple[ParsedBlock, ...] = ()
    definitions: tuple[ObjectDefinition, ...] = ()
    references: tuple[ObjectReference, ...] = ()
    citations: tuple[CitationOccurrence, ...] = ()
    reference_entries: tuple[ReferenceEntry, ...] = ()
    reference_section_anchor: Anchor | None = None
    citation_style: Literal["numeric", "author_year", "mixed", "unknown"] = "unknown"
    warnings: tuple[ParseWarning, ...] = ()

    @model_validator(mode="after")
    def validate_anchor_identity(self) -> ParsedDocument:
        anchors = [block.anchor for block in self.blocks]
        anchors.extend(item.anchor for item in self.definitions)
        anchors.extend(item.anchor for item in self.references)
        anchors.extend(item.anchor for item in self.citations)
        anchors.extend(item.anchor for item in self.reference_entries)
        anchors.extend(warning.anchor for warning in self.warnings if warning.anchor is not None)
        if self.reference_section_anchor is not None:
            anchors.append(self.reference_section_anchor)
        for anchor in anchors:
            if (
                anchor.document_id != self.manifest.document_id
                or anchor.source_hash != self.manifest.source_hash
                or anchor.parser_version != self.manifest.parser_version
            ):
                raise ValueError("parsed-document anchors must match manifest identity")
        return self


class SanityRunStatus(StrEnum):
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    NOT_CHECKED = "NOT_CHECKED"
    OCR_REQUIRED = "OCR_REQUIRED"
    FAILED = "FAILED"


class SanityReport(FrozenContractModel):
    """Finding-only structural checks, never an approval or a semantic verdict."""

    schema_version: SchemaVersion = "1.0.0"
    document_id: NonEmptyText
    source_hash: Sha256
    parser_version: NonEmptyText
    rules_version: NonEmptyText
    rules: tuple[NonEmptyText, ...] = ()
    status: SanityRunStatus
    finding_count: NonNegativeInt
    findings: tuple[ReviewFinding, ...] = ()
    warnings: tuple[ParseWarning, ...] = ()

    @model_validator(mode="after")
    def validate_finding_count(self) -> SanityReport:
        if self.finding_count != len(self.findings):
            raise ValueError("finding_count must equal the number of findings")
        anchors: list[Anchor] = []
        for finding in self.findings:
            if finding.manuscript_anchor is not None:
                anchors.append(finding.manuscript_anchor)
            anchors.extend(item.anchor for item in finding.evidence if item.anchor is not None)
        anchors.extend(warning.anchor for warning in self.warnings if warning.anchor is not None)
        for anchor in anchors:
            if (
                anchor.document_id != self.document_id
                or anchor.source_hash != self.source_hash
                or anchor.parser_version != self.parser_version
            ):
                raise ValueError("sanity-report anchors must match report identity")
        return self
