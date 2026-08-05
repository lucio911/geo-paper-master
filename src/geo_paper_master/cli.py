"""Deterministic Stage 1 contracts and Stage 2A local artifact CLI."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from .models import ParsedDocument
from .parser import inspect_document
from .sanity import run_sanity_checks
from .schema_export import SCHEMA_MODELS, export_schemas

app = typer.Typer(
    help="Geo Paper Master local contracts and Stage 2A structural checks.",
    no_args_is_help=True,
)
schema_app = typer.Typer(help="Export or validate public data contracts.", no_args_is_help=True)
app.add_typer(schema_app, name="schema")


def _prepare_run_dir(output: Path, force: bool) -> None:
    if output.exists() and not force:
        typer.echo(f"output already exists: {output}", err=True)
        raise typer.Exit(code=3)
    if output.exists() and not output.is_dir():
        typer.echo(f"output is not a directory: {output}", err=True)
        raise typer.Exit(code=2)
    output.mkdir(parents=True, exist_ok=True)


def _write_json_atomic(path: Path, payload: object) -> None:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
    ) as temporary:
        temporary.write(rendered)
        temporary_path = Path(temporary.name)
    os.replace(temporary_path, path)


def _write_jsonl_atomic(path: Path, items: list[object]) -> None:
    rendered = "".join(
        json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n" for item in items
    )
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
    ) as temporary:
        temporary.write(rendered)
        temporary_path = Path(temporary.name)
    os.replace(temporary_path, path)


def _inspect_or_exit(document: Path) -> ParsedDocument:
    try:
        return inspect_document(document)
    except (FileNotFoundError, ValueError, OSError) as error:
        typer.echo(f"inspection failed: {error}", err=True)
        raise typer.Exit(code=2) from error


@app.command("inspect")
def inspect(
    document: Annotated[
        Path, typer.Argument(help="Local TXT, MD, TEX, HTML, DOCX, or PDF document.")
    ],
    output: Annotated[Path, typer.Option("--out", help="New run directory for JSON artifacts.")],
    force: Annotated[
        bool, typer.Option("--force", help="Allow writing into an existing run directory.")
    ] = False,
) -> None:
    """Write document-manifest.json and parsed-document.json; no OCR or network access."""
    parsed = _inspect_or_exit(document)
    _prepare_run_dir(output, force)
    _write_json_atomic(output / "document-manifest.json", parsed.manifest.model_dump(mode="json"))
    _write_json_atomic(output / "parsed-document.json", parsed.model_dump(mode="json"))
    typer.echo(output.as_posix())


@app.command("sanity")
def sanity(
    parsed_document: Annotated[
        Path, typer.Argument(help="Parsed-document.json produced by inspect.")
    ],
    output: Annotated[Path, typer.Option("--out", help="New run directory for JSON artifacts.")],
    force: Annotated[
        bool, typer.Option("--force", help="Allow writing into an existing run directory.")
    ] = False,
) -> None:
    """Read a parsed artifact and write finding-only sanity outputs without reparsing source."""
    try:
        parsed = ParsedDocument.model_validate_json(parsed_document.read_text(encoding="utf-8"))
    except (OSError, ValidationError, json.JSONDecodeError) as error:
        typer.echo(f"invalid parsed document: {error}", err=True)
        raise typer.Exit(code=2) from error
    report = run_sanity_checks(parsed)
    _prepare_run_dir(output, force)
    _write_json_atomic(output / "sanity-report.json", report.model_dump(mode="json"))
    _write_jsonl_atomic(
        output / "sanity-findings.jsonl",
        [finding.model_dump(mode="json") for finding in report.findings],
    )
    typer.echo(output.as_posix())


@schema_app.command("export")
def schema_export(
    output: Annotated[Path, typer.Option("--output", "-o", help="Destination directory.")] = Path(
        "schemas"
    ),
) -> None:
    """Export canonical JSON Schema files."""
    for path in export_schemas(output):
        typer.echo(path.as_posix())


@schema_app.command("validate")
def schema_validate(
    document: Annotated[Path, typer.Argument(help="JSON document to validate.")],
    model: Annotated[str, typer.Option("--model", "-m", help="Schema model name.")],
) -> None:
    """Validate JSON with a public Pydantic contract."""
    try:
        payload = json.loads(document.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        typer.echo(f"invalid JSON input: {error}", err=True)
        raise typer.Exit(code=2) from error
    try:
        SCHEMA_MODELS[model].model_validate(payload)
    except KeyError:
        typer.echo(f"unknown model: {model}", err=True)
        raise typer.Exit(code=2) from None
    except ValidationError as error:
        typer.echo(error.json(), err=True)
        raise typer.Exit(code=1) from None
    typer.echo(f"valid: {document.as_posix()} ({model})")
