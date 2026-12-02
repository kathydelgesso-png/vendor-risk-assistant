"""Command line for vendor-risk-assistant."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from vendor_risk.draft import DEFAULT_MODEL, draft_answer, require_api_key
from vendor_risk.errors import ApiError, ConfigError
from vendor_risk.library import (
    ensure_out_dir,
    load_checklist,
    load_vendor_docs,
    output_paths,
    overall_risk,
    render_summary,
    vendor_name,
    write_assessment,
    write_summary,
)
from vendor_risk.retrieve import rank_sections, select_sections


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m vendor_risk",
        description="Assess a vendor against a checklist using the vendor's documents.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    assess = sub.add_parser("assess", help="Rate each checklist requirement.")
    assess.add_argument("--vendor-docs", required=True, type=Path)
    assess.add_argument("--checklist", required=True, type=Path)
    assess.add_argument("--out", required=True, type=Path)
    assess.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Anthropic model id (default: {DEFAULT_MODEL}).",
    )
    assess.add_argument(
        "--mock",
        action="store_true",
        help="Use a deterministic local drafter instead of the Anthropic API.",
    )
    return parser


def needs_review(rating: str, confidence: str) -> str:
    if rating != "met" or confidence != "high":
        return "true"
    return "false"


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command != "assess":
        parser.error(f"unknown command {args.command}")
    try:
        return assess_command(args)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def assess_command(args: argparse.Namespace) -> int:
    requirements = load_checklist(args.checklist)
    sections = load_vendor_docs(args.vendor_docs)
    vendor = vendor_name(args.vendor_docs)
    if not args.mock:
        require_api_key()

    rows: list[dict[str, str]] = []
    for requirement in requirements:
        selected = select_sections(rank_sections(requirement.text, sections))
        draft = draft_answer(
            requirement.text,
            selected,
            model=args.model,
            mock=args.mock,
        )
        rows.append(
            {
                "id": requirement.id,
                "requirement": requirement.text,
                "rating": draft.rating,
                "rationale": draft.rationale,
                "citation": draft.citation,
                "confidence": draft.confidence,
                "needs_review": needs_review(draft.rating, draft.confidence),
            }
        )

    ensure_out_dir(args.out)
    csv_path, summary_path = output_paths(args.out, vendor)
    write_assessment(csv_path, rows)
    write_summary(summary_path, render_summary(vendor, rows))

    missing = sum(1 for row in rows if row["rating"] == "missing")
    partial = sum(1 for row in rows if row["rating"] == "partial")
    met = sum(1 for row in rows if row["rating"] == "met")
    review_count = sum(1 for row in rows if row["needs_review"] == "true")
    print(f"Vendor: {vendor}")
    print(f"Overall: {overall_risk(missing, partial)} risk")
    print(f"Met: {met}")
    print(f"Partial: {partial}")
    print(f"Missing: {missing}")
    print(f"Need review: {review_count}")
    return 0
