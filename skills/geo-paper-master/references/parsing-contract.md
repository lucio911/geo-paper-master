# Parsing contract

Stage 2C accepts only local TXT, Markdown, TeX, HTML, DOCX, and PDF files.
TXT, Markdown, TeX, and HTML accept only UTF-8 (with an optional UTF-8 BOM).
It uses `pdfplumber` for PDF and `python-docx` for DOCX. It never performs OCR,
network access, source retrieval, semantic review, or rule activation.

`inspect <file> --out <new-run-dir>` writes `document-manifest.json` and the
frozen `parsed-document.json`. The public parse artifact contains a content
hash, safe source label, parser version, blocks, object definitions/references,
numeric and TeX key citations, numbered or `bibitem` references, and parse
warnings. It never exposes a local source path. The output directory must not
exist unless `--force` is set. Anchors remain stable only for the same hash and
parser version.

HTML skips script and style contents and never retrieves linked resources.
Markdown fenced code remains a `code` block and is excluded from object and
citation extraction. TeX is recognized from the supplied source only: it never
compiles, executes, or resolves `input`, `include`, or bibliography files.

PDF page numbers are one-based and extracted blocks use real `pdfplumber` bbox
coordinates with page-local zero-based block indices. Image-dominant PDFs are
marked `OCR_REQUIRED` without attempting OCR; empty non-image PDFs are
`PARTIAL` with `NO_EXTRACTABLE_TEXT`. DOCX preserves OOXML body child order for
paragraphs and tables, but has no reliable page coordinate and does not parse
headers, footers, or guarantee floating-content placement.

`sanity <parsed-document.json> --out <new-run-dir>` never opens the source
document. It writes `sanity-report.json` and `sanity-findings.jsonl`; it emits
only actionable `ReviewFinding` records, never PASS records. OCR-required,
failed, and not-run parse artifacts are downgraded without running rules.

Stage 2C additionally performs deterministic structural comparisons only:
caption definitions and non-caption body references for figures/tables, plus
numeric and author-year citation keys against detected reference entries. It
may report missing, duplicate, order, sequence, style, or ambiguous-key
conditions. A structural match is not a verification of a citation, figure, or
table's source truth or content.

This is Batch 2C only. It does not add OCR, external-resource resolution,
retrieval, semantic review, manuscript-quality scoring, source verification,
or later-stage rule workflows.
