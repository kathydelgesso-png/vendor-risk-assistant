import csv
import io
import json
import os
import re
import subprocess
import sys
import urllib.error
from pathlib import Path

from vendor_risk.cli import main
from vendor_risk.library import ASSESSMENT_COLUMNS, render_summary

ROOT = Path(__file__).resolve().parents[1]
CHECKLIST = ROOT / "samples" / "checklist.csv"
CEDARFINCH = ROOT / "samples" / "vendors" / "cedarfinch"
HOLLOWBROOK = ROOT / "samples" / "vendors" / "hollowbrook"

CEDARFINCH_STDOUT = """\
Vendor: cedarfinch
Overall: low risk
Met: 8
Partial: 0
Missing: 0
Need review: 0
"""

HOLLOWBROOK_STDOUT = """\
Vendor: hollowbrook
Overall: high risk
Met: 5
Partial: 2
Missing: 1
Need review: 3
"""


def _run(
    out: Path,
    vendor: Path,
    extra: list[str],
    key: str | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("ANTHROPIC_API_KEY", None)
    if key is not None:
        env["ANTHROPIC_API_KEY"] = key
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "vendor_risk",
            "assess",
            "--vendor-docs",
            str(vendor),
            "--checklist",
            str(CHECKLIST),
            "--out",
            str(out),
            *extra,
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == list(ASSESSMENT_COLUMNS)
        return list(reader)


def test_mock_cedarfinch_is_low_risk_and_deterministic(tmp_path):
    out = tmp_path / "nested" / "out"
    secret = "test-key-not-real"
    first = _run(out, CEDARFINCH, ["--mock"], key=secret)
    assert first.returncode == 0, first.stderr
    assert first.stdout == CEDARFINCH_STDOUT
    assert first.stderr == ""
    assert secret not in first.stdout
    assert secret not in first.stderr

    csv_path = out / "cedarfinch-assessment.csv"
    summary_path = out / "cedarfinch-summary.md"
    rows = _rows(csv_path)
    assert [row["id"] for row in rows] == [
        "MFA",
        "ENC",
        "IR",
        "BKP",
        "SUB",
        "ACC",
        "VUL",
        "DEL",
    ]
    for row in rows:
        assert row["rating"] == "met"
        assert row["confidence"] == "high"
        assert row["needs_review"] == "false"
        assert row["citation"]
        assert row["rationale"]
        assert secret not in row["rationale"]
    by_id = {row["id"]: row for row in rows}
    assert by_id["MFA"]["citation"] == "access-control.md: Multi-factor authentication"
    assert by_id["ENC"]["citation"] == "encryption.md: Encrypted at rest and in transit"
    assert by_id["BKP"]["citation"] == "backup-and-recovery.md: Backups and restore testing"
    assert by_id["SUB"]["citation"] == "subprocessors.md: Subprocessor list"

    summary = summary_path.read_text(encoding="utf-8")
    assert "Overall rating: low risk" in summary
    assert "No gaps. Every requirement was rated met." in summary
    assert "No questions. Nothing was missing or partial." in summary
    assert secret not in summary
    assert secret not in csv_path.read_text(encoding="utf-8")

    second = _run(out, CEDARFINCH, ["--mock"], key=secret)
    assert second.returncode == 0, second.stderr
    assert second.stdout == first.stdout
    assert _rows(csv_path) == rows
    assert summary_path.read_text(encoding="utf-8") == summary


def test_mock_hollowbrook_flags_the_three_gaps(tmp_path):
    out = tmp_path / "out"
    result = _run(out, HOLLOWBROOK, ["--mock"])
    assert result.returncode == 0, result.stderr
    assert result.stdout == HOLLOWBROOK_STDOUT

    rows = _rows(out / "hollowbrook-assessment.csv")
    by_id = {row["id"]: row for row in rows}
    assert by_id["IR"]["rating"] == "partial"
    assert by_id["IR"]["needs_review"] == "true"
    assert by_id["IR"]["citation"] == "incident-response.md: Customers receive incident notice"
    assert "concrete commitment" in by_id["IR"]["rationale"]

    assert by_id["BKP"]["rating"] == "partial"
    assert by_id["BKP"]["needs_review"] == "true"
    assert by_id["BKP"]["citation"] == "backup-and-recovery.md: Backups"
    assert "restore testing is performed" in by_id["BKP"]["rationale"]

    assert by_id["SUB"]["rating"] == "missing"
    assert by_id["SUB"]["needs_review"] == "true"
    assert by_id["SUB"]["citation"] == ""
    assert by_id["SUB"]["confidence"] == "low"
    assert "do not cover" in by_id["SUB"]["rationale"]

    for qid in ("MFA", "ENC", "ACC", "VUL", "DEL"):
        assert by_id[qid]["rating"] == "met"
        assert by_id[qid]["needs_review"] == "false"
        assert by_id[qid]["citation"]

    summary = (out / "hollowbrook-summary.md").read_text(encoding="utf-8")
    assert "Overall rating: high risk" in summary
    assert "Citation: none." in summary
    assert "restore testing is performed" in summary
    assert "We did not find this in the documents you provided." in summary
    assert "The documents you provided only partly address this." in summary
    assert summary.count("\n1. ") == 1
    assert "2. IR:" in summary or "2. BKP:" in summary
    assert "3. " in summary


def test_two_vendors_keep_separate_output_files(tmp_path):
    out = tmp_path / "out"
    assert _run(out, CEDARFINCH, ["--mock"]).returncode == 0
    assert _run(out, HOLLOWBROOK, ["--mock"]).returncode == 0
    assert (out / "cedarfinch-assessment.csv").is_file()
    assert (out / "cedarfinch-summary.md").is_file()
    assert (out / "hollowbrook-assessment.csv").is_file()
    assert (out / "hollowbrook-summary.md").is_file()
    cedar = (out / "cedarfinch-summary.md").read_text(encoding="utf-8")
    hollow = (out / "hollowbrook-summary.md").read_text(encoding="utf-8")
    assert "Overall rating: low risk" in cedar
    assert "Overall rating: high risk" in hollow


def test_missing_api_key_fails_without_mock(tmp_path):
    out = tmp_path / "out"
    result = _run(out, CEDARFINCH, [])
    assert result.returncode == 2
    assert not out.exists()
    assert "ANTHROPIC_API_KEY" in result.stderr
    assert "--mock" in result.stderr
    assert result.stdout == ""


def test_blank_api_key_is_treated_as_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "   ")
    out = tmp_path / "out"
    code = main(
        [
            "assess",
            "--vendor-docs",
            str(CEDARFINCH),
            "--checklist",
            str(CHECKLIST),
            "--out",
            str(out),
        ]
    )
    assert code == 2
    assert not out.exists()
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_bad_input_exits_with_config_status(tmp_path, capsys):
    out = tmp_path / "out"
    missing_checklist = main(
        [
            "assess",
            "--vendor-docs",
            str(CEDARFINCH),
            "--checklist",
            str(tmp_path / "missing.csv"),
            "--out",
            str(out),
            "--mock",
        ]
    )
    assert missing_checklist == 2
    assert "checklist not found" in capsys.readouterr().err

    blocked = tmp_path / "not-a-directory"
    blocked.write_text("nope", encoding="utf-8")
    code = main(
        [
            "assess",
            "--vendor-docs",
            str(CEDARFINCH),
            "--checklist",
            str(CHECKLIST),
            "--out",
            str(blocked),
            "--mock",
        ]
    )
    assert code == 2
    assert "not a directory" in capsys.readouterr().err
    assert blocked.read_text(encoding="utf-8") == "nope"


def test_live_mode_skips_the_model_when_nothing_matches(tmp_path, monkeypatch, capsys):
    secret = "test-key-not-real"
    calls = {"count": 0}

    def fake_urlopen(request, timeout=0):
        calls["count"] += 1
        raw = request.data.decode("utf-8")
        body = json.loads(raw)
        assert secret not in raw
        assert body["model"] == "claude-sonnet-5-5"
        content = body["messages"][0]["content"]
        assert "Vendor excerpts:" in content
        assert "Do not guess" in body["system"]
        citation = re.search(r"Citation: (.+)", content).group(1).strip()
        answer = {
            "rating": "met",
            "rationale": "Rated only from the excerpts.",
            "citation": citation,
            "confidence": "high",
        }
        payload = json.dumps({"content": [{"type": "text", "text": json.dumps(answer)}]})
        return _Response(payload)

    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    monkeypatch.setattr("vendor_risk.draft.urllib.request.urlopen", fake_urlopen)
    out = tmp_path / "out"
    code = main(
        [
            "assess",
            "--vendor-docs",
            str(HOLLOWBROOK),
            "--checklist",
            str(CHECKLIST),
            "--out",
            str(out),
        ]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert calls["count"] == 7
    assert secret not in captured.out
    assert secret not in captured.err
    assert "Overall: medium risk" in captured.out
    assert "Missing: 1" in captured.out
    rows = _rows(out / "hollowbrook-assessment.csv")
    by_id = {row["id"]: row for row in rows}
    assert by_id["SUB"]["rating"] == "missing"
    assert by_id["SUB"]["citation"] == ""
    assert by_id["SUB"]["needs_review"] == "true"
    assert "do not cover" in by_id["SUB"]["rationale"]
    assert by_id["MFA"]["rating"] == "met"
    assert by_id["MFA"]["confidence"] == "high"
    assert by_id["MFA"]["needs_review"] == "false"
    assert by_id["MFA"]["rationale"] == "Rated only from the excerpts."
    assert by_id["MFA"]["citation"] == "access-control.md: Multi-factor authentication"
    written = (out / "hollowbrook-assessment.csv").read_text(encoding="utf-8")
    summary = (out / "hollowbrook-summary.md").read_text(encoding="utf-8")
    assert secret not in written
    assert secret not in summary


def test_api_failure_does_not_write_output_or_the_key(tmp_path, monkeypatch, capsys):
    secret = "test-key-not-real"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)

    def fake_urlopen(request, timeout=0):
        raise urllib.error.HTTPError(
            url="https://api.anthropic.com/v1/messages",
            code=401,
            msg="unauthorized",
            hdrs=None,
            fp=io.BytesIO(f"rejected {secret}".encode()),
        )

    monkeypatch.setattr("vendor_risk.draft.urllib.request.urlopen", fake_urlopen)
    out = tmp_path / "nested" / "out"
    code = main(
        [
            "assess",
            "--vendor-docs",
            str(CEDARFINCH),
            "--checklist",
            str(CHECKLIST),
            "--out",
            str(out),
        ]
    )
    err = capsys.readouterr().err
    assert code == 1
    assert not out.exists()
    assert "401" in err
    assert secret not in err
    assert "[redacted]" in err


def test_summary_asks_a_question_for_one_partial_item():
    rows = [
        {
            "id": "MFA",
            "requirement": "Multi-factor authentication is required.",
            "rating": "met",
            "rationale": "It is required.",
            "citation": "access-control.md: Multi-factor authentication",
            "confidence": "high",
            "needs_review": "false",
        },
        {
            "id": "IR",
            "requirement": "Customers receive notice within a stated number of hours.",
            "rating": "partial",
            "rationale": "The notice gives no number of hours.",
            "citation": "incident-response.md: Customers receive incident notice",
            "confidence": "medium",
            "needs_review": "true",
        },
    ]
    text = render_summary("example", rows)
    assert "Overall rating: medium risk" in text
    assert "Medium risk means one or two." in text
    assert "1. IR: The documents you provided only partly address this." in text
    assert "Can you send the missing detail?" in text


def test_help_lists_the_default_model():
    result = subprocess.run(
        [sys.executable, "-m", "vendor_risk", "assess", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "--vendor-docs" in result.stdout
    assert "--checklist" in result.stdout
    assert "--mock" in result.stdout
    assert "claude-sonnet-5-5" in result.stdout


def test_readme_documents_the_risk_rule_and_leaves_the_demo_blank():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Low risk: none are missing or partial." in readme
    assert "Medium risk: one or two are missing or partial." in readme
    assert "High risk: three or more are missing or partial." in readme
    assert "Demo (real run)" in readme
    demo = readme.split("## Demo (real run)", 1)[1]
    body = demo.split("\n## ", 1)[0].strip()
    assert body == "TODO"
    assert "—" not in readme
    assert "–" not in readme
    assert "SOC" not in readme
    assert "ISO" not in readme
    assert CEDARFINCH_STDOUT.strip() in readme
    assert HOLLOWBROOK_STDOUT.strip() in readme


def test_workflow_and_gitignore_keep_secrets_and_output_out_of_git():
    workflow = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    lowered = workflow.lower()
    assert "secret" not in lowered
    assert "anthropic" not in lowered
    assert "pytest" in workflow
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "out/" in gitignore
    assert ".env" in gitignore


class _Response:
    def __init__(self, payload: str):
        self._payload = payload.encode("utf-8")

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False
