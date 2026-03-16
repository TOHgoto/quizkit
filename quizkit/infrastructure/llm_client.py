from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
from urllib import error, request

from quizkit.config import LLMConfig


class LLMProviderError(RuntimeError):
    pass


@dataclass
class LLMResponse:
    text: str
    provider: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class BaseLLMProvider(ABC):
    def __init__(self, cfg: LLMConfig) -> None:
        self.cfg = cfg

    @abstractmethod
    def optimize_question(self, question_text: str, options: list[str], answer_text: str) -> LLMResponse:
        raise NotImplementedError

    @abstractmethod
    def generate_explanation(self, question_text: str, options: list[str], answer_text: str) -> LLMResponse:
        raise NotImplementedError

    @abstractmethod
    def generate_study_recommendation(self, payload: dict[str, Any]) -> LLMResponse:
        raise NotImplementedError

    @abstractmethod
    def generate_questions(self, lecture_content: str, count: int, question_types: list[str] | None = None) -> LLMResponse:
        raise NotImplementedError

    @abstractmethod
    def grade_answer(self, question_text: str, answer_text: str, user_answer: str) -> LLMResponse:
        raise NotImplementedError

    @abstractmethod
    def generate_hint(self, question_text: str, options: list[str], answer_text: str, user_state: dict[str, Any]) -> LLMResponse:
        raise NotImplementedError


class OpenAICompatibleProvider(BaseLLMProvider):
    def _chat(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"
        body = {
            "model": self.cfg.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self.cfg.temperature,
            "max_tokens": self.cfg.max_tokens,
        }
        data = _request_with_retries(
            method="POST",
            url=url,
            headers={
                "Authorization": f"Bearer {self.cfg.api_key}",
                "Content-Type": "application/json",
            },
            body=body,
            timeout=self.cfg.timeout_seconds,
            max_retries=self.cfg.max_retries,
        )
        try:
            text = data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError(f"Invalid OpenAI-compatible response format: {data}") from exc
        usage = data.get("usage") or {}
        return LLMResponse(
            text=text,
            provider=self.cfg.provider,
            model=self.cfg.model,
            prompt_tokens=_safe_int(usage.get("prompt_tokens")),
            completion_tokens=_safe_int(usage.get("completion_tokens")),
            total_tokens=_safe_int(usage.get("total_tokens")),
        )

    def optimize_question(self, question_text: str, options: list[str], answer_text: str) -> LLMResponse:
        options_block = "\n".join(f"- {opt}" for opt in options)
        user_prompt = (
            "Please optimize the following quiz item for clarity and pedagogy while preserving meaning and difficulty. "
            "Return strict JSON only (no markdown), with keys: improved_question (string), improved_options (array of strings), "
            "improved_answer (string), rationale (string).\n\n"
            f"Question:\n{question_text}\n\n"
            f"Options:\n{options_block or '(no options)'}\n\n"
            f"Correct answer:\n{answer_text}"
        )
        return self._chat(
            system_prompt="You are an expert instructional designer for engineering quizzes.",
            user_prompt=user_prompt,
        )

    def generate_explanation(self, question_text: str, options: list[str], answer_text: str) -> LLMResponse:
        options_block = "\n".join(f"- {opt}" for opt in options)
        user_prompt = (
            "Generate a short, accurate explanation for this quiz item. "
            "Explain why the answer is correct and briefly mention one common misconception. "
            "Keep it under 120 words.\n\n"
            f"Question:\n{question_text}\n\n"
            f"Options:\n{options_block or '(no options)'}\n\n"
            f"Correct answer:\n{answer_text}"
        )
        return self._chat(
            system_prompt="You are a concise and accurate teaching assistant.",
            user_prompt=user_prompt,
        )

    def generate_study_recommendation(self, payload: dict[str, Any]) -> LLMResponse:
        user_prompt = (
            "You are given a quiz attempt profile. Create a focused study recommendation in markdown. "
            "Include: 1) priority weak topics, 2) likely misconception patterns, 3) a 3-step next revision plan.\n\n"
            f"Attempt payload:\n{json.dumps(payload, ensure_ascii=False, indent=2)}"
        )
        return self._chat(
            system_prompt="You are an exam coaching assistant for unmanned systems.",
            user_prompt=user_prompt,
        )

    def generate_questions(self, lecture_content: str, count: int, question_types: list[str] | None = None) -> LLMResponse:
        type_hint = f" Allowed question types: {', '.join(question_types)}." if question_types else ""
        user_prompt = (
            f"Please generate {count} quiz items based on the following lecture content.{type_hint} "
            "Return a JSON object with a single root key 'items', containing a list of objects. "
            "Strictly follow this structure: {\"items\": [{\"question\": \"...\", \"type\": \"...\", \"options\": [...], \"answer\": \"...\", \"explanation\": \"...\", \"difficulty\": \"...\", \"tags\": [...]}]}.\n\n"
            f"Content:\n{lecture_content}"
        )
        return self._chat(
            system_prompt="You are an expert instructional designer. Only output raw JSON. Do not wrap in markdown code blocks.",
            user_prompt=user_prompt,
        )

    def grade_answer(self, question_text: str, answer_text: str, user_answer: str) -> LLMResponse:
        user_prompt = (
            "Grade the following short-answer response. Return strict JSON matching the GradingResponse schema.\n\n"
            f"Question: {question_text}\n"
            f"Standard Answer: {answer_text}\n"
            f"User Response: {user_answer}"
        )
        return self._chat(
            system_prompt="You are a fair and precise teaching assistant. Only output raw JSON. Do not wrap in markdown code blocks.",
            user_prompt=user_prompt,
        )

    def generate_hint(self, question_text: str, options: list[str], answer_text: str, user_state: dict[str, Any]) -> LLMResponse:
        options_block = "\n".join(f"- {opt}" for opt in options)
        user_prompt = (
            "Provide a helpful hint for this question without giving away the answer. "
            "Return strict JSON matching the HintResponse schema.\n\n"
            f"Question: {question_text}\n"
            f"Options:\n{options_block or '(no options)'}\n"
            f"Answer: {answer_text}\n"
            f"User State: {json.dumps(user_state)}"
        )
        return self._chat(
            system_prompt="You are a supportive tutor. Only output JSON.",
            user_prompt=user_prompt,
        )


class AnthropicProvider(BaseLLMProvider):
    def _chat(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        url = self.cfg.base_url.rstrip("/") + "/v1/messages"
        body = {
            "model": self.cfg.model,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
            "temperature": self.cfg.temperature,
            "max_tokens": self.cfg.max_tokens,
        }
        data = _request_with_retries(
            method="POST",
            url=url,
            headers={
                "x-api-key": self.cfg.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            body=body,
            timeout=self.cfg.timeout_seconds,
            max_retries=self.cfg.max_retries,
        )
        try:
            chunks = data.get("content", [])
            text = "".join(chunk.get("text", "") for chunk in chunks if isinstance(chunk, dict)).strip()
            if not text:
                raise ValueError("empty content")
        except Exception as exc:  # noqa: BLE001
            raise LLMProviderError(f"Invalid Anthropic response format: {data}") from exc
        usage = data.get("usage") or {}
        input_tokens = _safe_int(usage.get("input_tokens"))
        output_tokens = _safe_int(usage.get("output_tokens"))
        total_tokens = None
        if input_tokens is not None and output_tokens is not None:
            total_tokens = input_tokens + output_tokens
        return LLMResponse(
            text=text,
            provider=self.cfg.provider,
            model=self.cfg.model,
            prompt_tokens=input_tokens,
            completion_tokens=output_tokens,
            total_tokens=total_tokens,
        )

    def optimize_question(self, question_text: str, options: list[str], answer_text: str) -> LLMResponse:
        options_block = "\n".join(f"- {opt}" for opt in options)
        return self._chat(
            system_prompt="You are an expert instructional designer for engineering quizzes.",
            user_prompt=(
                "Optimize this quiz item while preserving intent and difficulty. "
                "Return strict JSON only with keys: improved_question, improved_options, improved_answer, rationale.\n\n"
                f"Question:\n{question_text}\n\nOptions:\n{options_block or '(no options)'}\n\n"
                f"Correct answer:\n{answer_text}"
            ),
        )

    def generate_explanation(self, question_text: str, options: list[str], answer_text: str) -> LLMResponse:
        options_block = "\n".join(f"- {opt}" for opt in options)
        return self._chat(
            system_prompt="You are a concise and accurate teaching assistant.",
            user_prompt=(
                "Generate an explanation under 120 words, including one misconception warning.\n\n"
                f"Question:\n{question_text}\n\nOptions:\n{options_block or '(no options)'}\n\n"
                f"Correct answer:\n{answer_text}"
            ),
        )

    def generate_study_recommendation(self, payload: dict[str, Any]) -> LLMResponse:
        return self._chat(
            system_prompt="You are an exam coaching assistant for unmanned systems.",
            user_prompt=(
                "Create a focused study recommendation with: weak topics, misconception patterns, and a 3-step plan.\n\n"
                f"Attempt payload:\n{json.dumps(payload, ensure_ascii=False, indent=2)}"
            ),
        )

    def generate_questions(self, lecture_content: str, count: int, question_types: list[str] | None = None) -> LLMResponse:
        type_hint = f" Allowed question types: {', '.join(question_types)}." if question_types else ""
        return self._chat(
            system_prompt="You are an expert instructional designer. Only output JSON.",
            user_prompt=(
                f"Please generate {count} quiz items based on the following lecture content.{type_hint} "
                "Return strict JSON matching the QuestionGenerationResponse schema.\n\n"
                f"Content:\n{lecture_content}"
            ),
        )

    def grade_answer(self, question_text: str, answer_text: str, user_answer: str) -> LLMResponse:
        return self._chat(
            system_prompt="You are a fair and precise teaching assistant. Only output JSON.",
            user_prompt=(
                "Grade the following short-answer response. Return strict JSON matching the GradingResponse schema.\n\n"
                f"Question: {question_text}\n"
                f"Standard Answer: {answer_text}\n"
                f"User Response: {user_answer}"
            ),
        )

    def generate_hint(self, question_text: str, options: list[str], answer_text: str, user_state: dict[str, Any]) -> LLMResponse:
        options_block = "\n".join(f"- {opt}" for opt in options)
        return self._chat(
            system_prompt="You are a supportive tutor. Only output JSON.",
            user_prompt=(
                "Provide a helpful hint for this question without giving away the answer. "
                "Return strict JSON matching the HintResponse schema.\n\n"
                f"Question: {question_text}\n"
                f"Options:\n{options_block or '(no options)'}\n"
                f"Answer: {answer_text}\n"
                f"User State: {json.dumps(user_state)}"
            ),
        )


def get_llm_provider(cfg: LLMConfig) -> BaseLLMProvider:
    provider = cfg.provider.strip().lower()
    if provider in {"openai", "openai_compatible", "openai-compatible"}:
        return OpenAICompatibleProvider(cfg)
    if provider == "anthropic":
        return AnthropicProvider(cfg)
    raise LLMProviderError(f"Unsupported LLM provider: {cfg.provider}")


def _request_with_retries(
    method: str,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    timeout: int,
    max_retries: int,
) -> dict[str, Any]:
    last_error: Exception | None = None
    payload = json.dumps(body).encode("utf-8")

    for attempt in range(max_retries + 1):
        req = request.Request(url=url, data=payload, method=method)
        for key, value in headers.items():
            req.add_header(key, value)
        try:
            with request.urlopen(req, timeout=timeout) as resp:  # nosec B310
                response_text = resp.read().decode("utf-8")
                return json.loads(response_text)
        except (error.HTTPError, error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt >= max_retries:
                break
            time.sleep(min(2**attempt, 4))

    raise LLMProviderError(f"LLM request failed after retries: {last_error}")


def _safe_int(value: Any) -> int | None:
    try:
        if value is None:
            return None
        return int(value)
    except (TypeError, ValueError):
        return None
