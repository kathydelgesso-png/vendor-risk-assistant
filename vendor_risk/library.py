"""Load a checklist CSV, split vendor markdown into sections, and write the results."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from vendor_risk.errors import ConfigError

HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
ASSESSMENT_COLUMNS = (
    "id",
    "requirement",
    "rating",
    "rationale",
    "citation",
    "confidence",
    "needs_review",
)

# Low risk is 0 gaps. Medium risk is 1 or 2. High risk is 3 or more.
# The README and the summary repeat this rule in words.
MEDIUM_RISK_MAX_GAPS = 2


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
    if not name or name in {".", ".."}:
        raise ConfigError(f"vendor folder name is not usable: {directory}")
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
        for row in reader:
            item_id = (row.get("id") or "").strip()
            text = (row.get("requirement") or "").strip()
            if not item_id and not text:
                continue
            if not item_id or not text:
                raise ConfigError("each checklist row needs an id and a requirement")
            requirements.append(Requirement(item_id, text))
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


def overall_risk(gap_count: int) -> str:
    """Low at 0 missing or partial items, medium at 1 or 2, high at 3 or more."""
    if gap_count <= 0:
        return "low"
    if gap_count <= MEDIUM_RISK_MAX_GAPS:
        return "medium"
    return "high"


def follow_up_question(requirement: str, rating: str) -> str:
    if rating == "missing":
        return (
            "We did not find this in the documents you provided. "
            f"{requirement} Can you send the section that covers it?"
        )
    return (
        "The documents you provided only partly address this. "
        f"{requirement} Can you send the missing detail?"
    )


def render_summary(vendor: str, rows: list[dict[str, str]]) -> str:
    met = sum(row["rating"] == "met" for row in rows)
    partial = sum(row["rating"] == "partial" for row in rows)
    missing = sum(row["rating"] == "missing" for row in rows)
    review = sum(row["needs_review"] == "true" for row in rows)
    gaps = [row for row in rows if row["rating"] in {"missing", "partial"}]
    overall = overall_risk(len(gaps))
    lines = [
        f"# Vendor risk summary: {vendor}",
        "",
        f"Overall rating: {overall} risk",
        "",
        "This rating counts requirements rated missing or partial. "
        "Low risk means none. Medium risk means one or two. High risk means three or more. "
        "A human still decides. This summary only reflects the documents in the vendor folder.",
        "",
        "## Results",
        "",
        f"Met: {met}. Partial: {partial}. Missing: {missing}. Needs review: {review}.",
        "",
        "| id | rating | confidence | needs review | citation |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            "| {id} | {rating} | {confidence} | {needs_review} | {citation} |".format(
                id=row["id"],
                rating=row["rating"],
                confidence=row["confidence"],
                needs_review=row["needs_review"],
                citation=row["citation"],
            )
        )
    lines.extend(["", "## Gaps", ""])
    if not gaps:
        lines.append("No gaps. Every requirement was rated met.")
    else:
        for row in gaps:
            citation = row["citation"] if row["citation"] else "none"
            lines.append(
                f"- {row['id']} ({row['rating']}): {row['rationale']} Citation: {citation}."
            )
    lines.extend(["", "## Questions for the vendor", ""])
    if not gaps:
        lines.append("No questions. Nothing was missing or partial.")
    else:
        for index, row in enumerate(gaps, start=1):
            question = follow_up_question(row["requirement"], row["rating"])
            lines.append(f"{index}. {row['id']}: {question}")
    lines.append("")
    return "\n".join(lines)


def write_outputs(out_dir: Path, vendor: str, rows: list[dict[str, str]]) -> tuple[Path, Path]:
    if out_dir.exists() and not out_dir.is_dir():
        raise ConfigError(f"output path is not a directory: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"{vendor}-assessment.csv"
    summary_path = out_dir / f"{vendor}-summary.md"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=list(ASSESSMENT_COLUMNS),
            lineterminator="\n",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row[column] for column in ASSESSMENT_COLUMNS})
    summary_path.write_text(render_summary(vendor, rows), encoding="utf-8")
    return csv_path, summary_path
