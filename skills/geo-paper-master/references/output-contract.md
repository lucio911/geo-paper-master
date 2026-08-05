# Output contract

## Public records

Use `DocumentManifest` to identify a source safely, `ArticleCard` to aggregate
anchors and findings, and `ReviewFinding` to state a reviewable claim with at
least one `ClaimEvidence` item. Use `ExternalSource` only for retrieved sources
and `ApprovalRecord` only for independent approval decisions.

## Boundaries

Stage 1 validates data shape and provenance fields. It does not parse PDFs or
DOCX files, retrieve literature, perform semantic review, rank findings, or
approve rules. Consumers must keep those later-stage outputs distinguishable
from validated Stage 1 records.

JSON Schema validates portable structural shape only. Validate cross-field and
cross-record constraints with the package CLI or Pydantic models; do not treat
a JSON Schema pass as a complete semantic or approval decision.
