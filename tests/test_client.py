"""The HTTP provider's wire contract: the pin, the retries, and the refusals.

Every test here runs against ``httpx.MockTransport``, so the request that reaches
the handler is the request a real gateway would see. The sleeps are recorded
rather than performed, which is what makes the backoff schedule assertable.
"""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import ValidationError

from decision_spec.client import (
    ChoiceAnswer,
    HTTPDecisionProvider,
    NoulAnswer,
    ProviderUnavailable,
    choice_question,
    noul_question,
)

PINNED = "typesafe/jev-1.13"
ENDPOINT = "https://judge.test/v2/judge"

QUESTIONS = {
    "mfa": noul_question(
        "Documentation states multi-factor authentication is supported.",
        {"true": "A help article lists multi-factor authentication.", "false": "A password alone."},
    ),
    "posture": choice_question(
        "The vendor publishes an independent certification.",
        {"certified": "A trust page links a report.", "unclear": "The source leaves it unsaid."},
    ),
}


def _body(model: str = PINNED) -> dict:
    return {
        "model": model,
        "answers": {
            "mfa": {"type": "noul", "probability": 0.82},
            "posture": {
                "type": "choice",
                "choice": "certified",
                "confidence": 0.9,
                "probabilities": {"certified": 0.9, "unclear": 0.1},
            },
        },
        "usage": {"input_tokens": 120, "output_tokens": 8},
    }


def _provider(handler, *, model: str = PINNED, max_retries: int = 3):
    """A provider wired to MockTransport, with sleeps recorded instead of slept."""
    requests: list[httpx.Request] = []
    sleeps: list[float] = []

    def dispatch(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    provider = HTTPDecisionProvider(
        "test-key",
        model=model,
        endpoint=ENDPOINT,
        max_retries=max_retries,
        http=httpx.Client(transport=httpx.MockTransport(dispatch), timeout=5.0),
        sleep=sleeps.append,
    )
    return provider, requests, sleeps


def _statuses(*codes: int) -> object:
    """A handler that answers with ``codes`` in order, then the last one forever."""
    queue = list(codes)

    def handler(request: httpx.Request) -> httpx.Response:
        code = queue.pop(0) if len(queue) > 1 else queue[0]
        if code == 200:
            return httpx.Response(200, json=_body())
        return httpx.Response(code)

    return handler


def _payloads(requests: list[httpx.Request]) -> list[dict]:
    return [json.loads(request.content) for request in requests]


def test_request_carries_the_pinned_model_state_and_questions():
    provider, requests, sleeps = _provider(lambda request: httpx.Response(200, json=_body()))

    response = provider.decide({"page_text": "CloudPeak publishes SOC 2."}, QUESTIONS)

    assert sleeps == []  # a first-attempt success never sleeps
    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == ENDPOINT
    assert request.headers["authorization"] == "Bearer test-key"
    assert request.headers["content-type"] == "application/json"

    payload = json.loads(request.content)
    assert payload["model"] == PINNED
    assert payload["state"] == {"page_text": "CloudPeak publishes SOC 2."}
    assert payload["questions"]["mfa"] == {
        "type": "noul",
        "instructions": QUESTIONS["mfa"].instructions,
        "criteria": {
            "true": "A help article lists multi-factor authentication.",
            "false": "A password alone.",
        },
    }
    assert payload["questions"]["posture"]["type"] == "choice"

    assert response.model == PINNED
    assert isinstance(response.answers["mfa"], NoulAnswer)
    assert response.answers["mfa"].probability == pytest.approx(0.82)
    assert isinstance(response.answers["posture"], ChoiceAnswer)
    assert response.answers["posture"].choice == "certified"
    assert response.usage.input_tokens == 120
    assert response.usage.output_tokens == 8


def test_no_questions_makes_no_request():
    """An empty question set is an empty answer, not a wasted call."""
    provider, requests, sleeps = _provider(lambda request: httpx.Response(500))

    response = provider.decide({"page_text": "anything"}, {})

    assert response.model == PINNED
    assert response.answers == {}
    assert requests == []
    assert sleeps == []


def test_honours_retry_after_on_a_rate_limit():
    """429 sleeps the interval the provider asked for, not the local backoff."""
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(429, headers={"retry-after": "7"})
        return httpx.Response(200, json=_body())

    provider, requests, sleeps = _provider(handler)

    response = provider.decide({"page_text": "text"}, QUESTIONS)

    assert sleeps == [7.0]
    assert len(requests) == 2
    assert response.answers["mfa"].probability == pytest.approx(0.82)


def test_retries_server_errors_with_exponential_backoff():
    provider, requests, sleeps = _provider(_statuses(503, 500, 200))

    response = provider.decide({"page_text": "text"}, QUESTIONS)

    assert sleeps == [1.0, 2.0]  # 2 ** attempt, not a constant interval
    assert len(requests) == 3
    assert response.model == PINNED


def test_the_pin_is_resent_on_every_retry():
    """A retry that dropped the pin would silently drift onto another snapshot."""
    provider, requests, _ = _provider(_statuses(429, 503, 200))

    provider.decide({"page_text": "text"}, QUESTIONS)

    assert len(requests) == 3
    assert {payload["model"] for payload in _payloads(requests)} == {PINNED}


def test_resolved_model_is_recorded_and_not_overwritten_by_the_pin():
    """The server's resolved snapshot is what gets recorded, so drift is visible."""
    resolved = "typesafe/jev-1.14"
    provider, _, _ = _provider(lambda request: httpx.Response(200, json=_body(resolved)))

    response = provider.decide({"page_text": "text"}, QUESTIONS)

    assert response.model == resolved
    assert response.model != PINNED


def test_exhausted_retries_report_the_attempt_count():
    provider, requests, sleeps = _provider(_statuses(502), max_retries=3)

    with pytest.raises(ProviderUnavailable, match="after 3 attempts"):
        provider.decide({"page_text": "text"}, QUESTIONS)

    assert sleeps == [1.0, 2.0]  # no wait after the final attempt
    assert len(requests) == 3


def test_a_refused_request_is_not_retried():
    """401/400 is a bad request or a bad key: retrying cannot fix it."""
    provider, requests, sleeps = _provider(_statuses(401))

    with pytest.raises(ProviderUnavailable, match="provider http 401"):
        provider.decide({"page_text": "text"}, QUESTIONS)

    assert len(requests) == 1
    assert sleeps == []


def test_transport_errors_are_retried_then_reported():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    provider, _, sleeps = _provider(handler, max_retries=2)

    with pytest.raises(ProviderUnavailable, match="connection refused"):
        provider.decide({"page_text": "text"}, QUESTIONS)

    assert sleeps == [1.0]


def test_a_zero_retry_budget_still_makes_one_attempt():
    provider, requests, sleeps = _provider(_statuses(503), max_retries=0)

    with pytest.raises(ProviderUnavailable, match="after 1 attempt:"):
        provider.decide({"page_text": "text"}, QUESTIONS)

    assert len(requests) == 1
    assert sleeps == []


def test_a_success_body_that_breaks_the_contract_raises():
    """A 200 with an out-of-range probability is a broken answer, not a value."""
    body = _body()
    body["answers"]["mfa"]["probability"] = 1.4
    provider, _, _ = _provider(lambda request: httpx.Response(200, json=body))

    with pytest.raises(ValidationError):
        provider.decide({"page_text": "text"}, QUESTIONS)


def test_a_success_body_that_is_not_json_raises():
    provider, _, _ = _provider(lambda request: httpx.Response(200, text="<html>gateway</html>"))

    with pytest.raises(json.JSONDecodeError):
        provider.decide({"page_text": "text"}, QUESTIONS)
