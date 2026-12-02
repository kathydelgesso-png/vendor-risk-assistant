import io
import json
import urllib.error

import pytest

from vendor_risk.cli import needs_review
from vendor_risk.draft import (
    DEFAULT_MODEL,
    UNCOVERED_RATIONALE,
    draft_answer,
    draft_from_model_text,
    mock_draft,
    user_prompt,
)
from vendor_risk.errors import ApiError
from vendor_risk.library import Section
from vendor_risk.retrieve import ScoredSection


def _scored(
    body: str,
    *,
    filename: str = "encryption.md",
    heading: str = "Encrypted at rest and in transit",
    score: float = 0.5,
) -> ScoredSection:
    return ScoredSection(Section(filename, heading, body), score)


def test_mock_met_when_the_retrieved_text_covers_the_requirement():
    selected = [
        _scored(
            "Customers receive notice of a confirmed security incident within 72 hours. "
            "The notice names the data involved.",
            filename="incident-response.md",
            heading="Customers receive incident notice",
        )
    ]
    requirement = "Customers receive notice of a security incident within a stated number of hours."
    first = mock_draft(requirement, selected)
    second = mock_draft(requirement, selected)
    assert first == second
    assert first.rating == "met"
    assert first.confidence == "high"
    assert first.citation == "incident-response.md: Customers receive incident notice"
    assert "72 hours" in first.rationale
    assert needs_review(first.rating, first.confidence) == "false"


def test_mock_partial_when_a_clause_is_absent():
    selected = [
        _scored(
            "Backups are kept every night on a fixed schedule.",
            filename="backup-and-recovery.md",
            heading="Backups",
        )
    ]
    draft = mock_draft(
        "Backups are kept on a schedule and restore testing is performed.",
        selected,
    )
    assert draft.rating == "partial"
    assert draft.confidence == "medium"
    assert draft.citation == "backup-and-recovery.md: Backups"
    assert "restore testing is performed" in draft.rationale
    assert needs_review(draft.rating, draft.confidence) == "true"


def test_mock_partial_when_the_notice_is_vague():
    selected = [
        _scored(
            "Customers receive notice of a security incident in a timely manner when appropriate.",
            filename="incident-response.md",
            heading="Customers receive incident notice",
        )
    ]
    draft = mock_draft(
        "Customers receive notice of a security incident within a stated number of hours.",
        selected,
    )
    assert draft.rating == "partial"
    assert draft.confidence == "medium"
    assert "concrete commitment" in draft.rationale
    assert draft.citation == "incident-response.md: Customers receive incident notice"


def test_mock_partial_when_a_stated_number_has_no_digit():
    selected = [
        _scored(
            "Customers receive notice of a security incident after the team meets.",
            filename="incident-response.md",
            heading="Customers receive incident notice",
        )
    ]
    draft = mock_draft(
        "Customers receive notice of a security incident within a stated number of hours.",
        selected,
    )
    assert draft.rating == "partial"
    assert "concrete commitment" in draft.rationale


def test_empty_retrieval_is_missing_without_a_citation():
    draft = draft_answer("Anything at all", [], model="unused", mock=True)
    assert draft.rating == "missing"
    assert draft.rationale == UNCOVERED_RATIONALE
    assert draft.citation == ""
    assert draft.confidence == "low"
    assert needs_review(draft.rating, draft.confidence) == "true"


def test_mock_does_not_call_the_network(monkeypatch):
    def boom(request, timeout=0):
        raise AssertionError("network used")

    monkeypatch.setattr("vendor_risk.draft.urllib.request.urlopen", boom)
    draft = draft_answer(
        "Customer data is encrypted at rest and in transit.",
        [_scored("Customer data is encrypted at rest and in transit.")],
        model="unused",
        mock=True,
    )
    assert draft.rating == "met"


def test_needs_review_when_not_met_or_confidence_is_not_high():
    assert needs_review("met", "high") == "false"
    assert needs_review("met", "medium") == "true"
    assert needs_review("met", "low") == "true"
    assert needs_review("partial", "high") == "true"
    assert needs_review("missing", "high") == "true"
    assert needs_review("missing", "low") == "true"


def test_model_json_inside_a_fence_is_read():
    payload = {
        "rating": "met",
        "rationale": "Customer data is encrypted at rest and in transit.",
        "citation": "encryption.md: Encrypted at rest and in transit",
        "confidence": "high",
    }
    text = "```json\n" + json.dumps(payload) + "\n```"
    draft = draft_from_model_text(text, [_scored("Customer data is encrypted at rest and in transit.")])
    assert draft.rating == "met"
    assert draft.rationale == payload["rationale"]
    assert draft.citation == payload["citation"]
    assert draft.confidence == "high"


def test_model_missing_clears_the_citation():
    text = json.dumps(
        {
            "rating": "missing",
            "rationale": "The excerpts do not show encryption of customer data.",
            "citation": "encryption.md: Encrypted at rest and in transit",
            "confidence": "high",
        }
    )
    draft = draft_from_model_text(text, [_scored("Customer data is encrypted at rest and in transit.")])
    assert draft.rating == "missing"
    assert draft.citation == ""
    assert draft.confidence == "high"
    assert needs_review(draft.rating, draft.confidence) == "true"


def test_unusable_citation_is_not_left_as_high_confidence():
    text = json.dumps(
        {
            "rating": "met",
            "rationale": "Customer data is encrypted at rest and in transit.",
            "citation": "other.md: Nowhere",
            "confidence": "high",
        }
    )
    draft = draft_from_model_text(text, [_scored("Customer data is encrypted at rest and in transit.")])
    assert draft.rating == "met"
    assert draft.citation == "encryption.md: Encrypted at rest and in transit"
    assert draft.confidence == "medium"
    assert needs_review(draft.rating, draft.confidence) == "true"


def test_unreadable_model_output_is_missing_and_low():
    draft = draft_from_model_text("not json", [_scored("Customer data is encrypted at rest.")])
    assert draft.rating == "missing"
    assert draft.confidence == "low"
    assert draft.citation == ""
    assert "could not be read" in draft.rationale
    assert needs_review(draft.rating, draft.confidence) == "true"


def test_prompt_contains_only_the_retrieved_excerpt():
    selected = [_scored("Customer data is encrypted at rest and in transit.")]
    prompt = user_prompt("Customer data is encrypted at rest and in transit.", selected)
    assert "Customer data is encrypted at rest and in transit." in prompt
    assert "Citation: encryption.md: Encrypted at rest and in transit" in prompt
    assert "access-control.md" not in prompt


def test_live_call_sends_the_env_key_and_does_not_log_it(monkeypatch):
    secret = "test-key-not-real"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    captured = {}

    def fake_urlopen(request, timeout=0):
        captured["url"] = request.full_url
        captured["headers"] = {key.lower(): value for key, value in request.header_items()}
        captured["body"] = request.data.decode("utf-8")
        answer = {
            "rating": "partial",
            "rationale": "The excerpts show encryption but not a key rotation period.",
            "citation": "encryption.md: Encrypted at rest and in transit",
            "confidence": "medium",
        }
        payload = json.dumps({"content": [{"type": "text", "text": json.dumps(answer)}]})
        return _Response(payload)

    monkeypatch.setattr("vendor_risk.draft.urllib.request.urlopen", fake_urlopen)
    draft = draft_answer(
        "Customer data is encrypted at rest and in transit.",
        [_scored("Customer data is encrypted at rest and in transit.")],
        model=DEFAULT_MODEL,
        mock=False,
    )
    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["headers"]["authorization"] == f"Bearer {secret}"
    assert secret not in captured["body"]
    body = json.loads(captured["body"])
    assert DEFAULT_MODEL == "claude-sonnet-5-5"
    assert body["model"] == "claude-sonnet-5-5"
    assert "Do not guess" in body["system"]
    assert draft.rating == "partial"
    assert draft.confidence == "medium"
    assert secret not in draft.rationale


def test_http_error_redacts_the_key(monkeypatch):
    secret = "test-key-not-real"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)

    def fake_urlopen(request, timeout=0):
        raise urllib.error.HTTPError(
            url="https://api.anthropic.com/v1/messages",
            code=401,
            msg="unauthorized",
            hdrs=None,
            fp=io.BytesIO(f"invalid key {secret}".encode()),
        )

    monkeypatch.setattr("vendor_risk.draft.urllib.request.urlopen", fake_urlopen)
    with pytest.raises(ApiError) as caught:
        draft_answer(
            "Customer data is encrypted at rest and in transit.",
            [_scored("Customer data is encrypted at rest and in transit.")],
            model="m",
            mock=False,
        )
    message = str(caught.value)
    assert "401" in message
    assert secret not in message
    assert "[redacted]" in message


def test_url_error_redacts_the_key(monkeypatch):
    secret = "test-key-not-real"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)

    def fake_urlopen(request, timeout=0):
        raise urllib.error.URLError(f"network down {secret}")

    monkeypatch.setattr("vendor_risk.draft.urllib.request.urlopen", fake_urlopen)
    with pytest.raises(ApiError) as caught:
        draft_answer(
            "Customer data is encrypted at rest and in transit.",
            [_scored("Customer data is encrypted at rest and in transit.")],
            model="m",
            mock=False,
        )
    message = str(caught.value)
    assert secret not in message
    assert "[redacted]" in message


class _Response:
    def __init__(self, payload: str):
        self._payload = payload.encode("utf-8")

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False
