import io
import json
import urllib.error

import pytest

from vendor_risk.cli import needs_review
from vendor_risk.draft import (
    DEFAULT_MODEL,
    UNCOVERED_RATIONALE,
    UNREADABLE_RATIONALE,
    draft_answer,
    draft_from_model_text,
    mock_draft,
    user_prompt,
)
from vendor_risk.errors import ApiError
from vendor_risk.library import Section, overall_risk
from vendor_risk.retrieve import COVERAGE_THRESHOLD, ScoredSection


def _section(score: float = 0.5) -> ScoredSection:
    section = Section(
        "encryption.md",
        "Encryption at rest and in transit",
        "Customer data is encrypted at rest with AES-256, and customer data is encrypted in transit with TLS.",
    )
    return ScoredSection(section, score)


REQUIREMENT = "Customer data is encrypted at rest and encrypted in transit."


def test_mock_rates_met_when_every_content_word_is_present():
    selected = [_section()]
    first = mock_draft(REQUIREMENT, selected)
    second = mock_draft(REQUIREMENT, selected)
    assert first == second
    assert first.rating == "met"
    assert first.rationale.startswith("Customer data is encrypted at rest")
    assert first.citation == "encryption.md: Encryption at rest and in transit"
    assert first.confidence == "high"
    assert needs_review(first.rating, first.confidence) == "false"


def test_mock_stays_partial_when_a_content_word_is_missing():
    selected = [_section(0.8)]
    draft = mock_draft(REQUIREMENT + " Key rotation is documented.", selected)
    assert draft.rating == "partial"
    assert draft.confidence == "medium"
    assert draft.citation == "encryption.md: Encryption at rest and in transit"
    assert needs_review(draft.rating, draft.confidence) == "true"


def test_mock_stays_partial_when_the_match_is_only_moderate():
    selected = [_section(COVERAGE_THRESHOLD)]
    draft = mock_draft(REQUIREMENT, selected)
    assert draft.rating == "partial"
    assert draft.confidence == "medium"
    assert needs_review(draft.rating, draft.confidence) == "true"


def test_empty_retrieval_does_not_guess_or_call_the_model(monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("empty retrieval tried to call the API")

    monkeypatch.setattr("vendor_risk.draft.urllib.request.urlopen", boom)
    draft = draft_answer("Anything at all", [], model="unused", mock=False)
    assert draft.rating == "missing"
    assert draft.rationale == UNCOVERED_RATIONALE
    assert draft.citation == ""
    assert draft.confidence == "low"
    assert needs_review(draft.rating, draft.confidence) == "true"


def test_model_json_inside_a_fence_is_read():
    payload = {
        "rating": "met",
        "rationale": "Customer data is encrypted at rest and in transit.",
        "citations": ["encryption.md: Encryption at rest and in transit"],
        "confidence": "high",
    }
    text = "```json\n" + json.dumps(payload) + "\n```"
    draft = draft_from_model_text(text, [_section()])
    assert draft.rating == "met"
    assert draft.rationale == payload["rationale"]
    assert draft.citation == "encryption.md: Encryption at rest and in transit"
    assert draft.confidence == "high"


def test_model_missing_drops_the_citation_and_forces_low_confidence():
    text = json.dumps(
        {
            "rating": "missing",
            "rationale": "The excerpts never mention a subprocessor list.",
            "citations": ["encryption.md: Encryption at rest and in transit"],
            "confidence": "high",
        }
    )
    draft = draft_from_model_text(text, [_section()])
    assert draft.rating == "missing"
    assert draft.citation == ""
    assert draft.confidence == "low"
    assert "subprocessor" in draft.rationale
    assert needs_review(draft.rating, draft.confidence) == "true"


def test_model_partial_keeps_a_citation():
    text = json.dumps(
        {
            "rating": "partial",
            "rationale": "The excerpts say customer data is encrypted at rest. They do not mention transit.",
            "citations": ["encryption.md: Encryption at rest and in transit"],
            "confidence": "medium",
        }
    )
    draft = draft_from_model_text(text, [_section()])
    assert draft.rating == "partial"
    assert draft.confidence == "medium"
    assert draft.citation == "encryption.md: Encryption at rest and in transit"
    assert needs_review(draft.rating, draft.confidence) == "true"


def test_partial_with_high_confidence_still_needs_review():
    assert needs_review("partial", "high") == "true"
    assert needs_review("missing", "high") == "true"
    assert needs_review("met", "medium") == "true"
    assert needs_review("met", "low") == "true"
    assert needs_review("met", "high") == "false"


def test_unusable_citation_is_not_left_as_high_confidence():
    text = json.dumps(
        {
            "rating": "met",
            "rationale": "Customer data is encrypted at rest and in transit.",
            "citations": ["other.md: Nowhere"],
            "confidence": "high",
        }
    )
    draft = draft_from_model_text(text, [_section()])
    assert draft.citation == "encryption.md: Encryption at rest and in transit"
    assert draft.confidence == "medium"
    assert needs_review(draft.rating, draft.confidence) == "true"


def test_unreadable_model_output_is_not_treated_as_met():
    draft = draft_from_model_text("not json", [_section()])
    assert draft.rating == "partial"
    assert draft.confidence == "low"
    assert draft.citation == ""
    assert draft.rationale == UNREADABLE_RATIONALE
    assert needs_review(draft.rating, draft.confidence) == "true"


def test_rationale_stops_at_three_sentences():
    text = json.dumps(
        {
            "rating": "met",
            "rationale": "One is enough. Two is enough. Three is enough. Four should drop.",
            "citations": ["encryption.md: Encryption at rest and in transit"],
            "confidence": "high",
        }
    )
    draft = draft_from_model_text(text, [_section()])
    assert draft.rationale == "One is enough. Two is enough. Three is enough."


def test_prompt_contains_only_the_retrieved_excerpt():
    prompt = user_prompt(REQUIREMENT, [_section()])
    assert REQUIREMENT in prompt
    assert "Citation: encryption.md: Encryption at rest and in transit" in prompt
    assert "Customer data is encrypted at rest with AES-256" in prompt
    assert "subprocessors.md" not in prompt
    assert "incident-notice.md" not in prompt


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
            "rationale": "Customer data is encrypted at rest.",
            "citations": ["encryption.md: Encryption at rest and in transit"],
            "confidence": "medium",
        }
        payload = json.dumps({"content": [{"type": "text", "text": json.dumps(answer)}]})
        return _Response(payload)

    monkeypatch.setattr("vendor_risk.draft.urllib.request.urlopen", fake_urlopen)
    draft = draft_answer(REQUIREMENT, [_section()], model=DEFAULT_MODEL, mock=False)
    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["headers"]["authorization"] == f"Bearer {secret}"
    assert captured["headers"]["anthropic-version"] == "2026-10-21"
    assert secret not in captured["body"]
    body = json.loads(captured["body"])
    assert DEFAULT_MODEL == "claude-sonnet-5-5"
    assert body["model"] == "claude-sonnet-5-5"
    assert "Do not guess" in body["system"]
    assert "Vendor excerpts:" in body["messages"][0]["content"]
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
        draft_answer(REQUIREMENT, [_section()], model="m", mock=False)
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
        draft_answer(REQUIREMENT, [_section()], model="m", mock=False)
    message = str(caught.value)
    assert secret not in message
    assert "[redacted]" in message


def test_overall_risk_is_a_simple_count():
    assert overall_risk(0, 0) == "low"
    assert overall_risk(0, 1) == "medium"
    assert overall_risk(0, 2) == "medium"
    assert overall_risk(1, 0) == "medium"
    assert overall_risk(0, 3) == "high"
    assert overall_risk(1, 1) == "high"
    assert overall_risk(2, 0) == "high"


class _Response:
    def __init__(self, payload: str):
        self._payload = payload.encode("utf-8")

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False
