from pathlib import Path

import pytest

from vendor_risk.errors import ConfigError
from vendor_risk.library import load_checklist, load_vendor_docs, overall_risk
from vendor_risk.retrieve import COVERAGE_THRESHOLD, rank_sections, select_sections

ROOT = Path(__file__).resolve().parents[1]
CHECKLIST = ROOT / "samples" / "checklist.csv"
CEDARFINCH = ROOT / "samples" / "vendors" / "cedarfinch"
HOLLOWBROOK = ROOT / "samples" / "vendors" / "hollowbrook"

CEDARFINCH_EXPECTED = {
    "MFA": ("access-control.md", "Multi-factor authentication"),
    "ENC": ("encryption.md", "Encrypted at rest and in transit"),
    "IR": ("incident-response.md", "Customers receive incident notice"),
    "BKP": ("backup-and-recovery.md", "Backups and restore testing"),
    "SUB": ("subprocessors.md", "Subprocessor list"),
    "ACC": ("access-control.md", "Access reviews"),
    "VUL": ("vulnerability-management.md", "Vulnerabilities identified and remediated"),
    "DEL": ("data-deletion.md", "Customer data is deleted when the contract ends"),
}

HOLLOWBROOK_EXPECTED = {
    "MFA": ("access-control.md", "Multi-factor authentication"),
    "ENC": ("encryption.md", "Encrypted at rest and in transit"),
    "IR": ("incident-response.md", "Customers receive incident notice"),
    "BKP": ("backup-and-recovery.md", "Backups"),
    "ACC": ("access-control.md", "Access reviews"),
    "VUL": ("vulnerability-management.md", "Vulnerabilities identified and remediated"),
    "DEL": ("data-deletion.md", "Customer data is deleted when the contract ends"),
}


@pytest.fixture(scope="module")
def cedarfinch():
    sections = load_vendor_docs(CEDARFINCH)
    requirements = {item.id: item for item in load_checklist(CHECKLIST)}
    return sections, requirements


@pytest.fixture(scope="module")
def hollowbrook():
    sections = load_vendor_docs(HOLLOWBROOK)
    requirements = {item.id: item for item in load_checklist(CHECKLIST)}
    return sections, requirements


def test_sample_checklist_lists_eight_requirements():
    requirements = load_checklist(CHECKLIST)
    assert [item.id for item in requirements] == [
        "MFA",
        "ENC",
        "IR",
        "BKP",
        "SUB",
        "ACC",
        "VUL",
        "DEL",
    ]


@pytest.mark.parametrize("qid", list(CEDARFINCH_EXPECTED))
def test_cedarfinch_retrieval_picks_the_section(cedarfinch, qid):
    sections, requirements = cedarfinch
    filename, heading = CEDARFINCH_EXPECTED[qid]
    ranked = rank_sections(requirements[qid].text, sections)
    selected = select_sections(ranked)
    assert selected, qid
    assert selected[0].section.filename == filename
    assert selected[0].section.heading == heading
    assert selected[0].score >= COVERAGE_THRESHOLD
    assert {item.section.filename for item in selected} == {filename}


@pytest.mark.parametrize("qid", list(HOLLOWBROOK_EXPECTED))
def test_hollowbrook_retrieval_picks_the_section(hollowbrook, qid):
    sections, requirements = hollowbrook
    filename, heading = HOLLOWBROOK_EXPECTED[qid]
    ranked = rank_sections(requirements[qid].text, sections)
    selected = select_sections(ranked)
    assert selected, qid
    assert selected[0].section.filename == filename
    assert selected[0].section.heading == heading
    assert selected[0].score >= COVERAGE_THRESHOLD
    assert {item.section.filename for item in selected} == {filename}


def test_hollowbrook_subprocessors_have_no_matching_section(hollowbrook):
    sections, requirements = hollowbrook
    ranked = rank_sections(requirements["SUB"].text, sections)
    assert ranked[0].score < COVERAGE_THRESHOLD
    assert select_sections(ranked) == []


def test_rank_is_deterministic(cedarfinch):
    sections, requirements = cedarfinch
    text = requirements["MFA"].text
    first = rank_sections(text, sections)
    second = rank_sections(text, sections)
    assert [(item.section.heading, item.score) for item in first] == [
        (item.section.heading, item.score) for item in second
    ]


def test_hollowbrook_notes_leave_the_sample_gaps():
    text = "\n".join(
        path.read_text(encoding="utf-8").lower() for path in sorted(HOLLOWBROOK.glob("*.md"))
    )
    assert "subprocessor" not in text
    assert "restore" not in text
    incident = (HOLLOWBROOK / "incident-response.md").read_text(encoding="utf-8").lower()
    assert "timely manner" in incident
    assert "when appropriate" in incident
    assert not any(character.isdigit() for character in incident)


def test_checklist_requires_columns(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("name,text\nA,Something\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="id, requirement"):
        load_checklist(path)


def test_checklist_row_needs_both_fields(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("id,requirement\nONLY,\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="id and a requirement"):
        load_checklist(path)


def test_vendor_docs_must_be_a_folder_of_markdown(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_vendor_docs(tmp_path / "missing")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ConfigError, match="no vendor markdown"):
        load_vendor_docs(empty)


def test_headingless_markdown_becomes_one_section(tmp_path):
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "notes.md").write_text(
        "Customer data is encrypted at rest and in transit.\n",
        encoding="utf-8",
    )
    sections = load_vendor_docs(folder)
    assert len(sections) == 1
    assert sections[0].filename == "notes.md"
    assert sections[0].heading == "notes"
    assert "encrypted" in sections[0].body


def test_overall_risk_counts_missing_and_partial_items():
    assert overall_risk(0) == "low"
    assert overall_risk(1) == "medium"
    assert overall_risk(2) == "medium"
    assert overall_risk(3) == "high"
    assert overall_risk(8) == "high"
