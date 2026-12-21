from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Protocol, TypeVar

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict

from .prompts import PROMPT_VERSION


T = TypeVar("T", bound=BaseModel)
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MODEL = "claude-haiku-4-5-20251001"


class ModelCall(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    value: BaseModel
    model: str
    prompt_version: str = PROMPT_VERSION
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0


class PlanningModel(Protocol):
    def generate(
        self,
        *,
        role: str,
        system_prompt: str,
        payload: dict[str, Any],
        output_type: type[T],
    ) -> ModelCall: ...


def _extract_text(response: Any) -> str:
    return "".join(
        block.text
        for block in getattr(response, "content", []) or []
        if getattr(block, "type", None) == "text"
    ).strip()


def _extract_json(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        lines = lines[1:-1] if lines[-1].strip() == "```" else lines[1:]
        stripped = "\n".join(lines)
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start < 0 or end < start:
        raise ValueError("model response did not contain a JSON object")
    return stripped[start : end + 1]


class AnthropicPlanningModel:
    def __init__(self, *, client: Any | None = None, model: str | None = None):
        load_dotenv(PROJECT_ROOT / ".env")
        if client is None:
            api_key = os.environ.get("ANTHROPIC_API_KEY")
            if not api_key:
                raise RuntimeError(
                    "ANTHROPIC_API_KEY is not set. Put it in this repository's .env "
                    "or export it before running a live model command."
                )
            import anthropic

            client = anthropic.Anthropic(api_key=api_key)
        self.client = client
        self.model = model or os.environ.get("APM_MODEL", DEFAULT_MODEL)

    def generate(
        self,
        *,
        role: str,
        system_prompt: str,
        payload: dict[str, Any],
        output_type: type[T],
    ) -> ModelCall:
        message = {
            "input": payload,
            "output_schema": output_type.model_json_schema(),
        }
        started = time.perf_counter()
        response = self.client.messages.create(
            model=self.model,
            max_tokens=4096,
            temperature=0,
            system=system_prompt,
            messages=[
                {
                    "role": "user",
                    "content": json.dumps(message, ensure_ascii=True, sort_keys=True, default=str),
                }
            ],
        )
        value = output_type.model_validate_json(_extract_json(_extract_text(response)))
        usage = getattr(response, "usage", None)
        return ModelCall(
            value=value,
            model=self.model,
            input_tokens=getattr(usage, "input_tokens", 0) or 0,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


class ScriptedPlanningModel:
    """Deterministic model double for graph contracts and offline benchmarks."""

    def __init__(self, scripts: dict[str, list[dict[str, Any]] | dict[str, Any]]):
        self.scripts = {
            role: list(values) if isinstance(values, list) else [values]
            for role, values in scripts.items()
        }
        self.calls: list[str] = []

    def generate(
        self,
        *,
        role: str,
        system_prompt: str,
        payload: dict[str, Any],
        output_type: type[T],
    ) -> ModelCall:
        del system_prompt, payload
        self.calls.append(role)
        queue = self.scripts.get(role, [])
        if not queue:
            raise AssertionError(f"no scripted response remains for {role}")
        return ModelCall(
            value=output_type.model_validate(queue.pop(0)),
            model="scripted-contract-v1",
        )
