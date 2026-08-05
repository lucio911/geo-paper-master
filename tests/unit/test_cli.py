from __future__ import annotations

import json

from typer.testing import CliRunner

from geo_paper_master.cli import app


def test_schema_validate_exit_codes(tmp_path) -> None:
    runner = CliRunner()
    document = tmp_path / "valid.json"
    document.write_text("{}", encoding="utf-8")
    missing_model = runner.invoke(app, ["schema", "validate", "--model", "missing", str(document)])
    assert missing_model.exit_code == 2
    invalid_finding = runner.invoke(
        app, ["schema", "validate", "--model", "review_finding", str(document)]
    )
    assert invalid_finding.exit_code == 1


def test_inspect_requires_new_out_directory_and_force_for_overwrite(tmp_path) -> None:
    runner = CliRunner()
    source = tmp_path / "paper.txt"
    source.write_text("Text [1].\nReferences\n[1] Author. 2020.", encoding="utf-8")
    output = tmp_path / "inspect-run"
    assert runner.invoke(app, ["inspect", str(source)]).exit_code == 2
    created = runner.invoke(app, ["inspect", str(source), "--out", str(output)])
    assert created.exit_code == 0
    assert (output / "document-manifest.json").is_file()
    parsed_path = output / "parsed-document.json"
    assert parsed_path.is_file()
    assert runner.invoke(app, ["inspect", str(source), "--out", str(output)]).exit_code == 3
    preserved = output / "unrelated.txt"
    preserved.write_text("keep", encoding="utf-8")
    forced = runner.invoke(app, ["inspect", str(source), "--out", str(output), "--force"])
    assert forced.exit_code == 0
    assert preserved.read_text(encoding="utf-8") == "keep"


def test_sanity_reads_parsed_json_and_writes_report_and_jsonl(tmp_path) -> None:
    runner = CliRunner()
    source = tmp_path / "paper.txt"
    source.write_text("Figure 1. Caption only.\nReferences\n[1] Author. 2020.", encoding="utf-8")
    inspect_output = tmp_path / "inspect-run"
    assert runner.invoke(app, ["inspect", str(source), "--out", str(inspect_output)]).exit_code == 0
    parsed_path = inspect_output / "parsed-document.json"
    sanity_output = tmp_path / "sanity-run"
    result = runner.invoke(app, ["sanity", str(parsed_path), "--out", str(sanity_output)])
    assert result.exit_code == 0
    report = json.loads((sanity_output / "sanity-report.json").read_text(encoding="utf-8"))
    lines = (sanity_output / "sanity-findings.jsonl").read_text(encoding="utf-8").splitlines()
    assert report["finding_count"] == len(lines)
    existing = runner.invoke(app, ["sanity", str(parsed_path), "--out", str(sanity_output)])
    assert existing.exit_code == 3
    forced = runner.invoke(
        app, ["sanity", str(parsed_path), "--out", str(sanity_output), "--force"]
    )
    assert forced.exit_code == 0


def test_cli_failure_does_not_create_run_directory(tmp_path) -> None:
    runner = CliRunner()
    output = tmp_path / "missing-run"
    missing_inspect = runner.invoke(
        app, ["inspect", str(tmp_path / "missing.txt"), "--out", str(output)]
    )
    assert missing_inspect.exit_code == 2
    assert not output.exists()
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{}", encoding="utf-8")
    assert runner.invoke(app, ["sanity", str(invalid), "--out", str(output)]).exit_code == 2
    assert not output.exists()
