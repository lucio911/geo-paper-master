# Geo Master

Geo Master serves geotechnical engineering researchers with a Python 3.11+
foundation for evidence-grounded paper diagnosis, submission preparation,
peer-review simulation, and domain rule distillation. Its current Stage 2C
implements only deterministic local parsing and structural sanity checks:
frozen parse artifacts and finding-only structural checks for TXT, Markdown,
TeX, HTML, DOCX, and PDF. Its parsers are source-only and local: TeX is never
compiled or followed through `input`/`bib` files, HTML never loads linked
resources, and PDF never runs OCR. It does not perform network retrieval,
semantic review, source-truth verification, or rule activation. Stage 2C
reports only deterministic figure/table and citation structure mismatches; it
does not judge figure contents or scholarly validity, and it is not yet a
semantic review engine.

Transportation, ocean, materials, and AI papers are in scope only when the
research object or core mechanism is geotechnical; "civil engineering" is not
an unbounded scope.

## Install

```powershell
pip install -e ".[dev]"
```

## Commands

```powershell
geo-paper-master --help
geo-paper-master schema export --output schemas
geo-paper-master schema validate --model review_finding tests/fixtures/valid_finding.json
geo-paper-master inspect manuscript.docx --out runs/inspect-001
geo-paper-master sanity runs/inspect-001/parsed-document.json --out runs/sanity-001
```

Read [the evidence contract](skills/geo-paper-master/references/evidence-contract.md)
and [the output contract](skills/geo-paper-master/references/output-contract.md)
and [the parsing contract](skills/geo-paper-master/references/parsing-contract.md)
before integrating a review engine.

The staged corpus and review implementation is specified in the
[Chinese execution plan](docs/EXECUTION_PLAN.zh-CN.md). It treats ten-year
distillation as broad metadata coverage plus a lawfully available full-text
subset, not indiscriminate PDF collection.
