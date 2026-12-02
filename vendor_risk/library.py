"""Load a checklist CSV and split vendor markdown into sections."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from vendor_risk.errors import ConfigError

HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
COLUMNS = (
    "id",
    "requirement",
    "rating",
    "rationale",
    "citation",
    "confidence",
    "needs_review",
)
_SLUG = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")


@dataclass(frozen=True)
class Requirement:
    id: str
    text: str


@dataclass(frozen=True)
class Section:
    filename: str
    heading: str
    body: str


def citation_for(section: Section) -> str:
    return f"{section.filename}: {section.heading}"


def vendor_name(directory: Path) -> str:
    name = directory.name
    if not _SLUG.fullmatch(name):
        raise ConfigError(
            "vendor folder name must use letters, numbers, and hyphens: "
            f"{directory}"
        )
    return name


def load_checklist(path: Path) -> list[Requirement]:
    if not path.is_file():
        raise ConfigError(f"checklist not found: {path}")
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        if "id" not in fieldnames or "requirement" not in fieldnames:
            raise ConfigError("checklist CSV must have columns: id, requirement")
        requirements: list[Requirement] = []
        seen: set[str] = set()
        for row in reader:
            rid = (row.get("id") or "").strip()
            text = (row.get("requirement") or "").strip()
            if not rid and not text:
                continue
            if not rid or not text:
                raise ConfigError("each checklist row needs an id and a requirement")
            if rid in seen:
                raise ConfigError(f"duplicate requirement id: {rid}")
            seen.add(rid)
            requirements.append(Requirement(rid, text))
    if not requirements:
        raise ConfigError(f"checklist has no requirements: {path}")
    return requirements


def parse_document(path: Path) -> list[Section]:
    text = path.read_text(encoding="utf-8")
    matches = list(HEADING.finditer(text))
    if not matches:
        body = text.strip()
        if not body:
            return []
        heading = path.stem.replace("-", " ")
        return [Section(path.name, heading, body)]

    sections: list[Section] = []
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        heading = match.group(2).strip()
        body = text[start:end].strip()
        if not body:
            continue
        sections.append(Section(path.name, heading, body))
    return sections


def load_vendor_docs(directory: Path) -> list[Section]:
    if not directory.is_dir():
        raise ConfigError(f"vendor documents directory not found: {directory}")
    files = sorted(path for path in directory.glob("*.md") if path.is_file())
    if not files:
        raise ConfigError(f"no vendor markdown files in {directory}")
    sections: list[Section] = []
    for path in files:
        sections.extend(parse_document(path))
    if not sections:
        raise ConfigError(f"no headed sections found in {directory}")
    return sections


def gap_points(missing: int, partial: int) -> int:
    """Missing counts as 2. Partial counts as 1."""
    return missing * 2 + partial


def overall_risk(missing: int, partial: int) -> str:
    """0 is low, 1 or 2 is medium, 3 or more is high."""
    points = gap_points(missing, partial)
    if points == 0:
        return "low"
    if points <= 2:
        return "medium"
    return "high"


def follow_up_question(row: dict[str, str]) -> str:
    requirement = row["requirement"]
    if row["rating"] == "missing":
        return (
            "How do you meet this requirement, and which document describes it? "
            f"{requirement}"
        )
    if row["rating"] == "partial":
        return (
            "Which part of this requirement is not in the documents you sent? "
            f"{requirement}"
        )
    return ""


def render_summary(vendor: str, rows: list[dict[str, str]]) -> str:
    met = sum(1 for row in rows if row["rating"] == "met")
    partial = sum(1 for row in rows if row["rating"] == "partial")
    missing = sum(1 for row in rows if row["rating"] == "missing")
    points = gap_points(missing, partial)
    risk = overall_risk(missing, partial)
    lines = [
        f"# Vendor risk summary: {vendor}",
        "",
        f"Overall rating: {risk} risk",
        "",
        f"Met: {met}. Partial: {partial}. Missing: {missing}.",
        "",
        (
            "Each missing requirement counts as 2 and each partial requirement counts as 1. "
            f"The total here is {points}. "
            "A total of 0 is low risk, a total of 1 or 2 is medium risk, "
            "and a total of 3 or more is high risk."
        ),
        "",
        "## Results",
        "",
    ]
    for row in rows:
        citation = row["citation"] or "none"
        lines.append(
            f"- {row['id']}: {row['rating']}. "
            f"Needs review: {row['needs_review']}. "
            f"Citation: {citation}"
        )
    lines.extend(["", "## Gaps", ""])
    gaps = [row for row in rows if row["rating"] != "met"]
    if not gaps:
        lines.append("No gaps. Every requirement was rated met.")
        lines.append("")
    else:
        for row in gaps:
            citation = row["citation"] or "none"
            lines.extend(
                [
                    f"### {row['id']} ({row['rating']})",
                    "",
                    f"Requirement: {row['requirement']}",
                    "",
                    f"Rationale: {row['rationale']}",
                    "",
                    f"Citation: {citation}",
                    "",
                ]
            )
    lines.extend(["## Follow-up questions", ""])
    questions = [follow_up_question(row) for row in gaps]
    if not questions:
        lines.append("No follow-up questions.")
    else:
        for index, question in enumerate(questions, start=1):
            lines.append(f"{index}. {question}")
    lines.append("")
    return "\n".join(lines)


def ensure_out_dir(path: Path) -> None:
    if path.exists() and not path.is_dir():
        raise ConfigError(f"output path is not a directory: {path}")
    path.mkdir(parents=True, exist_ok=True)


def output_paths(out_dir: Path, vendor: str) -> tuple[Path, Path]:
    return (
        out_dir / f"{vendor}-assessment.csv",
        out_dir / f"{vendor}-summary.md",
    )


def write_assessment(path: Path, rows: list[dict[str, str]]) -> None:
    if path.exists() and path.is_dir():
        raise ConfigError(f"output path is a directory: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(COLUMNS), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row[column] for column in COLUMNS})


def write_summary(path: Path, text: str) -> None:
    if path.exists() and path.is_dir():
        raise ConfigError(f"output path is a directory: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
