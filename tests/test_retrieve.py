from pathlib import Path

import pytest

from vendor_risk.library import load_checklist, load_vendor_docs
from vendor_risk.retrieve import COVERAGE_THRESHOLD, rank_sections, select_sections

ROOT = Path(__file__).resolve().parents[1]
CHECKLIST = ROOT / "samples" / "checklist.csv"
EXAMPLECO_NORTH = ROOT / "samples" / "vendors" / "exampleco-north"
EXAMPLECO_SOUTH = ROOT / "samples" / "vendors" / "exampleco-south"

STRONG_EXPECTED = {
    "MFA-1": ("multi-factor-authentication.md", "Multi-factor authentication"),
    "ENC-1": ("encryption.md", "Encryption at rest and in transit"),
    "IR-1": ("incident-notice.md", "Customer notice"),
    "BKP-1": ("backups.md", "Backup and restore testing"),
    "SUB-1": ("subprocessors.md", "Subprocessor list"),
    "ACC-1": ("access-review.md", "Access review"),
    "VUL-1": ("vulnerabilities.md", "Vulnerability management"),
    "DEL-1": ("data-deletion.md", "Data deletion"),
}
WEAK_EXPECTED = {
    "MFA-1": ("multi-factor-authentication.md", "Multi-factor authentication"),
    "ENC-1": ("encryption.md", "Encryption at rest and in transit"),
    "IR-1": ("incident-notice.md", "Customer notice"),
    "BKP-1": ("backups.md", "Backups"),
    "ACC-1": ("access-review.md", "Access review"),
    "VUL-1": ("vulnerabilities.md", "Vulnerability management"),
    "DEL-1": ("data-deletion.md", "Data deletion"),
}


@pytest.fixture(scope="module")
def exampleco_north():
    sections = load_vendor_docs(EXAMPLECO_NORTH)
    requirements = {item.id: item for item in load_checklist(CHECKLIST)}
    return sections, requirements


@pytest.fixture(scope="module")
def exampleco_south():
    sections = load_vendor_docs(EXAMPLECO_SOUTH)
    requirements = {item.id: item for item in load_checklist(CHECKLIST)}
    return sections, requirements


@pytest.mark.parametrize("rid", list(STRONG_EXPECTED))
def test_strong_vendor_retrieval_picks_the_section(exampleco_north, rid):
    sections, requirements = exampleco_north
    filename, heading = STRONG_EXPECTED[rid]
    ranked = rank_sections(requirements[rid].text, sections)
    selected = select_sections(ranked)
    assert selected, rid
    assert selected[0].section.filename == filename
    assert selected[0].section.heading == heading
    assert selected[0].score >= COVERAGE_THRESHOLD
    assert {item.section.filename for item in selected} == {filename}


@pytest.mark.parametrize("rid", list(WEAK_EXPECTED))
def test_weak_vendor_retrieval_picks_the_section(exampleco_south, rid):
    sections, requirements = exampleco_south
    filename, heading = WEAK_EXPECTED[rid]
    ranked = rank_sections(requirements[rid].text, sections)
    selected = select_sections(ranked)
    assert selected, rid
    assert selected[0].section.filename == filename
    assert selected[0].section.heading == heading
    assert selected[0].score >= COVERAGE_THRESHOLD
    assert {item.section.filename for item in selected} == {filename}


def test_weak_vendor_has_no_subprocessor_section(exampleco_south):
    sections, requirements = exampleco_south
    ranked = rank_sections(requirements["SUB-1"].text, sections)
    assert ranked[0].score < COVERAGE_THRESHOLD
    assert select_sections(ranked) == []


def test_unrelated_words_are_not_selected(exampleco_north):
    sections, _requirements = exampleco_north
    ranked = rank_sections("Do you publish a public bug bounty payout table?", sections)
    assert ranked[0].score < COVERAGE_THRESHOLD
    assert select_sections(ranked) == []


def test_ranking_is_deterministic(exampleco_north):
    sections, requirements = exampleco_north
    text = requirements["ENC-1"].text
    first = [(item.section.filename, item.section.heading, item.score) for item in rank_sections(text, sections)]
    second = [(item.section.filename, item.section.heading, item.score) for item in rank_sections(text, sections)]
    assert first == second


def test_headingless_file_uses_the_filename(tmp_path):
    docs = tmp_path / "sampleco"
    docs.mkdir()
    (docs / "notes.md").write_text(
        "Customer data is encrypted at rest and encrypted in transit.\n",
        encoding="utf-8",
    )
    sections = load_vendor_docs(docs)
    assert len(sections) == 1
    assert sections[0].filename == "notes.md"
    assert sections[0].heading == "notes"
