from __future__ import annotations

import socket
from pathlib import Path

import pytest
from docx import Document
from PIL import Image
from pydantic import ValidationError
from reportlab.pdfgen import canvas

from geo_paper_master.parser import inspect_document
from geo_paper_master.sanity import run_sanity_checks

FIXTURES = Path(__file__).parents[1] / "fixtures" / "stage2"


@pytest.mark.parametrize("name", ["sample.txt", "sample.md", "sample.tex", "sample.html"])
def test_plain_local_formats_produce_frozen_traceable_parse_artifacts(name: str) -> None:
    path = FIXTURES / name
    parsed = inspect_document(path)
    assert parsed.manifest.source_label == name
    assert str(path) not in parsed.model_dump_json()
    assert parsed.blocks
    assert parsed.citation_style == "numeric"
    with pytest.raises(ValidationError):
        parsed.citation_style = "unknown"  # type: ignore[misc]
    with pytest.raises(AttributeError):
        parsed.blocks.append(parsed.blocks[0])
    with pytest.raises(ValidationError):
        parsed.manifest.document_id = "other"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        parsed.blocks[0].anchor.locator = "other"  # type: ignore[misc]


def test_docx_inspection_generates_blocks_definitions_and_references(tmp_path: Path) -> None:
    path = tmp_path / "sample.docx"
    document = Document()
    document.add_heading("Introduction", level=1)
    document.add_paragraph("Figure 1 is discussed with citation [1].")
    document.add_paragraph("Figure 1. DOCX figure caption.")
    document.add_heading("References", level=1)
    document.add_paragraph("[1] Smith J. DOCX reference. 2020.")
    document.save(path)

    parsed = inspect_document(path)
    assert parsed.manifest.format == "docx"
    assert parsed.definitions[0].object_type == "figure"
    assert parsed.references[0].label == "1"
    assert parsed.reference_entries[0].reference_key == "1"


def test_programmatically_generated_pdf_is_parsed_without_ocr(tmp_path: Path) -> None:
    path = tmp_path / "sample.pdf"
    pdf = canvas.Canvas(str(path))
    pdf.drawString(72, 720, "Introduction")
    pdf.drawString(72, 700, "Figure 1 is discussed with citation [1].")
    pdf.drawString(72, 680, "Figure 1. PDF figure caption.")
    pdf.drawString(72, 640, "References")
    pdf.drawString(72, 620, "[1] Smith J. PDF reference. 2020.")
    pdf.save()

    parsed = inspect_document(path)
    assert parsed.manifest.format == "pdf"
    assert parsed.manifest.parse_status == "parsed"
    assert parsed.manifest.page_count == 1


def test_blank_pdf_degrades_to_partial_without_running_ocr(tmp_path: Path) -> None:
    path = tmp_path / "blank.pdf"
    pdf = canvas.Canvas(str(path))
    pdf.rect(72, 600, 100, 100, stroke=1, fill=0)
    pdf.save()

    parsed = inspect_document(path)
    assert parsed.manifest.parse_status == "partial"
    assert parsed.warnings[-1].code == "NO_EXTRACTABLE_TEXT"


def test_unsupported_or_absent_documents_fail_without_fallback(tmp_path: Path) -> None:
    unsupported = tmp_path / "paper.odt"
    unsupported.write_text("content", encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported"):
        inspect_document(unsupported)
    with pytest.raises(FileNotFoundError):
        inspect_document(tmp_path / "missing.pdf")


def test_text_parser_rejects_non_utf8_and_marks_empty_visible_text(tmp_path: Path) -> None:
    non_utf8 = tmp_path / "legacy.txt"
    non_utf8.write_bytes("caf\xe9".encode("latin-1"))
    failed = inspect_document(non_utf8)
    assert failed.manifest.parse_status == "failed"
    assert failed.warnings[0].code == "UNSUPPORTED_TEXT_ENCODING"
    assert failed.manifest.source_hash

    empty = tmp_path / "empty.md"
    empty.write_text("\n\t", encoding="utf-8")
    partial = inspect_document(empty)
    assert partial.manifest.parse_status == "partial"
    assert partial.warnings[0].code == "NO_VISIBLE_TEXT"


def test_html_ignores_scripts_styles_links_and_remote_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "paper.html"
    path.write_text(
        "<h1>Intro</h1><p>Body [1]</p><script>secret()</script>"
        "<style>.hidden{display:none}</style><a href='https://example.test'>link</a>"
        "<figcaption>Figure 1. Caption</figcaption><table><tr><td>Cell</td></tr></table>",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        socket, "create_connection", lambda *args, **kwargs: pytest.fail("network used")
    )
    parsed = inspect_document(path)
    text = " ".join(block.text for block in parsed.blocks)
    assert "secret" not in text and "hidden" not in text
    assert [block.block_type for block in parsed.blocks] == [
        "heading",
        "paragraph",
        "paragraph",
        "caption",
        "table_cell",
    ]
    assert "link" in text


def test_markdown_recognizes_structure_and_excludes_fenced_code(tmp_path: Path) -> None:
    path = tmp_path / "paper.md"
    path.write_text(
        "Title\n=====\n\n## Body\nFigure 2 is cited [3].\n\n"
        "![Figure 2 caption](image.png)\n| A | B |\n\n```python\nFigure 99 [99]\n```\n"
        "# References\n[3] Doe J. Reference. 2024.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert {block.block_type for block in parsed.blocks} >= {
        "heading",
        "paragraph",
        "caption",
        "table_cell",
        "code",
    }
    assert [item.label for item in parsed.references] == ["2"]
    assert parsed.citations[0].reference_keys == ("3",)
    assert parsed.reference_section_anchor is not None
    assert parsed.reference_entries[0].reference_key == "3"


def test_tex_is_source_only_and_recognizes_local_structure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "paper.tex"
    path.write_text(
        "\\section{Method}\n\\begin{figure}\n\\caption{Figure 1. Test}\n"
        "\\label{fig:one}\n\\end{figure}\nSee \\autoref{fig:one} \\citep{smith2024}.\n"
        "\\input{secret}\n\\bibliography{refs}\n\\begin{thebibliography}{9}\n"
        "\\bibitem{smith2024} Smith J. TeX reference. 2024.\n\\end{thebibliography}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("subprocess.run", lambda *args, **kwargs: pytest.fail("TeX executed"))
    parsed = inspect_document(path)
    # 2C-R: TeX cite keys keep their raw form and are classified as "unknown".
    assert parsed.citation_style == "unknown"
    assert parsed.citations[0].reference_keys == ("smith2024",)
    assert parsed.definitions[0].label == "1"
    assert parsed.references[0].label == "fig:one"
    assert parsed.reference_entries[0].reference_key == "smith2024"
    assert parsed.reference_entries[0].year == 2024
    assert {warning.code for warning in parsed.warnings} >= {
        "TEX_EXTERNAL_INPUT_NOT_RESOLVED",
        "TEX_EXTERNAL_BIBLIOGRAPHY_NOT_RESOLVED",
    }


def test_tex_processes_same_line_commands_and_ignores_commented_dependencies(
    tmp_path: Path,
) -> None:
    path = tmp_path / "inline.tex"
    path.write_text(
        "\\section{Method}\\begin{figure}\\caption{Figure 7. Inline}"
        "\\label{fig:inline} See \\autoref{fig:inline}\\cite{smith2024,jones2025}"
        "\\end{figure}\n"
        "% \\input{commented}\n\\input {included} % \\bibliography{commented}\n"
        "\\addbibresource [style=authoryear] {references}\n",
        encoding="utf-8",
    )

    parsed = inspect_document(path)
    assert len(parsed.definitions) == 1
    assert parsed.definitions[0].label == "7"
    assert parsed.definitions[0].normalized_label == "fig:inline"
    assert parsed.references[0].normalized_label == "fig:inline"
    assert parsed.citations[0].reference_keys == ("smith2024", "jones2025")
    assert [warning.code for warning in parsed.warnings] == [
        "TEX_EXTERNAL_INPUT_NOT_RESOLVED",
        "TEX_EXTERNAL_BIBLIOGRAPHY_NOT_RESOLVED",
    ]


def test_docx_keeps_body_order_without_fabricating_pages(tmp_path: Path) -> None:
    path = tmp_path / "ordered.docx"
    document = Document()
    document.add_heading("Method", level=1)
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "A"
    table.cell(0, 1).text = "B"
    document.add_paragraph("Figure 1. Caption")
    document.save(path)

    parsed = inspect_document(path)
    assert [block.block_type for block in parsed.blocks] == [
        "heading",
        "table_cell",
        "table_cell",
        "caption",
    ]
    assert parsed.manifest.page_count == 0
    assert all(
        anchor.anchor_type.value != "PAGE" for anchor in (block.anchor for block in parsed.blocks)
    )
    assert {warning.code for warning in parsed.warnings} == {
        "DOCX_FLOATING_CONTENT_NOT_GUARANTEED",
        "DOCX_HEADERS_FOOTERS_NOT_PARSED",
    }


def test_docx_table_locators_are_ordered_and_stable_across_multiple_tables(tmp_path: Path) -> None:
    path = tmp_path / "tables.docx"
    document = Document()
    document.add_paragraph("Before")
    first = document.add_table(rows=2, cols=2)
    for row_index, row in enumerate(first.rows):
        for cell_index, cell in enumerate(row.cells):
            cell.text = f"first-{row_index}-{cell_index}"
    document.add_paragraph("Between")
    second = document.add_table(rows=1, cols=2)
    second.cell(0, 0).text = "second-0"
    second.cell(0, 1).text = "second-1"
    document.save(path)

    first_parse = inspect_document(path)
    second_parse = inspect_document(path)
    table_anchors = [
        block.anchor for block in first_parse.blocks if block.block_type == "table_cell"
    ]
    assert [anchor.locator for anchor in table_anchors] == [
        "table:000000/row:000000/cell:000000",
        "table:000000/row:000000/cell:000001",
        "table:000000/row:000001/cell:000000",
        "table:000000/row:000001/cell:000001",
        "table:000001/row:000000/cell:000000",
        "table:000001/row:000000/cell:000001",
    ]
    assert [anchor.block_index for anchor in table_anchors] == [1, 2, 3, 4, 6, 7]
    assert first_parse.blocks == second_parse.blocks


def test_pdf_uses_page_local_bbox_blocks_and_image_area_thresholds(tmp_path: Path) -> None:
    text_pdf = tmp_path / "two-pages.pdf"
    pdf = canvas.Canvas(str(text_pdf))
    pdf.drawString(72, 720, "First page has more than twenty alphanumeric characters.")
    pdf.showPage()
    pdf.drawString(72, 720, "Second page also has enough extractable text.")
    pdf.save()
    parsed = inspect_document(text_pdf)
    assert [block.anchor.locator for block in parsed.blocks] == [
        "page:000001/block:000000",
        "page:000002/block:000000",
    ]
    assert all(block.anchor.bbox is not None for block in parsed.blocks)
    assert [block.anchor.block_index for block in parsed.blocks] == [0, 0]
    assert all(block.anchor.line_index is None for block in parsed.blocks)

    image_path = tmp_path / "scan.png"
    Image.new("RGB", (40, 40), "white").save(image_path)
    logo_pdf = tmp_path / "logo.pdf"
    pdf = canvas.Canvas(str(logo_pdf))
    pdf.drawImage(str(image_path), 72, 600, 100, 100)
    pdf.save()
    logo = inspect_document(logo_pdf)
    assert logo.manifest.parse_status == "partial"
    assert logo.warnings[-1].code == "NO_EXTRACTABLE_TEXT"

    scanned_pdf = tmp_path / "scan.pdf"
    pdf = canvas.Canvas(str(scanned_pdf))
    pdf.drawImage(str(image_path), 0, 0, width=612, height=792)
    pdf.save()
    scanned = inspect_document(scanned_pdf)
    assert scanned.manifest.parse_status == "ocr_required"
    assert scanned.warnings[-1].code == "OCR_REQUIRED_IMAGE_DOMINANT"

    short_text_pdf = tmp_path / "short.pdf"
    pdf = canvas.Canvas(str(short_text_pdf))
    pdf.drawString(72, 720, "Short")
    pdf.save()
    short_text = inspect_document(short_text_pdf)
    assert short_text.manifest.parse_status == "partial"
    assert [block.text for block in short_text.blocks] == ["Short"]
    assert short_text.warnings[-1].code == "LOW_TEXT_COVERAGE"


def test_stage2c_numeric_citations_expand_ranges_but_exclude_arrays_and_math(
    tmp_path: Path,
) -> None:
    path = tmp_path / "citations.txt"
    path.write_text(
        "Cites [1], [1,3], [2\u20135], and [1,3-5,8].\n"
        "Too broad [1-101]. Values = [1,2]. Math $[4]$.\n"
        "References\n[1] Smith A. 2023.\n[2] Doe B. 2023.\n[3] Roe C. 2023.\n"
        "[4] Poe D. 2023.\n[5] Moe E. 2023.\n[8] Noe F. 2023.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert [citation.reference_keys for citation in parsed.citations] == [
        ("1",),
        ("1", "3"),
        ("2", "3", "4", "5"),
        ("1", "3", "4", "5", "8"),
    ]
    assert [warning.code for warning in parsed.warnings] == ["CITATION_RANGE_TOO_LARGE"]


def test_stage2c_author_year_citations_normalize_first_author_year_and_suffix(
    tmp_path: Path,
) -> None:
    path = tmp_path / "author-year.txt"
    path.write_text(
        "Smith (2023); Smith et al., 2023a; Smith & Lee, 2024.\n"
        "References\n[1] Smith, A. First. 2023.\n[2] Smith, B. Second. 2023a.\n"
        "[3] Smith, C. Third. 2023b.\n[4] Smith, D. Fourth. 2024.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert parsed.citation_style == "author_year"
    assert [citation.reference_keys for citation in parsed.citations] == [
        ("smith:2023",),
        ("smith:2023a",),
        ("smith:2024",),
    ]
    assert [entry.author_key for entry in parsed.reference_entries] == [
        "smith",
        "smith",
        "smith",
        "smith",
    ]
    assert [entry.year_suffix for entry in parsed.reference_entries] == [None, "a", "b", None]


def test_stage2c_huge_numeric_citation_range_is_not_expanded(tmp_path: Path) -> None:
    path = tmp_path / "huge-range.txt"
    path.write_text(
        "Huge range [1-1000000000].\nReferences\n[1] Smith A. 2023.\n", encoding="utf-8"
    )
    parsed = inspect_document(path)
    assert [citation.reference_keys for citation in parsed.citations] == []
    assert [warning.code for warning in parsed.warnings] == ["CITATION_RANGE_TOO_LARGE"]


def test_stage2c_mixed_range_list_expands_in_document_order(tmp_path: Path) -> None:
    path = tmp_path / "range-list.txt"
    path.write_text(
        "Ranges [1-3,7-9].\n"
        "References\n[1] A. 2023.\n[2] B. 2023.\n[3] C. 2023.\n"
        "[7] D. 2023.\n[8] E. 2023.\n[9] F. 2023.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert [citation.reference_keys for citation in parsed.citations] == [
        ("1", "2", "3", "7", "8", "9")
    ]


def test_stage2c_math_and_array_subscripts_are_not_numeric_citations(tmp_path: Path) -> None:
    path = tmp_path / "subscripts.txt"
    path.write_text(
        "coef[0,-1], M[1,2], f(x)[1], coef [0,-1], and $[4]$ with Values = [1,2].\n"
        "References\n[1] A. 2023.\n[2] B. 2023.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert [citation.reference_keys for citation in parsed.citations] == []


def test_stage2c_semicolon_separated_author_year_citations_are_individual(
    tmp_path: Path,
) -> None:
    path = tmp_path / "semicolon-author-year.txt"
    path.write_text(
        "Smith (2023); Jones (2024); Lee et al., 2021a.\n"
        "References\n[1] Smith A. 2023.\n[2] Jones B. 2024.\n[3] Lee C. 2021a.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert [citation.reference_keys for citation in parsed.citations] == [
        ("smith:2023",),
        ("jones:2024",),
        ("lee:2021a",),
    ]


def test_tex_cref_unknown_namespace_is_not_an_object_reference(tmp_path: Path) -> None:
    path = tmp_path / "cref-namespace.tex"
    path.write_text(
        "\\section{Intro}\nSee \\cref{sec:intro} and \\cref{tab:data}.\n"
        "\\begin{table}\n\\caption{Table 1. Data.}\n\\label{tab:data}\n\\end{table}\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert [reference.normalized_label for reference in parsed.references] == ["tab:data"]
    assert [definition.normalized_label for definition in parsed.definitions] == ["tab:data"]
    assert "TEX_CREF_UNKNOWN_NAMESPACE" in {warning.code for warning in parsed.warnings}


def test_pdf_caption_lines_become_definitions_and_order_rules_apply(tmp_path: Path) -> None:
    from reportlab.pdfgen import canvas

    path = tmp_path / "ref-before-def.pdf"
    pdf = canvas.Canvas(str(path))
    pdf.drawString(72, 720, "Figure 1 is referenced before its caption.")
    pdf.showPage()
    pdf.drawString(72, 720, "Figure 1. Caption on second page.")
    pdf.save()
    parsed = inspect_document(path)
    assert [definition.normalized_label for definition in parsed.definitions] == ["1"]
    assert [reference.normalized_label for reference in parsed.references] == ["1"]
    assert [block.anchor.locator for block in parsed.blocks] == [
        "page:000001/block:000000",
        "page:000002/block:000000",
    ]
    report = run_sanity_checks(parsed)
    assert "OBJECT_REFERENCE_BEFORE_DEFINITION" in {
        finding.claim.split(":", maxsplit=1)[0] for finding in report.findings
    }


def test_references_section_body_is_not_recounted_as_body_citations(tmp_path: Path) -> None:
    path = tmp_path / "refs-trailing.txt"
    path.write_text(
        "Body [1].\nReferences\n[1] Smith A. 2023.\nSome trailing note [5].\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert [citation.reference_keys for citation in parsed.citations] == [("1",)]


# ---------------- Batch 2C-R attack tests (must be red before fixes) ----------------

def test_2cr_uppercase_references_heading_is_recognized(tmp_path: Path) -> None:
    path = tmp_path / "upper-references.txt"
    path.write_text("Body [1].\nREFERENCES\n[1] Smith A. 2023.\n", encoding="utf-8")
    parsed = inspect_document(path)
    assert parsed.reference_section_anchor is not None
    assert [entry.reference_key for entry in parsed.reference_entries] == ["1"]
    # Only the body citation remains; the REFERENCES-section [1] is not re-parsed.
    assert [citation.reference_keys for citation in parsed.citations] == [("1",)]


def test_2cr_uppercase_bibliography_heading_is_recognized(tmp_path: Path) -> None:
    path = tmp_path / "upper-bibliography.txt"
    path.write_text("Body [2].\nBIBLIOGRAPHY\n[2] Jones B. 2024.\n", encoding="utf-8")
    parsed = inspect_document(path)
    assert parsed.reference_section_anchor is not None
    assert [entry.reference_key for entry in parsed.reference_entries] == ["2"]
    # Only the body citation remains; the BIBLIOGRAPHY-section [2] is not re-parsed.
    assert [citation.reference_keys for citation in parsed.citations] == [("2",)]


def test_2cr_single_line_unlabeled_apa_reference(tmp_path: Path) -> None:
    path = tmp_path / "unlabeled-single.txt"
    path.write_text(
        "Smith (2023) reported the result.\n"
        "References\nSmith, J. (2023). Article title. Journal.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert len(parsed.reference_entries) == 1
    entry = parsed.reference_entries[0]
    assert entry.reference_key == "smith:2023"
    assert entry.raw_text == "Smith, J. (2023). Article title. Journal."
    assert entry.author_key == "smith"
    assert entry.year == 2023
    assert entry.numeric_index is None


def test_2cr_multi_line_unlabeled_apa_reference_merges(tmp_path: Path) -> None:
    path = tmp_path / "unlabeled-multiline.txt"
    path.write_text(
        "Smith (2023) reported it.\n"
        "References\nSmith, J. (2023). Article title.\n"
        "Journal of Geotechnics, 12(3), 45-67.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert len(parsed.reference_entries) == 1
    entry = parsed.reference_entries[0]
    assert "Journal of Geotechnics" in entry.raw_text
    assert entry.year == 2023
    assert entry.anchor.locator == "paragraph:000002"


def test_2cr_numbered_entry_cited_by_author_year_gets_no_not_cited_finding(
    tmp_path: Path,
) -> None:
    path = tmp_path / "unified-identity.txt"
    path.write_text(
        "Smith (2023) reported it.\nReferences\n[1] Smith, J. (2023). Article.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    report = run_sanity_checks(parsed)
    not_cited = [
        finding
        for finding in report.findings
        if finding.claim.split(":", maxsplit=1)[0] == "REFERENCE_NOT_CITED"
    ]
    assert not_cited == []


def test_2cr_tex_cite_key_preserved_with_bibitem(tmp_path: Path) -> None:
    path = tmp_path / "tex-keys.tex"
    path.write_text(
        "\\section{Method}\nSmith reported \\cite{Smith2023}.\n"
        "\\begin{thebibliography}{9}\n\\bibitem{Smith2023} Smith, J. (2023). Article.\n"
        "\\end{thebibliography}\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert parsed.citations[0].reference_keys == ("Smith2023",)
    assert parsed.citations[0].citation_style == "unknown"
    assert parsed.reference_entries[0].reference_key == "Smith2023"
    report = run_sanity_checks(parsed)
    without_reference = [
        finding
        for finding in report.findings
        if finding.claim.split(":", maxsplit=1)[0] == "CITATION_WITHOUT_REFERENCE"
    ]
    assert without_reference == []


def test_2cr_tex_multi_key_cite_is_split(tmp_path: Path) -> None:
    path = tmp_path / "tex-multikey.tex"
    path.write_text(
        "\\cite{Smith2023,Jones2024}\n"
        "\\begin{thebibliography}{9}\n"
        "\\bibitem{Smith2023} A. 2023.\n\\bibitem{Jones2024} B. 2024.\n"
        "\\end{thebibliography}\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert parsed.citations[0].reference_keys == ("Smith2023", "Jones2024")
    assert parsed.citations[0].citation_style == "unknown"


def test_2cr_tex_multi_label_cref_is_split(tmp_path: Path) -> None:
    path = tmp_path / "tex-multilabel.tex"
    path.write_text(
        "\\begin{figure}\n\\caption{Figure 1. A}\n\\label{fig:a}\n\\end{figure}\n"
        "\\begin{figure}\n\\caption{Figure 2. B}\n\\label{fig:b}\n\\end{figure}\n"
        "See \\cref{fig:a,fig:b}.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert sorted(reference.normalized_label for reference in parsed.references) == [
        "fig:a",
        "fig:b",
    ]


def test_2cr_bracket_after_parenthesized_word_is_citation(tmp_path: Path) -> None:
    path = tmp_path / "paren-citation.txt"
    path.write_text(
        "Prior evidence (validated)[1] supports this.\nReferences\n[1] A. 2023.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert [citation.reference_keys for citation in parsed.citations] == [("1",)]


def test_2cr_bracket_after_quoted_word_is_citation(tmp_path: Path) -> None:
    path = tmp_path / "quoted-citation.txt"
    path.write_text(
        'Prior evidence "confirmed"[2] supports this.\nReferences\n[2] A. 2023.\n',
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert [citation.reference_keys for citation in parsed.citations] == [("2",)]


def test_2cr_math_subscripts_and_matrix_notation_are_not_citations(tmp_path: Path) -> None:
    path = tmp_path / "math-brackets.txt"
    path.write_text(
        "f(x)[1] and Matrix M [1,2] and Vector v [3] and Tensor T [2-4].\n"
        "References\n[1] A. 2023.\n[2] B. 2023.\n[3] C. 2023.\n[4] D. 2023.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert [citation.reference_keys for citation in parsed.citations] == []


def test_2cr_ambiguous_bracket_degrades_with_warning(tmp_path: Path) -> None:
    path = tmp_path / "ambiguous-bracket.txt"
    path.write_text(
        "See (Smith 2023)[5] for details.\nReferences\n[5] A. 2023.\n",
        encoding="utf-8",
    )
    parsed = inspect_document(path)
    assert [citation.reference_keys for citation in parsed.citations] == []
    assert "BRACKET_CITATION_AMBIGUOUS" in {warning.code for warning in parsed.warnings}


def test_2cr_pdf_body_and_captions_on_same_page_are_line_blocks(tmp_path: Path) -> None:
    from reportlab.pdfgen import canvas

    path = tmp_path / "same-page.pdf"
    pdf = canvas.Canvas(str(path))
    pdf.drawString(72, 720, "Body text mentions Figure 1 and Table 1.")
    pdf.drawString(72, 700, "Figure 1. Caption A.")
    pdf.drawString(72, 680, "Table 1. Caption B.")
    pdf.save()
    parsed = inspect_document(path)
    assert len(parsed.blocks) == 3
    assert [block.block_type for block in parsed.blocks] == [
        "paragraph",
        "caption",
        "caption",
    ]
    assert [definition.object_type for definition in parsed.definitions] == ["figure", "table"]
    assert [definition.normalized_label for definition in parsed.definitions] == ["1", "1"]
    assert sorted(reference.normalized_label for reference in parsed.references) == ["1", "1"]
