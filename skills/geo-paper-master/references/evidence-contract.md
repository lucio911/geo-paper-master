# Evidence contract

## Provenance

Every record declares `schema_version`. Content tied to an input document carries
the content-addressed `source_hash`; parser-derived location also carries
`parser_version`. A local filesystem path is operational metadata and must not
be included in a public `DocumentManifest`; use a human-safe `source_label`.

An `Anchor` is stable only when both `source_hash` and `parser_version` match.
Its `locator` is parser-defined, while `anchor_precision` declares the intended
granularity from document through span. It is not a promise that a different
parser can reproduce the location.

## Evidence origin

Use `manuscript` for material asserted by the manuscript, `external_source` for
retrieved sources, `model_inference` for a model output, and `rule` for a
rule-derived statement. Never convert one origin to another without preserving
the original evidence.

## Rules

Stage 1 `RuleCard.lifecycle` permits only `candidate`, `model_reviewed`,
`rejected`, and `deprecated`. An approved rule requires a separate
`ApprovalRecord`, because approval is an application-layer decision rather than
a model-generated state transition. Schema validation and this package's CLI do
not activate a rule. This package deliberately provides no rule-activation
function or caller-controlled confirmation switch; a host application owns
activation.

## Parse status

Use `ocr_required` when a document cannot provide adequate text without OCR.
This status does not assert that OCR has already been run.
