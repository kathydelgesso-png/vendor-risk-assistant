"""Rate a requirement from retrieved vendor sections.

The live path calls the Anthropic Messages API. The API key is read from
ANTHROPIC_API_KEY at request time and is not logged. --mock uses a
deterministic local drafter that only uses retrieved words.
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
from vendor_risk.retrieve import STRONG_MATCH_THRESHOLD, ScoredSection, tokenize

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
DEFAULT_MODEL = "claude-sonnet-5-5"
UNCOVERED_RATIONALE = "The vendor documents do not cover this requirement."
UNREADABLE_RATIONALE = (
    "The model draft could not be read. A reviewer needs to rate this requirement "
    "from the vendor documents."
)

SYSTEM_PROMPT = (
    "You rate one vendor security requirement for a reviewer. "
    "Use only the vendor excerpts in the user message. Do not use outside knowledge. "
    "Do not guess. "
    "Rate the requirement met when the excerpts fully address every part of it. "
    "Rate the requirement partial when the excerpts address some of it and leave out a material part. "
    "Rate the requirement missing when the excerpts do not address it. "
    "When the rating is missing, set citations to an empty array and set confidence to low. "
    "The rationale is 1 to 3 sentences and uses only facts stated in the excerpts. "
    "When the rating is missing, the rationale is "
    f'"{UNCOVERED_RATIONALE}" '
    "Each citation must be copied exactly from the Citation line of an excerpt you used. "
    'Set confidence to "high" when the excerpts are direct and specific, '
    '"medium" when they are incomplete or vague, and "low" when they do not address the requirement. '
    "Return a JSON object and nothing else. "
    "Keys: rating (string), rationale (string), citations (array of strings), confidence (string). "
    'rating is one of "met", "partial", or "missing". '
    'confidence is one of "high", "medium", or "low".'
)

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


@dataclass(frozen=True)
class Draft:
    rating: str
    rationale: str
    citation: str
    confidence: str


def missing_draft() -> Draft:
    return Draft("missing", UNCOVERED_RATIONALE, "", "low")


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
        return missing_draft()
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


def mock_draft(requirement: str, selected: list[ScoredSection]) -> Draft:
    """Rate from retrieved words. Met only when every content word is present.

    No network and no randomness. A strong score with a missing content word
    stays partial, so a vague section is not treated as met.
    """
    sentences: list[str] = []
    citations: list[str] = []
    for item in selected:
        sentence = _first_sentence(item.section.body)
        if not sentence:
            continue
        sentences.append(sentence)
        citations.append(citation_for(item.section))
        if len(sentences) == 3:
            break
    if not sentences:
        return missing_draft()
    rationale = " ".join(sentences)
    citation = "; ".join(citations)
    if not _absent_terms(requirement, selected) and selected[0].score >= STRONG_MATCH_THRESHOLD:
        return Draft("met", rationale, citation, "high")
    return Draft("partial", rationale, citation, "medium")


def draft_from_model_text(text: str, selected: list[ScoredSection]) -> Draft:
    data = _extract_json(text)
    if data is None:
        return Draft("partial", UNREADABLE_RATIONALE, "", "low")
    rating = str(data.get("rating") or "").strip().lower()
    if rating not in {"met", "partial", "missing"}:
        return Draft("partial", UNREADABLE_RATIONALE, "", "low")
    if rating == "missing":
        rationale = _limit_sentences(_clean(str(data.get("rationale") or "")))
        return Draft("missing", rationale or UNCOVERED_RATIONALE, "", "low")

    rationale = _limit_sentences(_clean(str(data.get("rationale") or "")))
    if not rationale:
        return Draft("partial", UNREADABLE_RATIONALE, "", "low")

    confidence = str(data.get("confidence") or "").strip().lower()
    if confidence not in {"high", "medium", "low"}:
        confidence = "low"

    allowed = [(item.section.filename, item.section.heading) for item in selected]
    citations = _match_citations(data.get("citations"), allowed)
    if not citations:
        citations = [citation_for(selected[0].section)]
        if confidence == "high":
            confidence = "medium"
    return Draft(rating, rationale, "; ".join(citations), confidence)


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
        raise ApiError(
            f"Anthropic API returned HTTP {exc.code}: {detail[:300]}"
        ) from None
    except urllib.error.URLError as exc:
        reason = str(exc.reason).replace(key, "[redacted]")
        raise ApiError(f"Could not reach the Anthropic API: {reason}") from None
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        raise ApiError("Anthropic API returned a response that was not JSON.") from None
    return _message_text(body)


def _absent_terms(requirement: str, selected: list[ScoredSection]) -> list[str]:
    needed = list(dict.fromkeys(tokenize(requirement)))
    have: set[str] = set()
    for item in selected:
        have.update(tokenize(item.section.heading))
        have.update(tokenize(item.section.body))
        stem = item.section.filename.removesuffix(".md").replace("-", " ")
        have.update(tokenize(stem))
    return [token for token in needed if token not in have]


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


def _match_citations(raw: object, allowed: list[tuple[str, str]]) -> list[str]:
    if isinstance(raw, str):
        items = [part.strip() for part in re.split(r"[;\n]", raw) if part.strip()]
    elif isinstance(raw, list):
        items = [str(item).strip() for item in raw if str(item).strip()]
    else:
        items = []
    canonical = [f"{filename}: {heading}" for filename, heading in allowed]
    found: list[str] = []
    for item in items:
        if item in canonical:
            if item not in found:
                found.append(item)
            continue
        for filename, heading in allowed:
            cite = f"{filename}: {heading}"
            if filename in item and heading in item and cite not in found:
                found.append(cite)
    return found


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _limit_sentences(text: str, limit: int = 3) -> str:
    parts = [part.strip() for part in _SENTENCE.split(text) if part.strip()]
    return " ".join(parts[:limit])


def _first_sentence(text: str) -> str:
    return _limit_sentences(_clean(text), 1)
