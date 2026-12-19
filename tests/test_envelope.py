"""Regression tests for deterministic, versioned report envelopes."""

from __future__ import annotations

import hashlib
import json

from catch.lens import analyze_repository
from catch.lens.envelope import AnalysisEnvelope, canonical_json


def test_envelope_digest_is_canonical(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    analysis = analyze_repository(tmp_path)
    envelope = AnalysisEnvelope.from_analysis(analysis)
    payload = envelope.to_dict()
    assert payload["schema_version"] == 1
    assert payload["digest_algorithm"] == "sha256"
    expected = hashlib.sha256(canonical_json(payload["report"])).hexdigest()
    assert payload["digest"] == expected
    assert envelope.verify()


def test_repeated_analysis_has_identical_envelope(tmp_path):
    (tmp_path / "a.py").write_text("def answer():\n    return 42\n", encoding="utf-8")
    first = AnalysisEnvelope.from_analysis(analyze_repository(tmp_path))
    second = AnalysisEnvelope.from_analysis(analyze_repository(tmp_path))
    assert first.to_dict() == second.to_dict()


def test_report_change_changes_digest(tmp_path):
    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    first = AnalysisEnvelope.from_analysis(analyze_repository(tmp_path))
    path.write_text("x = 1\ny = 2\n", encoding="utf-8")
    second = AnalysisEnvelope.from_analysis(analyze_repository(tmp_path))
    assert first.digest != second.digest


def test_digest_does_not_depend_on_dictionary_order():
    assert canonical_json({"b": 2, "a": 1}) == canonical_json({"a": 1, "b": 2})


def test_envelope_json_is_serializable(tmp_path):
    (tmp_path / "a.py").write_text("import os\n", encoding="utf-8")
    payload = AnalysisEnvelope.from_analysis(analyze_repository(tmp_path)).to_dict()
    assert json.loads(json.dumps(payload)) == payload


def test_cli_envelope(tmp_path):
    import subprocess
    import sys

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "catch",
            "analyze",
            str(tmp_path),
            "--format",
            "envelope",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    expected = hashlib.sha256(canonical_json(payload["report"])).hexdigest()
    assert payload["digest"] == expected
    assert payload["report"]["statistics"]["files_total"] == 1
