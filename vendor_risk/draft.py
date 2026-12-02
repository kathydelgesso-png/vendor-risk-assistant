"""Rate a requirement from the retrieved vendor sections.

The live path calls the Anthropic Messages API. The API key is read from
ANTHROPIC_API_KEY at request time and is not logged. --mock uses a
deterministic local drafter that only reads the retrieved text.

Mock rules, applied only to the retrieved text:
- No retrieved section: rating missing, no citation, confidence low.
- The requirement is split on "and". Each part must share at least half of
  its content words with the retrieved text.
- If the requirement asks for a stated number of hours or days, the text
  must contain a digit.
- A vague phrase such as "timely manner" or "when appropriate" blocks met.
- When those checks pass, the rating is met and confidence is high.
- When a section was retrieved but a check fails, the rating is partial,
  confidence is medium, and the citation is the closest section.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from vendor_risk.errors import ApiError, ConfigError
from vendor_risk.library import citation_for
from vendor_risk.retrieve import ScoredSection, tokenize

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
DEFAULT_MODEL = "claude-sonnet-5-5"
UNCOVERED_RATIONALE = "The vendor documents do not cover this requirement."
UNREADABLE_RATIONALE = (
    "The model rating could not be read. "
    "A reviewer needs to judge this requirement from the vendor documents."
)
CLAUSE_MET = 0.5

VAGUE_PHRASES = (
    "as appropriate",
    "where feasible",
    "where possible",
    "when possible",
    "when appropriate",
    "as needed",
    "best effort",
    "best efforts",
    "from time to time",
    "timely manner",
    "reasonable timeline",
    "as soon as practical",
    "generally",
)

_NEEDS_NUMBER = re.compile(r"\b(hours?|days?|stated number)\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")

SYSTEM_PROMPT = (
    "You rate one vendor security requirement for a reviewer. "
    "Use only the vendor excerpts in the user message. Do not use outside knowledge. "
    "Do not guess. "
    "Set rating to met when the excerpts show the requirement is in place. "
    "Set rating to partial when the excerpts touch the requirement but leave out a material part, "
    "or are too vague to confirm it. "
    "Set rating to missing when the excerpts do not show the requirement. "
    "The rationale is 1 to 3 sentences and uses only facts stated in the excerpts. "
    "citation is one string copied exactly from a Citation line, "
    "or an empty string when the rating is missing. "
    "Set confidence to high when the excerpts directly show the rating, "
    "medium when the match is incomplete, and low when the requirement is not shown. "
    "If the excerpts do not cover the requirement, set rating to missing, "
    "set confidence to low, set citation to an empty string, and set rationale to "
    f'"{UNCOVERED_RATIONALE}" '
    "Return a JSON object and nothing else. "
    "Keys: rating (string), rationale (string), citation (string), confidence (string)."
)


@dataclass(frozen=True)
class Draft:
    rating: str
    rationale: str
    citation: str
    confidence: str


def uncovered_draft() -> Draft:
    return Draft("missing", UNCOVERED_RATIONALE, "", "low")


def unreadable_draft() -> Draft:
    return Draft("missing", UNREADABLE_RATIONALE, "", "low")


def require_api_key() -> None:
    """Fail before any request when live mode has no key."""
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key.strip():
        raise ConfigError(
            "ANTHROPIC_API_KEY is not set. Export it to call Claude, or pass --mock."
        )


def draft_answer(
    requirement: str,
    selected: list[ScoredSection],
    *,
    model: str,
    mock: bool,
) -> Draft:
    if not selected:
        return uncovered_draft()
    if mock:
        return mock_draft(requirement, selected)
    text = complete(model, SYSTEM_PROMPT, user_prompt(requirement, selected))
    return draft_from_model_text(text, selected)


def user_prompt(requirement: str, selected: list[ScoredSection]) -> str:
    blocks = []
    for index, item in enumerate(selected, start=1):
        blocks.append(
            f"[{index}] Citation: {citation_for(item.section)}\n{item.section.body}"
        )
    excerpts = "\n\n".join(blocks)
    return f"Requirement:\n{requirement}\n\nVendor excerpts:\n{excerpts}"


def _clauses(requirement: str) -> list[str]:
    parts = re.split(r"\s+and\s+", requirement.strip(), flags=re.IGNORECASE)
    return [part.strip() for part in parts if part.strip()]


def _support(clause: str, text_tokens: set[str]) -> float:
    words = tokenize(clause)
    if not words:
        return 1.0
    return sum(1 for word in words if word in text_tokens) / len(words)


def mock_draft(requirement: str, selected: list[ScoredSection]) -> Draft:
    """Rate from the retrieved text only. No network and no randomness."""
    if not selected:
        return uncovered_draft()
    text = "\n".join(f"{item.section.heading}\n{item.section.body}" for item in selected)
    tokens = set(tokenize(text))
    clauses = _clauses(requirement)
    supports = [_support(clause, tokens) for clause in clauses]
    vague = any(phrase in text.lower() for phrase in VAGUE_PHRASES)
    needs_number = _NEEDS_NUMBER.search(requirement) is not None
    has_number = re.search(r"\d", text) is not None
    citation = citation_for(selected[0].section)
    covered = (
        bool(supports)
        and all(score >= CLAUSE_MET for score in supports)
        and not vague
        and (not needs_number or has_number)
    )
    if covered:
        rationale = _limit_sentences(_clean(selected[0].section.body), 2)
        return Draft("met", rationale, citation, "high")
    lead = _ensure_stop(_first_sentence(selected[0].section.body))
    failed = [
        clause.strip(" .")
        for clause, score in zip(clauses, supports)
        if score < CLAUSE_MET
    ]
    if failed:
        rationale = f"{lead} The retrieved text does not cover: {'; '.join(failed)}."
    else:
        rationale = f"{lead} The retrieved text does not state a concrete commitment."
    return Draft("partial", rationale, citation, "medium")


def draft_from_model_text(text: str, selected: list[ScoredSection]) -> Draft:
    data = _extract_json(text)
    if data is None or not selected:
        return unreadable_draft()
    rating = str(data.get("rating") or "").strip().lower()
    if rating not in {"met", "partial", "missing"}:
        return unreadable_draft()
    rationale = _limit_sentences(_clean(str(data.get("rationale") or "")))
    if not rationale:
        return unreadable_draft()
    confidence = str(data.get("confidence") or "").strip().lower()
    if confidence not in {"high", "medium", "low"}:
        confidence = "low"
    if rating == "missing":
        return Draft("missing", rationale, "", confidence)

    allowed = [(item.section.filename, item.section.heading) for item in selected]
    citation = _match_citation(data.get("citation"), allowed)
    if not citation:
        citation = citation_for(selected[0].section)
        if confidence == "high":
            confidence = "medium"
    return Draft(rating, rationale, citation, confidence)


def complete(model: str, system: str, user: str) -> str:
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key.strip():
        raise ConfigError(
            "ANTHROPIC_API_KEY is not set. Export it to call Claude, or pass --mock."
        )
    payload = {
        "model": model,
        "max_tokens": 2048,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "content-type": "application/json",
            "authorization": f"Bearer {key}",
            "anthropic-version": API_VERSION,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        detail = detail.replace(key, "[redacted]")
        raise ApiError(f"Anthropic API returned HTTP {exc.code}: {detail[:300]}") from None
    except urllib.error.URLError as exc:
        reason = str(exc.reason).replace(key, "[redacted]")
        raise ApiError(f"Could not reach the Anthropic API: {reason}") from None
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        raise ApiError("Anthropic API returned a response that was not JSON.") from None
    return _message_text(body)


def _message_text(body: object) -> str:
    if not isinstance(body, dict):
        raise ApiError("Anthropic API returned an unexpected response.")
    parts: list[str] = []
    content = body.get("content")
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text") or ""
                if text:
                    parts.append(str(text))
    if not parts:
        raise ApiError("Anthropic API returned no text content.")
    return "\n".join(parts)


def _extract_json(text: str) -> dict | None:
    stripped = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", stripped, re.DOTALL)
    if fenced:
        stripped = fenced.group(1)
    else:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start == -1 or end <= start:
            return None
        stripped = stripped[start : end + 1]
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    return data


def _match_citation(raw: object, allowed: list[tuple[str, str]]) -> str:
    if isinstance(raw, str):
        items = [part.strip() for part in re.split(r"[;\n]", raw) if part.strip()]
    elif isinstance(raw, list):
        items = [str(item).strip() for item in raw if str(item).strip()]
    else:
        items = []
    canonical = [f"{filename}: {heading}" for filename, heading in allowed]
    for item in items:
        if item in canonical:
            return item
        for filename, heading in allowed:
            cite = f"{filename}: {heading}"
            if filename in item and heading in item:
                return cite
    return ""


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _limit_sentences(text: str, limit: int = 3) -> str:
    parts = [part.strip() for part in _SENTENCE.split(text) if part.strip()]
    return " ".join(parts[:limit])


def _first_sentence(text: str) -> str:
    return _limit_sentences(_clean(text), 1)


def _ensure_stop(text: str) -> str:
    if text and text[-1] not in ".!?":
        return text + "."
    return text
