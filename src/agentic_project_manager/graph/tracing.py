from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .identifiers import content_ref, stable_id


class TraceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    trace_id: str
    run_id: str
    node: str
    input_ref: str
    output_ref: str
    route: Literal["planning", "monitoring", "communication"]
    retry: int = Field(ge=0)
    latency_ms: int = Field(ge=0)
    status: Literal["ok", "interrupted", "timeout", "error"]
    error: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    cycle: int | None = Field(default=None, ge=0)


def make_trace(
    *,
    state: dict[str, Any],
    node: str,
    output: Any,
    status: Literal["ok", "interrupted", "timeout", "error"] = "ok",
    error: str | None = None,
    phase: str = "complete",
    latency_ms: int = 0,
    model: str | None = None,
    prompt_version: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    cycle: int | None = None,
) -> dict[str, Any]:
    run_id = state["run_id"]
    route = state["route"]
    record = TraceRecord(
        trace_id=stable_id("trace", run_id, node, phase),
        run_id=run_id,
        node=node,
        input_ref=content_ref(
            {
                "event_id": state.get("event_id"),
                "route": route,
                "status": state.get("status"),
                "stub_nodes": sorted(
                    item.get("node", "") for item in state.get("stub_results", [])
                ),
            }
        ),
        output_ref=content_ref(output),
        route=route,
        retry=0,
        latency_ms=latency_ms,
        status=status,
        error=error,
        model=model,
        prompt_version=prompt_version,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cycle=cycle,
    )
    return record.model_dump(mode="json")
