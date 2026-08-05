"""Deterministic, local-only Stage 2B parsers; no OCR, execution, or network access."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Literal

import pdfplumber
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from .models import (
    Anchor,
    AnchorPrecision,
    AnchorType,
    CitationOccurrence,
    DocumentManifest,
    ObjectDefinition,
    ObjectReference,
    ParsedBlock,
    ParsedDocument,
    ParseWarning,
    ReferenceEntry,
)

DocumentFormat = Literal["pdf", "docx", "txt", "md", "tex", "html", "unknown"]
ManifestParseStatus = Literal["not_run", "parsed", "partial", "ocr_required", "failed"]
BlockType = Literal["heading", "paragraph", "caption", "table_cell", "reference", "code", "other"]
CitationStyle = Literal["numeric", "author_year", "mixed", "unknown"]
ObjectType = Literal["figure", "table"]
_FORMAT_BY_SUFFIX: dict[str, DocumentFormat] = {
    ".txt": "txt",
    ".md": "md",
    ".tex": "tex",
    ".html": "html",
    ".htm": "html",
    ".docx": "docx",
    ".pdf": "pdf",
}
_VERSION = {
    "txt": "gpm-txt-1",
    "md": "gpm-md-1",
    "tex": "gpm-tex-1",
    "html": "gpm-html-1",
    "docx": "gpm-docx-1",
    "pdf": "gpm-pdf-1",
}
_REFERENCE_LINE = re.compile(r"^\s*(?:\[(\d+)\]|(\d+)[.)])\s+(.+)$")
_AUTHOR_YEAR_ENTRY = re.compile(
    r"^\s*[A-Z][A-Za-z-]+.{0,60}?\b((?:19|20)\d{2})([a-z])?\b"
)
_NUMERIC_CITATION = re.compile(r"(?<![\w.])\[(\d+(?:\s*[,\-–]\s*\d+)*)\]")
_AUTHOR_CITATION = re.compile(r"\[@([A-Za-z0-9:_-]+(?:\s*,\s*@?[A-Za-z0-9:_-]+)*)\]")
_OBJECT = re.compile(
    r"(?<![\w.])(figure|fig\.?|table|\u56fe|\u8868)\s*([A-Za-z0-9:_-]+)", re.IGNORECASE
)
_YEAR = re.compile(r"\b((?:19|20)\d{2})([a-z])?\b", re.IGNORECASE)
_DOI = re.compile(r"\b(10\.\d{4,9}/\S+)\b", re.IGNORECASE)
_PAREN_AUTHOR_YEAR = re.compile(
    r"(?P<author>[A-Z][A-Za-z-]*)(?:\s+(?:&|and)\s+[A-Z][A-Za-z-]*|\s+et al\.)?\s*,\s*"
    r"(?P<year>(?:19|20)\d{2})(?P<suffix>[a-z])?"
)
_TEXT_AUTHOR_YEAR = re.compile(
    r"\b(?P<author>[A-Z][A-Za-z-]*)(?:\s+(?:&|and)\s+[A-Z][A-Za-z-]*|\s+et al\.)?\s*"
    r"\((?P<year>(?:19|20)\d{2})(?P<suffix>[a-z])?\)"
)
_CAPTION_LINE = re.compile(
    r"^\s*(?:figure|fig\.?|table|\u56fe|\u8868)\s*[A-Za-z0-9:_-]+\s*[.:\uFF1A]",
    re.IGNORECASE,
)
_TEX_COMMAND = re.compile(
    r"\\(?P<name>begin|end|section|subsection|caption|label|ref|autoref|cref|"
    r"citep|citet|cite|bibitem)\s*(?:\{(?P<argument>[^}]*)\})?"
)


class _HTML(HTMLParser):
    _BLOCKS = {
        "p",
        "div",
        "li",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "figcaption",
        "td",
        "th",
        "caption",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[_Record] = []
        self.parts: list[str] = []
        self.tag: str | None = None
        self.skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag in self._BLOCKS:
            self._flush()
            self.tag = tag
        if tag == "img" and (alt := dict(attrs).get("alt")):
            self.items.append(("caption", alt, None, None, None))

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"}:
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if not self.skip_depth and tag in self._BLOCKS:
            self._flush()
            self.tag = None

    def handle_data(self, data: str) -> None:
        if not self.skip_depth:
            self.parts.append(data)

    def close(self) -> None:
        super().close()
        self._flush()

    def _flush(self) -> None:
        text = " ".join("".join(self.parts).split())
        if text:
            if self.tag and self.tag.startswith("h") and self.tag[1:].isdigit():
                item: BlockType = "heading"
                level = int(self.tag[1:])
            elif self.tag in {"figcaption", "caption"}:
                item, level = "caption", None
            elif self.tag in {"td", "th"}:
                item, level = "table_cell", None
            else:
                item, level = "paragraph", None
            self.items.append((item, text, level, None, None))
        self.parts.clear()


def inspect_document(path: Path) -> ParsedDocument:
    """Return an honest, serializable local parse artifact for one supported file."""
    if not path.is_file():
        raise FileNotFoundError(path)
    try:
        fmt = _FORMAT_BY_SUFFIX[path.suffix.casefold()]
    except KeyError as error:
        raise ValueError(f"unsupported document suffix: {path.suffix}") from error
    content = path.read_bytes()
    source_hash = sha256(content).hexdigest()
    parser_version = _VERSION[fmt]
    created_at = datetime.fromtimestamp(path.stat().st_ctime, tz=UTC)
    try:
        records, page_count, coverage, status, engine, warnings = _parse(path, content, fmt)
    except UnicodeDecodeError:
        records, page_count, coverage, status, engine = [], 0, 0.0, "failed", f"gpm-{fmt}-1"
        warnings = [
            ParseWarning(
                code="UNSUPPORTED_TEXT_ENCODING", message="input is not UTF-8", severity="ERROR"
            )
        ]
    manifest = DocumentManifest(
        document_id=f"sha256:{source_hash}",
        source_label=path.name,
        source_hash=source_hash,
        format=fmt,
        parse_engine=engine,
        parse_status=status,
        parser_version=parser_version,
        text_coverage=coverage,
        page_count=page_count,
        created_at=created_at,
        warnings=tuple(warning.message for warning in warnings),
    )
    blocks, reference_anchor, metadata_by_block = _blocks(manifest, records)
    definitions, references = _objects(blocks, metadata_by_block)
    citations, entries, citation_warnings = _citations_and_references(
        blocks, reference_anchor, metadata_by_block
    )
    warnings.extend(citation_warnings)
    manifest = manifest.model_copy(
        update={"warnings": tuple(warning.message for warning in warnings)}
    )
    citation_styles: set[Literal["numeric", "author_year", "unknown"]] = {
        citation.citation_style for citation in citations
    }
    citation_style: CitationStyle
    if len(citation_styles) > 1:
        citation_style = "mixed"
    elif citation_styles:
        citation_style = next(iter(citation_styles))
    else:
        citation_style = "unknown"
    return ParsedDocument(
        manifest=manifest,
        blocks=tuple(blocks),
        definitions=tuple(definitions),
        references=tuple(references),
        citations=tuple(citations),
        reference_entries=tuple(entries),
        reference_section_anchor=reference_anchor,
        citation_style=citation_style,
        warnings=tuple(warnings),
    )


def _parse(
    path: Path, content: bytes, fmt: DocumentFormat
) -> tuple[list[_Record], int, float, ManifestParseStatus, str, list[ParseWarning]]:
    if fmt == "pdf":
        return _pdf(path)
    if fmt == "docx":
        return _docx(path)
    text = content.decode("utf-8-sig", errors="strict")
    if fmt == "html":
        parser = _HTML()
        parser.feed(text)
        parser.close()
        return _final_records(parser.items, "parsed" if parser.items else "partial", "html.parser")
    if fmt == "md":
        return _final_records(_markdown(text), "parsed" if text.strip() else "partial", "gpm-md")
    if fmt == "tex":
        records, warnings = _tex(text)
        status: ManifestParseStatus = "parsed" if records else "partial"
        return records, 0, 1.0 if records else 0.0, status, "gpm-tex", warnings
    records = [_plain_text_record(line) for line in text.splitlines() if line.strip()]
    return _final_records(records, "parsed" if records else "partial", f"gpm-{fmt}")


def _final_records(
    records: list[_Record], status: ManifestParseStatus, engine: str
) -> tuple[list[_Record], int, float, ManifestParseStatus, str, list[ParseWarning]]:
    warnings = (
        []
        if records
        else [ParseWarning(code="NO_VISIBLE_TEXT", message="no visible text", severity="WARNING")]
    )
    return records, 0, 1.0 if records else 0.0, status, engine, warnings


def _plain_text_record(line: str) -> _Record:
    stripped = line.strip()
    if stripped.casefold() in {"references", "bibliography", "参考文献"}:
        kind: BlockType = "heading"
    else:
        kind = "caption" if _CAPTION_LINE.match(line) else "paragraph"
    return kind, line, None, None, None


def _markdown(text: str) -> list[_Record]:
    records: list[_Record] = []
    lines = text.splitlines()
    index = 0
    fenced = False
    while index < len(lines):
        line = lines[index]
        if line.startswith("```"):
            fenced = not fenced
            records.append(("code", line, None, None, None))
            index += 1
            continue
        if fenced:
            records.append(("code", line, None, None, None))
            index += 1
            continue
        atx = re.match(r"^(#{1,6})\s+(.+)$", line)
        if atx:
            records.append(("heading", atx.group(2).strip(), len(atx.group(1)), None, None))
            index += 1
            continue
        if index + 1 < len(lines) and re.match(r"^[-=]{3,}\s*$", lines[index + 1]) and line.strip():
            records.append(
                ("heading", line.strip(), 1 if lines[index + 1].startswith("=") else 2, None, None)
            )
            index += 2
            continue
        if line.strip().startswith("|"):
            records.append(("table_cell", line.strip(), None, None, None))
            index += 1
            continue
        image = re.match(r"^!\[[^]]*\]\([^)]*\)\s*(.*)$", line.strip())
        if image:
            records.append(("caption", image.group(1) or line.strip(), None, None, None))
            index += 1
            continue
        if line.strip():
            records.append(("paragraph", line.strip(), None, None, None))
        index += 1
    return records


def _tex(text: str) -> tuple[list[_Record], list[ParseWarning]]:
    records: list[_Record] = []
    warnings: list[ParseWarning] = []
    environment: str | None = None
    pending_label: str | None = None
    last_caption_index: int | None = None
    for raw_line in text.splitlines():
        line = _strip_tex_comment(raw_line)
        if re.search(r"\\(?:input|include)\s*\{", line):
            warnings.append(
                ParseWarning(
                    code="TEX_EXTERNAL_INPUT_NOT_RESOLVED",
                    message="external TeX input not resolved",
                )
            )
        if re.search(r"\\(?:bibliography|addbibresource)(?:\s*\[[^]]*\])?\s*\{", line):
            warnings.append(
                ParseWarning(
                    code="TEX_EXTERNAL_BIBLIOGRAPHY_NOT_RESOLVED",
                    message="external bibliography not resolved",
                )
            )
        commands = list(_TEX_COMMAND.finditer(line))
        for position, command in enumerate(commands):
            name = command.group("name")
            argument = command.group("argument") or ""
            following_offset = (
                commands[position + 1].start() if position + 1 < len(commands) else len(line)
            )
            following_text = line[command.end() : following_offset].strip()
            if name in {"section", "subsection"}:
                records.append(("heading", argument, 2 if name == "subsection" else 1, None, None))
            elif name == "begin" and argument in {"figure", "table", "thebibliography"}:
                environment = argument
                pending_label = None
                last_caption_index = None
                if environment == "thebibliography":
                    records.append(("heading", "References", 1, None, None))
            elif name == "end" and argument in {"figure", "table", "thebibliography"}:
                environment = None
                pending_label = None
                last_caption_index = None
            elif name == "caption":
                metadata: _RecordMeta | None = None
                if environment in {"figure", "table"} and pending_label is not None:
                    metadata = ("tex_object", environment, pending_label)
                    pending_label = None
                records.append(("caption", argument, None, None, metadata))
                last_caption_index = len(records) - 1
            elif name == "label" and environment in {"figure", "table"}:
                if last_caption_index is None:
                    pending_label = argument
                else:
                    kind, caption, level, bbox, _ = records[last_caption_index]
                    records[last_caption_index] = (
                        kind,
                        caption,
                        level,
                        bbox,
                        ("tex_object", environment, argument),
                    )
            elif name == "bibitem":
                entry_text = following_text or argument
                records.append(("reference", f"{argument}\t{entry_text}", None, None, None))
            elif name in {"ref", "autoref", "cref"}:
                for label in (item.strip() for item in argument.split(",") if item.strip()):
                    lowered = label.casefold()
                    if lowered.startswith("fig:"):
                        object_name = "Figure"
                    elif lowered.startswith(("tab:", "tbl:")):
                        object_name = "Table"
                    else:
                        warnings.append(
                            ParseWarning(
                                code="TEX_CREF_UNKNOWN_NAMESPACE",
                                message=f"TeX {name} namespace not recognized for {label}",
                            )
                        )
                        continue
                    records.append(("paragraph", f"{object_name} {label}", None, None, None))
            elif name in {"cite", "citep", "citet"}:
                keys = [key.strip() for key in argument.split(",") if key.strip()]
                citation_text = "[" + ", ".join(f"@{key}" for key in keys) + "]"
                records.append(
                    ("paragraph", citation_text, None, None, ("tex_citation", ",".join(keys), ""))
                )
        if not commands and line.strip():
            records.append(("other", line.strip(), None, None, None))
    return records, warnings


def _strip_tex_comment(line: str) -> str:
    for index, character in enumerate(line):
        preceding_backslashes = len(line[:index]) - len(line[:index].rstrip("\\"))
        if character == "%" and preceding_backslashes % 2 == 0:
            return line[:index]
    return line


def _docx(
    path: Path,
) -> tuple[list[_Record], int, float, ManifestParseStatus, str, list[ParseWarning]]:
    doc = Document(str(path))
    records: list[_Record] = []
    table_index = 0
    for child in doc.element.body.iterchildren():
        if child.tag.endswith("}p"):
            paragraph = Paragraph(child, doc)
            text = paragraph.text.strip()
            if text:
                style_name = paragraph.style.name if paragraph.style is not None else ""
                level = int(style_name.split()[-1]) if style_name.startswith("Heading") else None
                caption = style_name == "Caption" or re.match(
                    r"^(?:figure|fig\.|table)\s*\d+\s*[.:]", text, re.IGNORECASE
                )
                kind: BlockType = "heading" if level else ("caption" if caption else "paragraph")
                records.append((kind, text, level, None, None))
        elif child.tag.endswith("}tbl"):
            table = Table(child, doc)
            for row_index, row in enumerate(table.rows):
                for cell_index, cell in enumerate(row.cells):
                    if cell.text.strip():
                        locator = (
                            f"table:{table_index:06d}/row:{row_index:06d}/cell:{cell_index:06d}"
                        )
                        records.append(
                            (
                                "table_cell",
                                cell.text.strip(),
                                None,
                                None,
                                ("docx_table", locator, ""),
                            )
                        )
            table_index += 1
    warnings = [
        ParseWarning(
            code="DOCX_FLOATING_CONTENT_NOT_GUARANTEED",
            message="floating content is not guaranteed",
            severity="WARNING",
        ),
        ParseWarning(
            code="DOCX_HEADERS_FOOTERS_NOT_PARSED",
            message="headers and footers not parsed",
            severity="NOTE",
        ),
    ]
    return (
        records,
        0,
        1.0 if records else 0.0,
        "parsed" if records else "partial",
        "python-docx",
        warnings,
    )


def _pdf(
    path: Path,
) -> tuple[list[_Record], int, float, ManifestParseStatus, str, list[ParseWarning]]:
    records: list[_Record] = []
    warnings = [
        ParseWarning(
            code="PDF_READING_ORDER_HEURISTIC",
            message="PDF reading order is heuristic",
            severity="WARNING",
        )
    ]
    with pdfplumber.open(path) as pdf:
        pages = len(pdf.pages)
        text_pages = 0
        image_dominant_pages = 0
        for page_number, page in enumerate(pdf.pages, start=1):
            words = page.extract_words() or []
            page_text = " ".join(str(word["text"]) for word in words)
            for text, box in _pdf_text_lines(words):
                kind: BlockType = "caption" if _CAPTION_LINE.match(text) else "paragraph"
                records.append((kind, text, None, (page_number, *box), None))
            if sum(char.isalnum() for char in page_text) >= 20:
                text_pages += 1
            if sum(char.isalnum() for char in page_text) < 20 and _image_area_ratio(page) >= 0.5:
                image_dominant_pages += 1
        coverage = text_pages / pages if pages else 0.0
    if image_dominant_pages and coverage < 1.0:
        return (
            records,
            pages,
            coverage,
            "ocr_required",
            "pdfplumber",
            warnings
            + [
                ParseWarning(
                    code="OCR_REQUIRED_IMAGE_DOMINANT",
                    message="image-dominant PDF requires OCR",
                    severity="WARNING",
                )
            ],
        )
    if not records:
        return (
            records,
            pages,
            coverage,
            "partial",
            "pdfplumber",
            warnings
            + [
                ParseWarning(
                    code="NO_EXTRACTABLE_TEXT",
                    message="no extractable PDF text",
                    severity="WARNING",
                )
            ],
        )
    if coverage < 1.0:
        return (
            records,
            pages,
            coverage,
            "partial",
            "pdfplumber",
            warnings
            + [
                ParseWarning(
                    code="LOW_TEXT_COVERAGE", message="low PDF text coverage", severity="WARNING"
                )
            ],
        )
    return records, pages, coverage, "parsed", "pdfplumber", warnings


def _pdf_text_lines(
    words: list[dict[str, Any]],
) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Group pdfplumber words into visual lines within a ~3pt top tolerance."""
    rows: list[list[dict[str, Any]]] = []
    for word in sorted(words, key=lambda item: (float(item["top"]), float(item["x0"]))):
        if rows and abs(float(word["top"]) - float(rows[-1][0]["top"])) <= 3.0:
            rows[-1].append(word)
        else:
            rows.append([word])
    lines: list[tuple[str, tuple[float, float, float, float]]] = []
    for row in rows:
        row.sort(key=lambda item: float(item["x0"]))
        text = " ".join(str(item["text"]) for item in row)
        box = (
            min(float(item["x0"]) for item in row),
            min(float(item["top"]) for item in row),
            max(float(item["x1"]) for item in row),
            max(float(item["bottom"]) for item in row),
        )
        lines.append((text, box))
    return lines


def _image_area_ratio(page: pdfplumber.page.Page) -> float:
    page_area = float(page.width) * float(page.height)
    if page_area <= 0:
        return 0.0
    image_area = 0.0
    for image in page.images:
        width = max(0.0, float(image["x1"]) - float(image["x0"]))
        height = max(0.0, float(image["bottom"]) - float(image["top"]))
        image_area += width * height
    return min(1.0, image_area / page_area)


def _blocks(
    manifest: DocumentManifest, records: list[_Record]
) -> tuple[list[ParsedBlock], Anchor | None, dict[str, _RecordMeta]]:
    blocks: list[ParsedBlock] = []
    parent: str | None = None
    reference_anchor: Anchor | None = None
    page_block_indices: dict[int, int] = {}
    metadata_by_block: dict[str, _RecordMeta] = {}
    for index, (kind, text, level, pdf_box, metadata) in enumerate(records):
        if pdf_box:
            page, x0, top, x1, bottom = pdf_box
            page_block_index = page_block_indices.get(page, 0)
            page_block_indices[page] = page_block_index + 1
            anchor = Anchor(
                document_id=manifest.document_id,
                source_hash=manifest.source_hash,
                parser_version=manifest.parser_version,
                locator=f"page:{page:06d}/block:{page_block_index:06d}",
                anchor_type=AnchorType.BBOX,
                anchor_precision=AnchorPrecision.BLOCK,
                page_number=page,
                block_index=page_block_index,
                bbox=(x0, top, x1, bottom),
            )
        else:
            if metadata is not None and metadata[0] == "docx_table":
                anchor = Anchor(
                    document_id=manifest.document_id,
                    source_hash=manifest.source_hash,
                    parser_version=manifest.parser_version,
                    locator=metadata[1],
                    anchor_type=AnchorType.BLOCK,
                    anchor_precision=AnchorPrecision.BLOCK,
                    block_index=index,
                )
            elif kind == "table_cell":
                anchor = Anchor(
                    document_id=manifest.document_id,
                    source_hash=manifest.source_hash,
                    parser_version=manifest.parser_version,
                    locator=f"block:{index:06d}",
                    anchor_type=AnchorType.BLOCK,
                    anchor_precision=AnchorPrecision.BLOCK,
                    block_index=index,
                )
            else:
                anchor = Anchor(
                    document_id=manifest.document_id,
                    source_hash=manifest.source_hash,
                    parser_version=manifest.parser_version,
                    locator=f"paragraph:{index:06d}",
                    anchor_type=AnchorType.PARAGRAPH,
                    anchor_precision=AnchorPrecision.PARAGRAPH,
                    paragraph_index=index,
                )
        block_id = f"block:{index:06d}"
        if metadata is not None:
            metadata_by_block[block_id] = metadata
        blocks.append(
            ParsedBlock(
                block_id=block_id,
                block_type=kind,
                text=text,
                anchor=anchor,
                heading_level=level,
                parent_section_id=parent,
            )
        )
        if kind == "heading":
            parent = block_id
            if text.strip().casefold() in {"references", "bibliography", "参考文献"}:
                reference_anchor = anchor
    return blocks, reference_anchor, metadata_by_block


def _objects(
    blocks: list[ParsedBlock], metadata_by_block: dict[str, _RecordMeta]
) -> tuple[list[ObjectDefinition], list[ObjectReference]]:
    definitions: list[ObjectDefinition] = []
    references: list[ObjectReference] = []
    for block in blocks:
        if block.block_type in {"code", "reference"}:
            continue
        metadata = metadata_by_block.get(block.block_id)
        if block.block_type == "caption" and metadata is not None and metadata[0] == "tex_object":
            object_type: ObjectType = "figure" if metadata[1] == "figure" else "table"
            visible = _OBJECT.search(block.text)
            label = visible.group(2).casefold() if visible else metadata[2].casefold()
            normalized_label = metadata[2].casefold()
            definitions.append(
                ObjectDefinition(
                    object_id=f"{object_type}:{normalized_label}:{block.block_id}",
                    object_type=object_type,
                    label=label,
                    normalized_label=normalized_label,
                    detection_method="tex_label_caption",
                    confidence=0.98,
                    anchor=block.anchor,
                    caption=block.text,
                )
            )
            continue
        matches = (
            _OBJECT.finditer(block.text)
            if block.block_type in {"caption", "paragraph", "table_cell", "other"}
            else iter(())
        )
        for match in matches:
            kind: ObjectType = (
                "table" if match.group(1).casefold() in {"table", "\u8868"} else "figure"
            )
            label = match.group(2).casefold()
            if block.block_type == "caption":
                definitions.append(
                    ObjectDefinition(
                        object_id=f"{kind}:{label}:{block.block_id}",
                        object_type=kind,
                        label=label,
                        normalized_label=label,
                        detection_method="caption_regex",
                        confidence=0.95,
                        anchor=block.anchor,
                        caption=block.text,
                    )
                )
            else:
                references.append(
                    ObjectReference(
                        reference_id=f"{kind}:ref:{label}:{block.block_id}",
                        object_type=kind,
                        label=label,
                        normalized_label=label,
                        text=block.text,
                        raw_text=match.group(0),
                        anchor=block.anchor,
                    )
                )
    return definitions, references


def _citations_and_references(
    blocks: list[ParsedBlock],
    reference_anchor: Anchor | None,
    metadata_by_block: dict[str, _RecordMeta],
) -> tuple[list[CitationOccurrence], list[ReferenceEntry], list[ParseWarning]]:
    citations: list[CitationOccurrence] = []
    entries: list[ReferenceEntry] = []
    warnings: list[ParseWarning] = []
    in_refs = False
    pending: tuple[Anchor, list[str]] | None = None
    for block in blocks:
        if block.block_type == "code":
            continue
        if reference_anchor is not None and block.anchor == reference_anchor:
            in_refs = True
            continue
        if in_refs:
            if block.block_type == "heading":
                continue
            if block.block_type == "reference":
                if pending is not None:
                    entries.append(_entry_from_lines(pending[0], pending[1]))
                key, entry_text = block.text.split("\t", maxsplit=1)
                entries.append(_entry(key, entry_text, block.anchor))
                pending = None
                continue
            stripped = block.text.strip()
            if not stripped:
                continue
            if _REFERENCE_LINE.match(block.text) or _AUTHOR_YEAR_ENTRY.match(block.text):
                if pending is not None:
                    entries.append(_entry_from_lines(pending[0], pending[1]))
                pending = (block.anchor, [block.text])
            elif pending is not None:
                pending[1].append(block.text)
            else:
                warnings.append(
                    ParseWarning(
                        code="REFERENCE_ENTRY_PARSE_INCONCLUSIVE",
                        message=f"reference entry could not be reliably parsed: {stripped[:60]}",
                        anchor=block.anchor,
                    )
                )
            continue
        tex_citation = metadata_by_block.get(block.block_id)
        if tex_citation is not None and tex_citation[0] == "tex_citation":
            tex_keys = tuple(key for key in tex_citation[1].split(",") if key)
            if tex_keys:
                citations.append(
                    CitationOccurrence(
                        citation_id=f"citation:{len(citations) + 1:06d}",
                        reference_keys=tex_keys,
                        text=block.text,
                        anchor=block.anchor,
                        citation_style="unknown",
                        parse_confidence=0.9,
                    )
                )
            continue
        for match in _NUMERIC_CITATION.finditer(block.text):
            classification = _classify_bracket(block.text, match)
            if classification == "math":
                continue
            if classification == "ambiguous":
                warnings.append(
                    ParseWarning(
                        code="BRACKET_CITATION_AMBIGUOUS",
                        message=(
                            "bracket expression could not be reliably classified: "
                            f"{match.group(0)}"
                        ),
                        anchor=block.anchor,
                    )
                )
                continue
            keys, too_large = _expand(match.group(1))
            if too_large:
                warnings.append(
                    ParseWarning(
                        code="CITATION_RANGE_TOO_LARGE",
                        message="numeric citation range exceeds the 100-item expansion limit",
                        anchor=block.anchor,
                    )
                )
            elif keys:
                citations.append(
                    CitationOccurrence(
                        citation_id=f"citation:{len(citations) + 1:06d}",
                        reference_keys=tuple(keys),
                        text=match.group(0),
                        anchor=block.anchor,
                        citation_style="numeric",
                        parse_confidence=0.95,
                    )
                )
        for match in _AUTHOR_CITATION.finditer(block.text):
            author_keys = tuple(key.strip().removeprefix("@") for key in match.group(1).split(","))
            citations.append(
                CitationOccurrence(
                    citation_id=f"citation:{len(citations) + 1:06d}",
                    reference_keys=author_keys,
                    text=match.group(0),
                    anchor=block.anchor,
                    citation_style="author_year",
                    parse_confidence=0.9,
                )
            )
        author_year_matches = [
            *_PAREN_AUTHOR_YEAR.finditer(block.text),
            *_TEXT_AUTHOR_YEAR.finditer(block.text),
        ]
        for match in sorted(author_year_matches, key=lambda item: item.start()):
            _append_author_year_citation(citations, match, block.anchor)
    if pending is not None:
        entries.append(_entry_from_lines(pending[0], pending[1]))
    return citations, entries, warnings


def _entry_from_lines(anchor: Anchor, lines: list[str]) -> ReferenceEntry:
    text = " ".join(line.strip() for line in lines if line.strip())
    match = _REFERENCE_LINE.match(lines[0])
    if match:
        return _entry(match.group(1) or match.group(2), text, anchor)
    return _author_year_entry(text, anchor)


def _author_year_entry(text: str, anchor: Anchor) -> ReferenceEntry:
    year_match = _YEAR.search(text)
    doi_match = _DOI.search(text)
    year = int(year_match.group(1)) if year_match else None
    suffix = year_match.group(2).casefold() if year_match and year_match.group(2) else None
    author_match = re.search(r"[A-Za-z-]+", text)
    author = author_match.group(0).casefold() if author_match else None
    doi = doi_match.group(1).rstrip(".,;").casefold() if doi_match else None
    key = f"{author}:{year}{suffix or ''}" if author and year else text[:24].casefold()
    return ReferenceEntry(
        reference_key=key,
        raw_text=text,
        anchor=anchor,
        reference_style="author_year",
        numeric_index=None,
        author_key=author,
        year=year,
        year_suffix=suffix,
        doi=doi,
        format_signature="author-year" if year else "author-year-no-year",
        parse_confidence=0.85,
    )


def _classify_bracket(
    text: str, match: re.Match[str]
) -> Literal["citation", "math", "ambiguous"]:
    """Classify a numeric bracket as a citation, math indexing, or ambiguous."""
    start = match.start()
    if start == 0:
        return "citation"
    prefix_char = text[start - 1]
    prefix = text[max(0, start - 40) : start]
    if prefix_char in "\"'":
        return "citation"
    if prefix_char == ")":
        open_index = prefix.rfind("(")
        if open_index < 0:
            return "ambiguous"
        inner = prefix[open_index + 1 :].rstrip(")").strip()
        if _is_math_like(inner):
            return "math"
        if _is_word_like(inner):
            return "citation"
        return "ambiguous"
    if prefix_char in "]}":
        return "math"
    if prefix_char == "$" or prefix.rstrip().endswith("=") or "array(" in prefix.casefold():
        return "math"
    word = re.search(r"([A-Za-z_][A-Za-z0-9_]*)\s*$", prefix)
    if word:
        candidate = word.group(1)
        if candidate.casefold() in {
            "coef",
            "coefficient",
            "matrix",
            "vector",
            "tensor",
            "array",
            "index",
            "row",
            "col",
            "element",
        } or len(candidate) == 1 or "_" in candidate:
            return "math"
        return "citation"
    return "citation"


def _is_math_like(inner: str) -> bool:
    if re.fullmatch(r"[A-Za-z0-9]", inner):
        return True
    if re.fullmatch(r"\d+", inner):
        return True
    if re.fullmatch(r"[A-Za-z0-9_]+[+\-*/^,.]\S*", inner):
        return True
    return False


def _is_word_like(inner: str) -> bool:
    return re.fullmatch(r"[A-Za-z][A-Za-z ]{1,}", inner) is not None


def _append_author_year_citation(
    citations: list[CitationOccurrence], match: re.Match[str], anchor: Anchor
) -> None:
    suffix = match.group("suffix").casefold() if match.group("suffix") else ""
    key = f"{match.group('author').casefold()}:{match.group('year')}{suffix}"
    citations.append(
        CitationOccurrence(
            citation_id=f"citation:{len(citations) + 1:06d}",
            reference_keys=(key,),
            text=match.group(0),
            anchor=anchor,
            citation_style="author_year",
            parse_confidence=0.9,
        )
    )


def _entry(key: str, text: str, anchor: Anchor) -> ReferenceEntry:
    year_match = _YEAR.search(text)
    doi_match = _DOI.search(text)
    year = int(year_match.group(1)) if year_match else None
    suffix = year_match.group(2).casefold() if year_match and year_match.group(2) else None
    author_match = re.search(r"[A-Za-z-]+", text)
    author = author_match.group(0).casefold() if author_match else None
    doi = doi_match.group(1).rstrip(".,;").casefold() if doi_match else None
    return ReferenceEntry(
        reference_key=key,
        raw_text=text,
        anchor=anchor,
        reference_style="numeric" if key.isdigit() else "bibitem",
        numeric_index=int(key) if key.isdigit() else None,
        author_key=author,
        year=year,
        year_suffix=suffix,
        doi=doi,
        format_signature="numeric-year" if year else "numeric-no-year",
        parse_confidence=0.9,
    )


def _expand(value: str) -> tuple[list[str], bool]:
    keys: list[str] = []
    for part in value.split(","):
        part = part.strip()
        if "-" in part or "\u2013" in part:
            start, end = (item.strip() for item in re.split(r"[-\u2013]", part, maxsplit=1))
            if start.isdigit() and end.isdigit():
                if int(end) - int(start) + 1 > 100:
                    return [], True
                keys.extend(str(number) for number in range(int(start), int(end) + 1))
        elif part.isdigit():
            keys.append(part)
    return keys, False


_PdfBox = tuple[int, float, float, float, float]
_RecordMeta = tuple[str, str, str]
_Record = tuple[BlockType, str, int | None, _PdfBox | None, _RecordMeta | None]
