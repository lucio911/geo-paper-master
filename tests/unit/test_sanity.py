from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError
from reportlab.pdfgen import canvas

from geo_paper_master.models import ParsedDocument, ParseWarning
from geo_paper_master.parser import inspect_document
from geo_paper_master.sanity import RULES_VERSION, _finding, run_sanity_checks


def test_sanity_emits_only_stable_review_findings() -> None:
    path = Path(__file__).parents[1] / "fixtures" / "stage2" / "sample.txt"
    parsed = inspect_document(path)
    first = run_sanity_checks(parsed)
    second = run_sanity_checks(parsed)
    assert first.status == "COMPLETE"
    assert first.finding_count == len(first.findings)
    assert [finding.finding_id for finding in first.findings] == [
        finding.finding_id for finding in second.findings
    ]
    assert all(finding.module == "stage2_sanity" for finding in first.findings)
    assert not hasattr(first, "issues")


def test_sanity_reports_partial_blank_pdf_without_running_findings(tmp_path: Path) -> None:
    path = tmp_path / "blank.pdf"
    pdf = canvas.Canvas(str(path))
    pdf.rect(72, 600, 100, 100, stroke=1, fill=0)
    pdf.save()
    report = run_sanity_checks(inspect_document(path))
    assert report.status == "PARTIAL"
    assert report.findings == ()


def test_sanity_reports_failed_parse_without_running_rules() -> None:
    path = Path(__file__).parents[1] / "fixtures" / "stage2" / "sample.txt"
    parsed = inspect_document(path)
    failed_manifest = {**parsed.manifest.model_dump(), "parse_status": "failed"}
    failed = ParsedDocument.model_validate({**parsed.model_dump(), "manifest": failed_manifest})
    report = run_sanity_checks(failed)
    assert report.status == "FAILED"
    assert report.finding_count == 0


def test_sanity_reports_not_run_without_running_rules() -> None:
    path = Path(__file__).parents[1] / "fixtures" / "stage2" / "sample.txt"
    parsed = inspect_document(path)
    not_run_manifest = {**parsed.manifest.model_dump(), "parse_status": "not_run"}
    not_run = ParsedDocument.model_validate({**parsed.model_dump(), "manifest": not_run_manifest})
    report = run_sanity_checks(not_run)
    assert report.status == "NOT_CHECKED"
    assert report.rules == ()


def test_finding_id_ignores_message_but_uses_rules_version(monkeypatch) -> None:
    path = Path(__file__).parents[1] / "fixtures" / "stage2" / "sample.txt"
    parsed = inspect_document(path)
    anchor = parsed.blocks[0].anchor
    first = _finding(parsed, "rule", "key", anchor, "first message")
    second = _finding(parsed, "rule", "key", anchor, "changed message")
    assert first.finding_id == second.finding_id
    monkeypatch.setattr("geo_paper_master.sanity.RULES_VERSION", RULES_VERSION + "-next")
    changed = _finding(parsed, "rule", "key", anchor, "changed message")
    assert changed.finding_id != first.finding_id


@pytest.mark.parametrize(
    "identity_update",
    [
        {"document_id": "other"},
        {"source_hash": "c" * 64},
        {"parser_version": "other-parser"},
    ],
)
def test_sanity_report_rejects_cross_identity_finding_evidence_and_warning_anchors(
    identity_update: dict[str, str],
) -> None:
    path = Path(__file__).parents[1] / "fixtures" / "stage2" / "sample.txt"
    parsed = inspect_document(path)
    report = run_sanity_checks(parsed)
    finding = report.findings[0]
    bad_anchor = finding.manuscript_anchor.model_copy(update=identity_update)
    bad_finding = finding.model_copy(update={"manuscript_anchor": bad_anchor})
    with pytest.raises(ValidationError, match="report identity"):
        report.model_validate(
            {**report.model_dump(), "findings": [bad_finding, *report.findings[1:]]}
        )
    bad_evidence = finding.evidence[0].model_copy(update={"anchor": bad_anchor})
    evidence_finding = finding.model_copy(update={"evidence": [bad_evidence]})
    with pytest.raises(ValidationError, match="report identity"):
        report.model_validate(
            {**report.model_dump(), "findings": [evidence_finding, *report.findings[1:]]}
        )
    warning = ParseWarning(code="test", message="mismatch", anchor=bad_anchor)
    with pytest.raises(ValidationError, match="report identity"):
        report.model_validate({**report.model_dump(), "warnings": [warning]})


def test_stage2c_object_rules_are_namespace_separated_and_caption_is_not_a_reference(
    tmp_path: Path,
) -> None:
    path = tmp_path / "objects.txt"
    path.write_text(
        "Figure 1 is cited before its caption. Figure 2 is mentioned.\n"
        "Figure 1. First caption.\nFigure 1. Duplicate caption.\nFigure 3. Uncited caption.\n"
        "Table 1. Uncited table caption.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert [reference.label for reference in parsed.references] == ["1", "2"]
    report = run_sanity_checks(parsed)
    codes = {finding.claim.split(":", maxsplit=1)[0] for finding in report.findings}
    assert {
        "REFERENCE_WITHOUT_DEFINITION",
        "DEFINITION_NOT_REFERENCED",
        "DUPLICATE_DEFINITION",
        "NUMBER_SEQUENCE_GAP",
        "OBJECT_REFERENCE_BEFORE_DEFINITION",
    } <= codes
    assert all(finding.evidence and finding.manuscript_anchor for finding in report.findings)
    # 2C-R: deterministic findings are SUPPORTED; ambiguous ones stay INCONCLUSIVE.
    assert all(finding.status in {"SUPPORTED", "INCONCLUSIVE"} for finding in report.findings)


def test_stage2c_citation_rules_cover_duplicates_missing_mixed_and_ambiguity(
    tmp_path: Path,
) -> None:
    path = tmp_path / "citation-rules.txt"
    path.write_text(
        "Numeric [1] and missing [9]. Smith (2023). Smith, 2023. Broad [1-101].\n"
        "References\n[1] Smith, A. One. 2023a.\n[1] Smith, B. Two. 2023b.\n"
        "[2] Jones, C. Uncited. 2022.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    report = run_sanity_checks(parsed)
    codes = {finding.claim.split(":", maxsplit=1)[0] for finding in report.findings}
    assert {
        "CITATION_WITHOUT_REFERENCE",
        "REFERENCE_NOT_CITED",
        "DUPLICATE_REFERENCE_NUMBER",
        "MIXED_CITATION_STYLE",
        "CITATION_RANGE_TOO_LARGE",
        "AUTHOR_YEAR_MATCH_AMBIGUOUS",
    } <= codes
    inconclusive = [finding for finding in report.findings if finding.status == "INCONCLUSIVE"]
    assert {finding.claim.split(":", maxsplit=1)[0] for finding in inconclusive} >= {
        "CITATION_RANGE_TOO_LARGE",
        "AUTHOR_YEAR_MATCH_AMBIGUOUS",
    }


def test_stage2c_references_heading_must_be_exact_and_findings_are_stable(tmp_path: Path) -> None:
    path = tmp_path / "missing-heading.txt"
    path.write_text("Reference [1].\nReference list\n[1] Doe A. 2024.\n", encoding="utf-8")
    parsed = inspect_document(path)
    first = run_sanity_checks(parsed)
    second = run_sanity_checks(parsed)
    assert "REFERENCES_SECTION_MISSING" in {
        finding.claim.split(":", maxsplit=1)[0] for finding in first.findings
    }
    assert [finding.finding_id for finding in first.findings] == [
        finding.finding_id for finding in second.findings
    ]


def test_stage2c_huge_citation_range_yields_inconclusive_finding(tmp_path: Path) -> None:
    path = tmp_path / "huge-range.txt"
    path.write_text(
        "Huge range [1-1000000000].\nReferences\n[1] Smith A. 2023.\n", encoding="utf-8"
    )
    parsed = inspect_document(path)
    report = run_sanity_checks(parsed)
    range_findings = [
        finding
        for finding in report.findings
        if finding.claim.split(":", maxsplit=1)[0] == "CITATION_RANGE_TOO_LARGE"
    ]
    assert len(range_findings) == 1
    assert range_findings[0].status == "INCONCLUSIVE"


def test_stage2c_author_year_ambiguity_is_conservative_for_plain_vs_suffixed(
    tmp_path: Path,
) -> None:
    # Decision record (Batch 2C attack A5): a plain "smith:2023" citation next to
    # a suffixed "smith:2023a" entry is treated as conservatively ambiguous.
    # The strict match does hit the plain entry, but an undated-suffix citation
    # cannot be distinguished from a missing-suffix typo, so AUTHOR_YEAR_MATCH_AMBIGUOUS
    # (INCONCLUSIVE) is the accepted conservative behavior. No code change.
    path = tmp_path / "plain-vs-suffixed.txt"
    path.write_text(
        "Smith (2023) is cited.\n"
        "References\n[1] Smith A. One. 2023.\n[2] Smith B. Two. 2023a.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    report = run_sanity_checks(parsed)
    ambiguous = [
        finding
        for finding in report.findings
        if finding.claim.split(":", maxsplit=1)[0] == "AUTHOR_YEAR_MATCH_AMBIGUOUS"
    ]
    assert len(ambiguous) == 1
    assert ambiguous[0].status == "INCONCLUSIVE"
    # The plain entry still exists for the strict match; only ambiguity is flagged.
    assert ("smith", 2023, None) in [
        (entry.author_key, entry.year, entry.year_suffix) for entry in parsed.reference_entries
    ]


def test_stage2c_findings_never_duplicate_same_rule_key_anchor(tmp_path: Path) -> None:
    # A repeated key inside one citation bracket [9,9] must not emit two findings
    # with the same finding_id; a repeated object mention in one paragraph is one finding.
    path = tmp_path / "dup-keys.txt"
    path.write_text(
        "Figure 1 is here and Figure 1 again. Cites [9,9].\n"
        "References\n[1] A. 2023.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    report = run_sanity_checks(parsed)
    ids = [finding.finding_id for finding in report.findings]
    assert len(ids) == len(set(ids)), f"duplicate finding ids: {ids}"
    reference_without_definition = [
        finding
        for finding in report.findings
        if finding.claim
        == "REFERENCE_WITHOUT_DEFINITION: Figure reference 1 has no detected definition"
    ]
    assert len(reference_without_definition) == 1


def test_stage2c_unknown_citation_style_does_not_report_mixed(tmp_path: Path) -> None:
    path = tmp_path / "no-citations.txt"
    path.write_text("Just a paragraph without citations.\n", encoding="utf-8")
    parsed = inspect_document(path)
    report = run_sanity_checks(parsed)
    assert parsed.citation_style == "unknown"
    assert "MIXED_CITATION_STYLE" not in {
        finding.claim.split(":", maxsplit=1)[0] for finding in report.findings
    }


# ---------------- Batch 2C-R attack tests (must be red before fixes) ----------------

def test_2cr_supported_finding_has_real_excerpt_and_manuscript_evidence(
    tmp_path: Path,
) -> None:
    path = tmp_path / "excerpt.txt"
    path.write_text("Body mentions Figure 1.\n", encoding="utf-8")
    parsed = inspect_document(path)
    report = run_sanity_checks(parsed)
    finding = next(
        finding
        for finding in report.findings
        if finding.claim.startswith("REFERENCE_WITHOUT_DEFINITION")
    )
    assert finding.excerpt == "Body mentions Figure 1."
    assert finding.status == "SUPPORTED"
    assert finding.evidence[0].origin.value == "manuscript"
    assert finding.evidence[0].excerpt == "Body mentions Figure 1."
    assert finding.evidence[0].anchor is not None
    assert finding.evidence[0].support_status == "supports"
    assert any(evidence.origin.value == "rule" for evidence in finding.evidence)
    assert finding.confidence == 1.0


def test_2cr_inconclusive_findings_never_use_confidence_one(tmp_path: Path) -> None:
    path = tmp_path / "inconclusive.txt"
    path.write_text(
        "Huge [1-1000000000] and Smith (2023) with suffixed entries.\n"
        "References\n[1] Smith A. 2023a.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    report = run_sanity_checks(parsed)
    assert report.findings
    for finding in report.findings:
        if finding.status == "INCONCLUSIVE":
            assert finding.confidence < 1.0, finding.claim


def test_2cr_partial_parse_findings_are_inconclusive_not_supported(tmp_path: Path) -> None:
    from reportlab.pdfgen import canvas

    path = tmp_path / "short.pdf"
    pdf = canvas.Canvas(str(path))
    pdf.drawString(72, 720, "Short")
    pdf.save()
    parsed = inspect_document(path)
    assert parsed.manifest.parse_status == "partial"
    report = run_sanity_checks(parsed)
    assert report.status.value == "PARTIAL"
    for finding in report.findings:
        assert finding.status == "INCONCLUSIVE"
        assert finding.confidence < 1.0


def test_2cr_repeated_key_still_yields_unique_finding_ids(tmp_path: Path) -> None:
    path = tmp_path / "dup-keys-2cr.txt"
    path.write_text(
        "Figure 1 is here and Figure 1 again. Cites [9,9].\nReferences\n[1] A. 2023.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    report = run_sanity_checks(parsed)
    ids = [finding.finding_id for finding in report.findings]
    assert len(ids) == len(set(ids))
