from __future__ import annotations

from typing import Any

from .state import StubResult
from .tracing import TraceRecord


def merge_unique_strings(left: list[str] | None, right: list[str] | None) -> list[str]:
    return sorted(set(left or []) | set(right or []))


def merge_stub_results(
    left: list[dict[str, Any]] | None,
    right: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    merged: dict[str, StubResult] = {}
    for raw in [*(left or []), *(right or [])]:
        result = StubResult.model_validate(raw)
        existing = merged.get(result.node)
        if existing is not None and existing != result:
            raise ValueError(f"conflicting outputs for stub {result.node}")
        merged[result.node] = result
    return [merged[node].model_dump(mode="json") for node in sorted(merged)]


def merge_traces(
    left: list[dict[str, Any]] | None,
    right: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    merged: dict[str, TraceRecord] = {}
    for raw in [*(left or []), *(right or [])]:
        record = TraceRecord.model_validate(raw)
        merged.setdefault(record.trace_id, record)
    return [merged[key].model_dump(mode="json") for key in sorted(merged)]

