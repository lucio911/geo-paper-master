---
name: geo-paper-master
description: Create evidence-grounded geotechnical paper review records and validate their provenance contracts for geotechnical engineering researchers. Use for auditable article cards, claims, anchors, review findings, rule candidates, and approval records; treat transportation, ocean, materials, and AI papers as geotechnical only when their object or core mechanism is geotechnical; do not use it to assert unsupported semantic-review conclusions.
---

# Geo Paper Master

Create civil and geotechnical review artifacts only from traceable evidence. Keep manuscript evidence,
external sources, model inferences, and rules distinct.

1. Geo Master serves geotechnical engineering researchers. Transportation, ocean,
   materials, and AI papers enter scope only when the research object or core
   mechanism is geotechnical (for example tunnel-ground interaction, soil
   constitutive behavior, or geotechnical data-driven methods).
2. Read [the evidence contract](references/evidence-contract.md) before creating
   claims, anchors, sources, or rules.
3. Read [the output contract](references/output-contract.md) before exporting
   cards or findings.
4. Read [the parsing contract](references/parsing-contract.md) before using
   local document extraction or sanity checks.
5. Set `source_hash`, `parser_version`, and `anchor_precision` on every anchor.
   Treat an anchor as stable only for the same `source_hash` and `parser_version`.
6. Use `source_label` in public manifests. Do not emit local `source_path`.
7. Keep `RuleCard` at `candidate`, `model_reviewed`, `rejected`, or `deprecated`.
   Treat `ApprovalRecord` as audit-only. Schema and CLI validation are
   non-activating, this package provides no activation function, and activation
   belongs only to an independent trusted host.
8. Use Stage 2C run directories for local parsing and finding-only sanity checks:

   ```powershell
   geo-paper-master schema export --output schemas
   geo-paper-master schema validate --model review_finding finding.json
   geo-paper-master inspect manuscript.docx --out runs/inspect-001
   geo-paper-master sanity runs/inspect-001/parsed-document.json --out runs/sanity-001
   ```

9. State the parser status and uncertainty. Stage 2C findings only compare
   detected figure/table labels and citation/reference keys; internal matches
   do not establish source correctness or scholarly validity. HTML resource links are plain text
   only; TeX is source-only and external inputs/bibliographies are not resolved;
   DOCX headers, footers, and floating content are not guaranteed; PDF reading
   order is heuristic and image-dominant PDFs are only marked `ocr_required`.
   Sanity reads `parsed-document.json` and never reparses the source. Do not
   claim that these checks completed OCR, semantic review, or scholarly judgment.

