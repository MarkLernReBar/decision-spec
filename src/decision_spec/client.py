"""Pluggable decision providers.

A provider answers a *typed* decision request: a state document plus a mapping of
question id to question. It returns answers keyed by the same ids. That is the
whole surface. Swapping an HTTP model for an offline mock is a constructor
change, not a code change in the pipeline.

Three implementations ship here:

* :class:`HTTPDecisionProvider` -- the real one, over an HTTP JSON contract.
* :class:`MockProvider` -- deterministic, scripted; the provider a test uses.
* :class:`LexicalProvider` -- deterministic offline baseline that scores options
  by token overlap. It is not a model; it exists so an end-to-end run needs no
  network and no key, and so its output can be diffed against a real model's.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Mapping
from typing import Annotated, Any, Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

TOKEN = re.compile(r"[a-z0-9]+")


class ProviderError(RuntimeError):
    """Base class for provider failures."""


class ProviderUnavailable(ProviderError):
    """The provider could not answer: transport, capacity, or a refused request."""


class NoulQuestion(BaseModel):
    """A yes/no question with criteria for the true and false readings."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["noul"] = "noul"
    instructions: str = Field(min_length=1)
    criteria: dict[str, str] = Field(default_factory=dict)


class ChoiceQuestion(BaseModel):
    """A one-of-N question. Option ids are the keys of ``criteria``."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["choice"] = "choice"
    instructions: str = Field(min_length=1)
    criteria: dict[str, str] = Field(min_length=1)


Question = Annotated[NoulQuestion | ChoiceQuestion, Field(discriminator="type")]


class NoulAnswer(BaseModel):
    """A calibrated probability that the question is true."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["noul"] = "noul"
    probability: float = Field(ge=0.0, le=1.0)


class ChoiceAnswer(BaseModel):
    """A chosen option plus the distribution it came from."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["choice"] = "choice"
    choice: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    probabilities: dict[str, float] = Field(min_length=1)

    @field_validator("probabilities")
    @classmethod
    def _bounded(cls, value: dict[str, float]) -> dict[str, float]:
        for option, probability in value.items():
            if not 0.0 <= float(probability) <= 1.0:
                raise ValueError(f"probability for {option!r} outside [0, 1]")
        return {str(option): float(probability) for option, probability in value.items()}


Answer = Annotated[NoulAnswer | ChoiceAnswer, Field(discriminator="type")]


class Usage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    input_tokens: int = 0
    output_tokens: int = 0


class ProviderResponse(BaseModel):
    """Answers keyed by question id, plus the resolved model and token usage."""

    model_config = ConfigDict(extra="ignore")

    model: str = "unknown"
    answers: dict[str, Answer] = Field(default_factory=dict)
    usage: Usage = Field(default_factory=Usage)


class DecisionProvider(Protocol):
    """The one method a decision run calls."""

    def decide(
        self, state: Mapping[str, Any], questions: Mapping[str, Question]
    ) -> ProviderResponse:  # pragma: no cover - protocol
        ...


def noul_question(instructions: str, criteria: Mapping[str, str] | None = None) -> NoulQuestion:
    return NoulQuestion(instructions=instructions, criteria=dict(criteria or {}))


def choice_question(instructions: str, criteria: Mapping[str, str]) -> ChoiceQuestion:
    return ChoiceQuestion(instructions=instructions, criteria=dict(criteria))


def _request_payload(model: str, state: Mapping[str, Any], questions: Mapping[str, Question]) -> dict:
    return {
        "model": model,
        "state": dict(state),
        "questions": {qid: question.model_dump(mode="json") for qid, question in questions.items()},
    }


class HTTPDecisionProvider:
    """A provider over an HTTP JSON contract.

    The request is ``{"model", "state", "questions"}``; the response is expected
    to be ``{"model", "answers", "usage"}`` with one entry per question id. The
    endpoint, timeout, and retry budget are all constructor arguments so a caller
    can point it at a gateway, a proxy, or a recorded fixture server.
    """

    def __init__(
        self,
        api_key: str,
        *,
        model: str,
        endpoint: str = "https://openrouter.ai/api/alpha/decisions",
        timeout: float = 60.0,
        max_retries: int = 3,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.model = model
        self.endpoint = endpoint
        self.max_retries = max_retries
        self.sleep = sleep
        self.http = http or httpx.Client(timeout=timeout)
        self._headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    def decide(
        self, state: Mapping[str, Any], questions: Mapping[str, Question]
    ) -> ProviderResponse:
        if not questions:
            return ProviderResponse(model=self.model)
        payload = _request_payload(self.model, state, questions)
        attempts = max(1, self.max_retries)
        last: Exception | None = None
        for attempt in range(attempts):
            final_attempt = attempt == attempts - 1
            try:
                response = self.http.post(self.endpoint, headers=self._headers, json=payload)
            except httpx.HTTPError as error:
                last = error
                if not final_attempt:
                    self.sleep(2**attempt)
                continue
            if response.status_code == 429 or response.status_code >= 500:
                last = ProviderUnavailable(f"provider http {response.status_code}")
                if not final_attempt:
                    # Nothing is left to retry after the last attempt, so waiting
                    # would only delay the report without changing the outcome.
                    retry_after = response.headers.get("retry-after")
                    self.sleep(float(retry_after) if retry_after else 2**attempt)
                continue
            if response.status_code != 200:
                raise ProviderUnavailable(f"provider http {response.status_code}")
            return ProviderResponse.model_validate(response.json())
        raise ProviderUnavailable(
            f"provider failed after {attempts} attempt{'' if attempts == 1 else 's'}: {last}"
        )


class MockProvider:
    """A deterministic, scripted provider for tests and offline runs.

    ``script`` maps a question id to an answer. Accepted forms:

    * ``ChoiceAnswer`` / ``NoulAnswer`` instance
    * ``{"choice": "soc2", "confidence": 0.9, "probabilities": {...}}``
    * ``{"probability": 0.8}`` for a Noul
    * a bare ``str`` (a chosen option), a bare ``float`` (a Noul probability)
    * a ``(option, confidence)`` tuple, with a uniform distribution

    A question with no script entry falls back to ``fallback``: ``none`` picks an
    escape option when one exists, ``first`` picks the first option, and ``raise``
    treats the missing entry as a defect.
    """

    def __init__(
        self,
        script: Mapping[str, Any] | None = None,
        *,
        fallback: Literal["none", "first", "raise"] = "none",
        model: str = "mock/offline",
    ) -> None:
        self.script = dict(script or {})
        self.fallback = fallback
        self.model = model

    def decide(
        self, state: Mapping[str, Any], questions: Mapping[str, Question]
    ) -> ProviderResponse:
        answers: dict[str, Answer] = {}
        for qid, question in questions.items():
            if qid in self.script:
                answers[qid] = self._coerce(self.script[qid], question)
                continue
            if self.fallback == "raise":
                raise ProviderUnavailable(f"no scripted answer for {qid!r}")
            answers[qid] = self._default(question)
        return ProviderResponse(model=self.model, answers=answers)

    @staticmethod
    def _coerce(raw: Any, question: Question) -> Answer:
        if isinstance(raw, (ChoiceAnswer, NoulAnswer)):
            return raw
        if isinstance(question, NoulQuestion):
            if isinstance(raw, Mapping):
                raise_if_choice = raw.get("choice")
                if raise_if_choice is None:
                    return NoulAnswer(probability=float(raw["probability"]))
                raise ProviderError(f"noul question {question.instructions!r} got a choice answer")
            return NoulAnswer(probability=max(0.0, min(1.0, float(raw))))
        # choice question
        if isinstance(raw, str):
            probability = 1.0 if len(question.criteria) == 1 else 0.9
            others = [key for key in question.criteria if key != raw]
            rest = (1.0 - probability) / len(others) if others else 0.0
            return ChoiceAnswer(
                choice=raw,
                confidence=probability,
                probabilities={raw: probability, **{key: rest for key in others}},
            )
        if isinstance(raw, tuple) and len(raw) == 2:
            option, confidence = str(raw[0]), float(raw[1])
            others = [key for key in question.criteria if key != option]
            rest = (1.0 - confidence) / len(others) if others else 0.0
            return ChoiceAnswer(
                choice=option,
                confidence=confidence,
                probabilities={option: confidence, **{key: rest for key in others}},
            )
        if isinstance(raw, Mapping):
            option = str(raw["choice"])
            probabilities = {
                str(key): float(value) for key, value in raw.get("probabilities", {}).items()
            }
            if not probabilities:
                others = [key for key in question.criteria if key != option]
                rest = 0.1 / len(others) if others else 0.0
                probabilities = {option: 0.9, **{key: rest for key in others}}
            confidence = float(raw.get("confidence", probabilities.get(option, 0.9)))
            return ChoiceAnswer(choice=option, confidence=confidence, probabilities=probabilities)
        raise ProviderError(f"cannot coerce {raw!r} into an answer")

    @staticmethod
    def _default(question: Question) -> Answer:
        if isinstance(question, NoulQuestion):
            return NoulAnswer(probability=0.0)
        escape = next(
            (
                key
                for key in question.criteria
                if key.lower().startswith(("none", "unclear", "unknown", "other"))
            ),
            None,
        )
        option = escape or next(iter(question.criteria))
        probability = 1.0 if escape else 1.0 / len(question.criteria)
        others = [key for key in question.criteria if key != option]
        rest = (1.0 - probability) / len(others) if others else 0.0
        return ChoiceAnswer(
            choice=option,
            confidence=max(probability, 1.0 - probability),
            probabilities={option: probability, **{key: rest for key in others}},
        )


#: An explicit alias so call sites can read as "offline" where that is the point.
OfflineProvider = MockProvider


def _tokens(text: str) -> set[str]:
    return set(TOKEN.findall(text.lower()))


class LexicalProvider:
    """Deterministic offline baseline: score each option by token overlap.

    For a choice, an option's ``criteria`` text is compared with the question's
    instruction words and the state's text; the highest overlap wins, and a
    zero-overlap question falls to the escape option when one exists. For a Noul,
    the probability is the share of the instruction's content words found in the
    state. It is deliberately simple and fully reproducible.
    """

    def __init__(self, *, model: str = "lexical/offline", floor: float = 0.4) -> None:
        self.model = model
        self.floor = floor

    @staticmethod
    def _state_text(state: Mapping[str, Any]) -> str:
        parts: list[str] = []
        for value in state.values():
            if isinstance(value, str):
                parts.append(value)
            elif isinstance(value, Mapping):
                parts.extend(str(item) for item in value.values() if isinstance(item, str))
            elif isinstance(value, list):
                for entry in value:
                    if isinstance(entry, str):
                        parts.append(entry)
                    elif isinstance(entry, Mapping):
                        parts.extend(str(item) for item in entry.values() if isinstance(item, str))
        return " ".join(parts)

    def decide(
        self, state: Mapping[str, Any], questions: Mapping[str, Question]
    ) -> ProviderResponse:
        haystack = _tokens(self._state_text(state))
        answers: dict[str, Answer] = {}
        for qid, question in questions.items():
            if isinstance(question, NoulQuestion):
                target = _tokens(question.instructions)
                hit = len(target & haystack) / len(target) if target else 0.0
                answers[qid] = NoulAnswer(probability=max(0.0, min(1.0, hit)))
                continue
            escaped = next(
                (
                    key
                    for key in question.criteria
                    if key.lower().startswith(("none", "unclear", "unknown", "other"))
                ),
                None,
            )
            scored: list[tuple[float, str]] = []
            for option, description in question.criteria.items():
                if option == escaped:
                    continue
                terms = _tokens(description)
                overlap = len(terms & haystack) / len(terms) if terms else 0.0
                scored.append((overlap, option))
            if not scored:
                scored = [(0.0, key) for key in question.criteria]
            scored.sort(key=lambda item: (-item[0], item[1]))
            best_score, best = scored[0]
            if best_score <= 0.0 and escaped is not None:
                best = escaped
            probabilities: dict[str, float] = {key: 0.0 for key in question.criteria}
            if best == escaped:
                probabilities[escaped] = 1.0
                confidence = 1.0
            else:
                probabilities[best] = max(self.floor, min(0.95, best_score if best_score else 0.5))
                rest = 1.0 - probabilities[best]
                others = [key for key in question.criteria if key != best]
                for key in others:
                    probabilities[key] = rest / len(others) if others else 0.0
                confidence = probabilities[best]
            answers[qid] = ChoiceAnswer(choice=best, confidence=confidence, probabilities=probabilities)
        return ProviderResponse(model=self.model, answers=answers)
