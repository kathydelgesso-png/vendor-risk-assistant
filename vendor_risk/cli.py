"""Command line for vendor-risk-assistant."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from vendor_risk.draft import DEFAULT_MODEL, draft_answer, require_api_key
from vendor_risk.errors import ApiError, ConfigError
from vendor_risk.library import (
    load_checklist,
    load_vendor_docs,
    overall_risk,
    vendor_name,
    write_outputs,
)
from vendor_risk.retrieve import rank_sections, select_sections


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m vendor_risk",
        description="Assess a vendor against a security checklist using the vendor documents.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    assess = sub.add_parser("assess", help="Rate each checklist requirement from the vendor documents.")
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
    if rating == "met" and confidence == "high":
        return "false"
    return "true"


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

    write_outputs(args.out, vendor, rows)
    met = sum(row["rating"] == "met" for row in rows)
    partial = sum(row["rating"] == "partial" for row in rows)
    missing = sum(row["rating"] == "missing" for row in rows)
    review = sum(row["needs_review"] == "true" for row in rows)
    overall = overall_risk(partial + missing)
    print(f"Vendor: {vendor}")
    print(f"Overall: {overall} risk")
    print(f"Met: {met}")
    print(f"Partial: {partial}")
    print(f"Missing: {missing}")
    print(f"Need review: {review}")
    return 0
