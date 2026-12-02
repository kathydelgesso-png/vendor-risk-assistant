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
from vendor_risk.library import COLUMNS, render_summary

ROOT = Path(__file__).resolve().parents[1]
CHECKLIST = ROOT / "samples" / "checklist.csv"
VENDORS = ROOT / "samples" / "vendors"
IDS = ["MFA-1", "ENC-1", "IR-1", "BKP-1", "SUB-1", "ACC-1", "VUL-1", "DEL-1"]
WEAK_GAPS = {"IR-1", "BKP-1", "SUB-1"}


def _run(vendor: str, out: Path, extra: list[str], key: str | None = None) -> subprocess.CompletedProcess[str]:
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
            str(VENDORS / vendor),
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
        assert reader.fieldnames == list(COLUMNS)
        return list(reader)


def test_mock_strong_vendor_is_low_risk_and_deterministic(tmp_path):
    out = tmp_path / "nested" / "out"
    first = _run("exampleco-north", out, ["--mock"])
    assert first.returncode == 0, first.stderr
    assert "Vendor: exampleco-north" in first.stdout
    assert "Overall: low risk" in first.stdout
    assert "Met: 8" in first.stdout
    assert "Partial: 0" in first.stdout
    assert "Missing: 0" in first.stdout
    assert "Need review: 0" in first.stdout
    assert "ANTHROPIC_API_KEY" not in first.stdout

    csv_path = out / "exampleco-north-assessment.csv"
    summary_path = out / "exampleco-north-summary.md"
    rows = _rows(csv_path)
    assert [row["id"] for row in rows] == IDS
    for row in rows:
        assert row["rating"] == "met"
        assert row["confidence"] == "high"
        assert row["needs_review"] == "false"
        assert row["citation"]
        assert row["rationale"]
    summary = summary_path.read_text(encoding="utf-8")
    first_csv = csv_path.read_text(encoding="utf-8")
    assert summary.startswith("# Vendor risk summary: exampleco-north\n")
    assert "Overall rating: low risk" in summary
    assert "No gaps. Every requirement was rated met." in summary
    assert "No follow-up questions." in summary
    assert "The total here is 0." in summary

    second = _run("exampleco-north", out, ["--mock"])
    assert second.returncode == 0, second.stderr
    assert second.stdout == first.stdout
    assert csv_path.read_text(encoding="utf-8") == first_csv
    assert _rows(csv_path) == rows
    assert summary_path.read_text(encoding="utf-8") == summary


def test_mock_weak_vendor_flags_the_gaps(tmp_path):
    out = tmp_path / "out"
    result = _run("exampleco-south", out, ["--mock"])
    assert result.returncode == 0, result.stderr
    assert "Overall: high risk" in result.stdout
    assert "Met: 5" in result.stdout
    assert "Partial: 2" in result.stdout
    assert "Missing: 1" in result.stdout
    assert "Need review: 3" in result.stdout

    rows = _rows(out / "exampleco-south-assessment.csv")
    by_id = {row["id"]: row for row in rows}
    assert by_id["IR-1"]["rating"] == "partial"
    assert by_id["IR-1"]["confidence"] == "medium"
    assert by_id["IR-1"]["needs_review"] == "true"
    assert by_id["IR-1"]["citation"] == "incident-notice.md: Customer notice"
    assert "stated" not in by_id["IR-1"]["rationale"]
    assert "time" not in by_id["IR-1"]["rationale"]

    assert by_id["BKP-1"]["rating"] == "partial"
    assert by_id["BKP-1"]["needs_review"] == "true"
    assert by_id["BKP-1"]["citation"] == "backups.md: Backups"
    assert "restore" not in by_id["BKP-1"]["rationale"]
    assert "test" not in by_id["BKP-1"]["rationale"]

    assert by_id["SUB-1"]["rating"] == "missing"
    assert by_id["SUB-1"]["confidence"] == "low"
    assert by_id["SUB-1"]["needs_review"] == "true"
    assert by_id["SUB-1"]["citation"] == ""
    assert "do not cover" in by_id["SUB-1"]["rationale"]

    for rid in IDS:
        row = by_id[rid]
        if rid in WEAK_GAPS:
            assert row["needs_review"] == "true"
        else:
            assert row["rating"] == "met"
            assert row["confidence"] == "high"
            assert row["needs_review"] == "false"
            assert row["citation"]

    summary = (out / "exampleco-south-summary.md").read_text(encoding="utf-8")
    assert "Overall rating: high risk" in summary
    assert "The total here is 4." in summary
    assert "### IR-1 (partial)" in summary
    assert "### BKP-1 (partial)" in summary
    assert "### SUB-1 (missing)" in summary
    assert "Citation: none" in summary
    follow_ups = summary.split("## Follow-up questions", 1)[1]
    assert "1. Which part of this requirement is not in the documents you sent?" in follow_ups
    assert "3. How do you meet this requirement, and which document describes it?" in follow_ups
    assert "Multi-factor authentication is required" not in follow_ups


def test_mock_citation_names_file_and_heading(tmp_path):
    out = tmp_path / "out"
    result = _run("exampleco-north", out, ["--mock"])
    assert result.returncode == 0, result.stderr
    by_id = {row["id"]: row for row in _rows(out / "exampleco-north-assessment.csv")}
    assert (
        by_id["MFA-1"]["citation"]
        == "multi-factor-authentication.md: Multi-factor authentication"
    )
    assert by_id["ENC-1"]["citation"] == "encryption.md: Encryption at rest and in transit"
    assert by_id["IR-1"]["citation"] == "incident-notice.md: Customer notice"
    assert by_id["BKP-1"]["citation"] == "backups.md: Backup and restore testing"
    assert by_id["SUB-1"]["citation"] == "subprocessors.md: Subprocessor list"
    assert by_id["DEL-1"]["citation"] == "data-deletion.md: Data deletion"


def test_mock_output_does_not_depend_on_the_model_id(tmp_path):
    first_dir = tmp_path / "a"
    second_dir = tmp_path / "b"
    first = _run("exampleco-north", first_dir, ["--mock", "--model", "claude-sonnet-5-5"])
    second = _run("exampleco-north", second_dir, ["--mock", "--model", "other-model"])
    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    assert (first_dir / "exampleco-north-assessment.csv").read_text(encoding="utf-8") == (
        second_dir / "exampleco-north-assessment.csv"
    ).read_text(encoding="utf-8")
    assert (first_dir / "exampleco-north-summary.md").read_text(encoding="utf-8") == (
        second_dir / "exampleco-north-summary.md"
    ).read_text(encoding="utf-8")


def test_mock_does_not_call_the_api(tmp_path, monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("mock tried to call the API")

    monkeypatch.setattr("vendor_risk.draft.urllib.request.urlopen", boom)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    out = tmp_path / "out"
    code = main(
        [
            "assess",
            "--vendor-docs",
            str(VENDORS / "exampleco-north"),
            "--checklist",
            str(CHECKLIST),
            "--out",
            str(out),
            "--mock",
        ]
    )
    assert code == 0
    assert (out / "exampleco-north-assessment.csv").is_file()


def test_missing_api_key_fails_without_mock(tmp_path):
    out = tmp_path / "out"
    result = _run("exampleco-north", out, [])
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
            str(VENDORS / "exampleco-north"),
            "--checklist",
            str(CHECKLIST),
            "--out",
            str(out),
        ]
    )
    assert code == 2
    assert not out.exists()
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_live_mode_skips_the_model_when_nothing_matches(tmp_path, monkeypatch, capsys):
    secret = "test-key-not-real"
    calls = {"count": 0, "requirements": []}

    def fake_urlopen(request, timeout=0):
        calls["count"] += 1
        raw = request.data.decode("utf-8")
        body = json.loads(raw)
        assert secret not in raw
        assert body["model"] == "claude-sonnet-5-5"
        content = body["messages"][0]["content"]
        assert "Vendor excerpts:" in content
        requirement = content.split("Requirement:\n", 1)[1].split("\n\nVendor excerpts:", 1)[0]
        calls["requirements"].append(requirement)
        citations = re.findall(r"Citation: (.+)", content)
        answer = {
            "rating": "met",
            "rationale": "Rated only from the excerpts.",
            "citations": citations[:1],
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
            str(VENDORS / "exampleco-south"),
            "--checklist",
            str(CHECKLIST),
            "--out",
            str(out),
        ]
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert calls["count"] == 7
    assert all("subprocessors" not in text for text in calls["requirements"])
    assert secret not in captured.out
    assert secret not in captured.err
    rows = _rows(out / "exampleco-south-assessment.csv")
    by_id = {row["id"]: row for row in rows}
    assert by_id["SUB-1"]["rating"] == "missing"
    assert by_id["SUB-1"]["citation"] == ""
    assert by_id["SUB-1"]["needs_review"] == "true"
    assert "do not cover" in by_id["SUB-1"]["rationale"]
    assert by_id["MFA-1"]["rating"] == "met"
    assert by_id["MFA-1"]["rationale"] == "Rated only from the excerpts."
    assert by_id["MFA-1"]["confidence"] == "high"
    assert by_id["MFA-1"]["needs_review"] == "false"
    assert by_id["MFA-1"]["citation"] == "multi-factor-authentication.md: Multi-factor authentication"
    text = (out / "exampleco-south-assessment.csv").read_text(encoding="utf-8")
    summary = (out / "exampleco-south-summary.md").read_text(encoding="utf-8")
    assert secret not in text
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
    out = tmp_path / "out"
    code = main(
        [
            "assess",
            "--vendor-docs",
            str(VENDORS / "exampleco-north"),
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


def test_bad_checklist_exits_2(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("name,text\n1,hello\n", encoding="utf-8")
    out = tmp_path / "out"
    code = main(
        [
            "assess",
            "--vendor-docs",
            str(VENDORS / "exampleco-north"),
            "--checklist",
            str(bad),
            "--out",
            str(out),
            "--mock",
        ]
    )
    assert code == 2
    assert not out.exists()


def test_duplicate_requirement_id_exits_2(tmp_path, capsys):
    bad = tmp_path / "dup.csv"
    bad.write_text(
        "id,requirement\nA,One control is documented.\nA,Another control is documented.\n",
        encoding="utf-8",
    )
    code = main(
        [
            "assess",
            "--vendor-docs",
            str(VENDORS / "exampleco-north"),
            "--checklist",
            str(bad),
            "--out",
            str(tmp_path / "out"),
            "--mock",
        ]
    )
    assert code == 2
    assert "duplicate requirement id" in capsys.readouterr().err


def test_empty_vendor_folder_exits_2(tmp_path, capsys):
    docs = tmp_path / "emptyco"
    docs.mkdir()
    out = tmp_path / "out"
    code = main(
        [
            "assess",
            "--vendor-docs",
            str(docs),
            "--checklist",
            str(CHECKLIST),
            "--out",
            str(out),
            "--mock",
        ]
    )
    assert code == 2
    assert not out.exists()
    assert "no vendor markdown files" in capsys.readouterr().err


def test_out_path_that_is_a_file_exits_2(tmp_path, capsys):
    out = tmp_path / "out"
    out.write_text("not a directory", encoding="utf-8")
    code = main(
        [
            "assess",
            "--vendor-docs",
            str(VENDORS / "exampleco-north"),
            "--checklist",
            str(CHECKLIST),
            "--out",
            str(out),
            "--mock",
        ]
    )
    assert code == 2
    assert out.is_file()
    assert "not a directory" in capsys.readouterr().err


def test_summary_uses_the_count_for_a_single_missing_item():
    rows = [
        {
            "id": "A",
            "requirement": "Alpha control is documented.",
            "rating": "missing",
            "rationale": "The vendor documents do not cover this requirement.",
            "citation": "",
            "confidence": "low",
            "needs_review": "true",
        }
    ]
    text = render_summary("sampleco", rows)
    assert "Overall rating: medium risk" in text
    assert "The total here is 2." in text
    assert "Citation: none" in text
    assert "How do you meet this requirement, and which document describes it?" in text


class _Response:
    def __init__(self, payload: str):
        self._payload = payload.encode("utf-8")

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False
