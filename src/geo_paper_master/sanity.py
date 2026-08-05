"""Deterministic Stage 2C structural checks for frozen local parse artifacts."""

from __future__ import annotations

from collections import defaultdict
from hashlib import sha256
from typing import Literal, TypeVar

from .models import (
    Anchor,
    ClaimEvidence,
    ClaimType,
    EvidenceOrigin,
    ObjectDefinition,
    ObjectReference,
    ParsedDocument,
    ParseWarning,
    ReferenceEntry,
    ReviewFinding,
    SanityReport,
    SanityRunStatus,
)

_RULES = (
    "REFERENCE_WITHOUT_DEFINITION",
    "DEFINITION_NOT_REFERENCED",
    "DUPLICATE_DEFINITION",
    "NUMBER_SEQUENCE_GAP",
    "OBJECT_REFERENCE_BEFORE_DEFINITION",
    "CITATION_WITHOUT_REFERENCE",
    "REFERENCE_NOT_CITED",
    "DUPLICATE_REFERENCE_NUMBER",
    "DUPLICATE_AUTHOR_YEAR_KEY",
    "REFERENCES_SECTION_MISSING",
    "MIXED_CITATION_STYLE",
    "CITATION_RANGE_TOO_LARGE",
    "AUTHOR_YEAR_MATCH_AMBIGUOUS",
    "BRACKET_CITATION_AMBIGUOUS",
    "REFERENCE_ENTRY_PARSE_INCONCLUSIVE",
)
RULES_VERSION = "stage2c-rules-1"
_ObjectItem = TypeVar("_ObjectItem", ObjectDefinition, ObjectReference)


def run_sanity_checks(document: ParsedDocument) -> SanityReport:
    """Emit only deterministic structural anomalies, never semantic conclusions or PASSes."""
    parse_status = document.manifest.parse_status
    if parse_status == "ocr_required":
        return _degraded_report(document, SanityRunStatus.OCR_REQUIRED)
    if parse_status == "failed":
        return _degraded_report(document, SanityRunStatus.FAILED)
    if parse_status == "not_run":
        return _degraded_report(document, SanityRunStatus.NOT_CHECKED)
    findings = _dedupe_findings(
        [
            *_object_findings(document, "figure"),
            *_object_findings(document, "table"),
            *_citation_findings(document),
        ]
    )
    status = SanityRunStatus.PARTIAL if parse_status == "partial" else SanityRunStatus.COMPLETE
    return SanityReport(
        document_id=document.manifest.document_id,
        source_hash=document.manifest.source_hash,
        parser_version=document.manifest.parser_version,
        rules_version=RULES_VERSION,
        rules=_RULES,
        status=status,
        finding_count=len(findings),
        findings=tuple(findings),
        warnings=document.warnings,
    )


def _dedupe_findings(findings: list[ReviewFinding]) -> list[ReviewFinding]:
    """Keep the first finding per stable id; one rule+key+anchor emits one finding."""
    seen: set[str] = set()
    unique: list[ReviewFinding] = []
    for finding in findings:
        if finding.finding_id in seen:
            continue
        seen.add(finding.finding_id)
        unique.append(finding)
    return unique


def _degraded_report(document: ParsedDocument, status: SanityRunStatus) -> SanityReport:
    return SanityReport(
        document_id=document.manifest.document_id,
        source_hash=document.manifest.source_hash,
        parser_version=document.manifest.parser_version,
        rules_version=RULES_VERSION,
        rules=(),
        status=status,
        finding_count=0,
        findings=(),
        warnings=(*document.warnings, ParseWarning(code=status, message="sanity rules not run")),
    )


def _object_findings(
    document: ParsedDocument, object_type: Literal["figure", "table"]
) -> list[ReviewFinding]:
    definitions = [item for item in document.definitions if item.object_type == object_type]
    references = [item for item in document.references if item.object_type == object_type]
    definition_groups = _group_by_normalized(definitions)
    reference_groups = _group_by_normalized(references)
    findings: list[ReviewFinding] = []
    for key, definition_items in sorted(definition_groups.items()):
        if len(definition_items) > 1:
            findings.append(
                _finding(
                    document,
                    "DUPLICATE_DEFINITION",
                    f"{object_type}:{key}",
                    definition_items[1].anchor,
                    f"{object_type.title()} label {key} has multiple detected definitions",
                    severity="MAJOR",
                )
            )
    for key, reference_items in sorted(reference_groups.items()):
        if key not in definition_groups:
            findings.append(
                _finding(
                    document,
                    "REFERENCE_WITHOUT_DEFINITION",
                    f"{object_type}:{key}",
                    reference_items[0].anchor,
                    f"{object_type.title()} reference {key} has no detected definition",
                )
            )
    for key, definition_items in sorted(definition_groups.items()):
        if key not in reference_groups:
            findings.append(
                _finding(
                    document,
                    "DEFINITION_NOT_REFERENCED",
                    f"{object_type}:{key}",
                    definition_items[0].anchor,
                    f"{object_type.title()} definition {key} has no detected body reference",
                )
            )
    numeric = sorted(
        {int(item.label) for item in definitions if item.label.isdigit() and int(item.label) > 0}
    )
    if len(numeric) > 1:
        for missing in range(numeric[0], numeric[-1]):
            if missing not in numeric:
                findings.append(
                    _finding(
                        document,
                        "NUMBER_SEQUENCE_GAP",
                        f"{object_type}:{missing}",
                        definitions[0].anchor,
                        f"{object_type.title()} numbering has no detected definition for {missing}",
                    )
                )
    order = {block.anchor.locator: index for index, block in enumerate(document.blocks)}
    for key, refs in sorted(reference_groups.items()):
        if key not in definition_groups:
            continue
        first_reference = min(order.get(item.anchor.locator, 0) for item in refs)
        first_definition = min(order.get(item.anchor.locator, 0) for item in definition_groups[key])
        if first_reference < first_definition:
            findings.append(
                _finding(
                    document,
                    "OBJECT_REFERENCE_BEFORE_DEFINITION",
                    f"{object_type}:{key}",
                    refs[0].anchor,
                    f"{object_type.title()} reference {key} appears before its detected definition",
                    severity="NOTE",
                )
            )
    return findings


def _group_by_normalized(items: list[_ObjectItem]) -> dict[str, list[_ObjectItem]]:
    groups: dict[str, list[_ObjectItem]] = defaultdict(list)
    for item in items:
        groups[item.normalized_label].append(item)
    return groups


def _citation_findings(document: ParsedDocument) -> list[ReviewFinding]:
    findings: list[ReviewFinding] = []
    identity_by_key: dict[str, set[str]] = defaultdict(set)
    identity_to_entry: dict[str, ReferenceEntry] = {}
    numeric_entries: dict[str, list[ReferenceEntry]] = defaultdict(list)
    author_entries: dict[str, list[ReferenceEntry]] = defaultdict(list)
    for entry in document.reference_entries:
        identity = f"{document.manifest.source_hash}+{entry.anchor.locator}+{entry.reference_key}"
        identity_to_entry[identity] = entry
        entry_keys: list[str] = []
        if entry.numeric_index is not None:
            entry_keys.append(str(entry.numeric_index))
        author_key = _entry_author_year_key(entry)
        if author_key is not None:
            entry_keys.append(author_key)
        entry_keys.append(entry.reference_key)
        for key in entry_keys:
            identity_by_key[key].add(identity)
        if entry.numeric_index is not None:
            numeric_entries[str(entry.numeric_index)].append(entry)
        if author_key is not None:
            author_entries[author_key].append(entry)
    if (
        document.citations or document.reference_entries
    ) and document.reference_section_anchor is None:
        anchor = (
            document.citations[0].anchor
            if document.citations
            else document.reference_entries[0].anchor
        )
        findings.append(
            _finding(
                document,
                "REFERENCES_SECTION_MISSING",
                "references",
                anchor,
                "Citations or reference entries were detected without an exact references heading",
                severity="MAJOR",
            )
        )
    for key, entries in sorted(numeric_entries.items()):
        if len(entries) > 1:
            findings.append(
                _finding(
                    document,
                    "DUPLICATE_REFERENCE_NUMBER",
                    key,
                    entries[1].anchor,
                    f"Reference number {key} occurs more than once",
                    severity="MAJOR",
                )
            )
    for key, entries in sorted(author_entries.items()):
        if len(entries) > 1:
            findings.append(
                _finding(
                    document,
                    "DUPLICATE_AUTHOR_YEAR_KEY",
                    key,
                    entries[1].anchor,
                    f"Author-year reference key {key} occurs more than once",
                    severity="MAJOR",
                )
            )
    cited_identities: set[str] = set()
    for citation in document.citations:
        if citation.citation_style == "numeric":
            mapping_entries = numeric_entries
        elif citation.citation_style == "author_year":
            mapping_entries = author_entries
        else:
            mapping_entries = {}
        for key in citation.reference_keys:
            identities = identity_by_key.get(key)
            if identities:
                cited_identities.update(identities)
            elif key not in mapping_entries:
                findings.append(
                    _finding(
                        document,
                        "CITATION_WITHOUT_REFERENCE",
                        key,
                        citation.anchor,
                        f"Citation {key} has no matching detected reference entry",
                    )
                )
    for identity, entry in identity_to_entry.items():
        if identity not in cited_identities:
            findings.append(
                _finding(
                    document,
                    "REFERENCE_NOT_CITED",
                    f" {entry.reference_key}",
                    entry.anchor,
                    f"Reference {entry.reference_key} is not cited in detected body text",
                )
            )
    if document.citation_style == "mixed":
        anchor = document.citations[0].anchor
        findings.append(
            _finding(
                document,
                "MIXED_CITATION_STYLE",
                "mixed",
                anchor,
                "Both numeric and author-year citation styles were detected",
            )
        )
    for warning in document.warnings:
        if warning.anchor is None:
            continue
        if warning.code == "CITATION_RANGE_TOO_LARGE":
            findings.append(
                _finding(
                    document,
                    "CITATION_RANGE_TOO_LARGE",
                    warning.anchor.locator,
                    warning.anchor,
                    warning.message,
                    status="INCONCLUSIVE",
                    severity="NOTE",
                )
            )
        elif warning.code == "BRACKET_CITATION_AMBIGUOUS":
            findings.append(
                _finding(
                    document,
                    "BRACKET_CITATION_AMBIGUOUS",
                    warning.anchor.locator,
                    warning.anchor,
                    warning.message,
                    status="INCONCLUSIVE",
                    severity="NOTE",
                )
            )
        elif warning.code == "REFERENCE_ENTRY_PARSE_INCONCLUSIVE":
            findings.append(
                _finding(
                    document,
                    "REFERENCE_ENTRY_PARSE_INCONCLUSIVE",
                    warning.anchor.locator,
                    warning.anchor,
                    warning.message,
                    status="INCONCLUSIVE",
                    severity="NOTE",
                )
            )
    base_to_entries: dict[str, list[ReferenceEntry]] = defaultdict(list)
    for key, entries in author_entries.items():
        base_to_entries[key.rstrip("abcdefghijklmnopqrstuvwxyz")].extend(entries)
    for citation in document.citations:
        if citation.citation_style != "author_year":
            continue
        for key in citation.reference_keys:
            if key[-1:].isalpha() or key not in base_to_entries:
                continue
            if len(base_to_entries[key]) > 1:
                findings.append(
                    _finding(
                        document,
                        "AUTHOR_YEAR_MATCH_AMBIGUOUS",
                        key,
                        citation.anchor,
                        f"Author-year citation {key} matches multiple suffixed reference entries",
                        status="INCONCLUSIVE",
                        severity="NOTE",
                    )
                )
    return findings


def _entry_author_year_key(entry: ReferenceEntry) -> str | None:
    if entry.author_key is None or entry.year is None:
        return None
    return f"{entry.author_key}:{entry.year}{entry.year_suffix or ''}"


def _finding(
    document: ParsedDocument,
    rule: str,
    normalized_key: str,
    anchor: Anchor,
    message: str,
    *,
    severity: Literal["BLOCKER", "MAJOR", "MINOR", "NOTE"] = "MINOR",
    status: Literal["SUPPORTED", "INCONCLUSIVE"] = "SUPPORTED",
) -> ReviewFinding:
    """Build a finding whose excerpt is the real manuscript block text when possible.

    Deterministic findings with a readable anchor and a non-partial parse become
    SUPPORTED with manuscript evidence; otherwise the finding degrades to
    INCONCLUSIVE with a confidence below 1.0 and never fabricates an excerpt.
    """
    finding_id = sha256(
        (
            document.manifest.source_hash + RULES_VERSION + rule + normalized_key + anchor.locator
        ).encode("utf-8")
    ).hexdigest()[:20]
    block_text = _text_for_anchor(document, anchor)
    deterministic = (
        status == "SUPPORTED"
        and block_text is not None
        and document.manifest.parse_status != "partial"
    )
    if deterministic:
        assert block_text is not None
        final_status: Literal["SUPPORTED", "INCONCLUSIVE"] = "SUPPORTED"
        final_confidence = 1.0
        excerpt = block_text
        evidence = [
            ClaimEvidence(
                evidence_id=f"evidence:{finding_id}:manuscript",
                origin=EvidenceOrigin.MANUSCRIPT,
                claim_type=ClaimType.DATA,
                statement=message,
                excerpt=block_text,
                support_status="supports",
                confidence=1.0,
                anchor=anchor,
            ),
            ClaimEvidence(
                evidence_id=f"evidence:{finding_id}:rule",
                origin=EvidenceOrigin.RULE,
                claim_type=ClaimType.DATA,
                statement=message,
                excerpt=message,
                support_status="supports",
                confidence=1.0,
            ),
        ]
    else:
        final_status = "INCONCLUSIVE"
        final_confidence = 0.6
        excerpt = message
        evidence = [
            ClaimEvidence(
                evidence_id=f"evidence:{finding_id}",
                origin=EvidenceOrigin.RULE,
                claim_type=ClaimType.DATA,
                statement=message,
                excerpt=message,
                support_status="not_verified",
                confidence=final_confidence,
                anchor=anchor,
            )
        ]
    return ReviewFinding(
        finding_id=finding_id,
        module="stage2_sanity",
        claim=f"{rule}: {message}",
        excerpt=excerpt,
        severity=severity,
        status=final_status,
        evidence=evidence,
        manuscript_anchor=anchor,
        confidence=final_confidence,
        rejection_risk=0.1,
        recommendation="Verify the detected structural inconsistency against the source document.",
    )


def _text_for_anchor(document: ParsedDocument, anchor: Anchor) -> str | None:
    for block in document.blocks:
        if block.anchor.locator == anchor.locator:
            return block.text
    return None
