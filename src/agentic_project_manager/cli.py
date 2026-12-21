from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from agentic_project_manager.fixtures import minimum_fixtures
from agentic_project_manager.graph.state import HumanDecision
from agentic_project_manager.runtime.graph import GraphRuntime


def _summary(name: str, value: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "fixture": name,
        "run_id": value.get("run_id"),
        "route": value.get("route"),
        "status": value.get("status"),
        "stub_nodes": sorted(item["node"] for item in value.get("stub_results", [])),
        "errors": value.get("errors", []),
        "trace": value.get("traces", []),
        **extra,
    }


def main() -> None:
    fixtures = minimum_fixtures()
    with tempfile.TemporaryDirectory(prefix="apm-part1-") as directory:
        root = Path(directory)
        for name, event in fixtures.items():
            database = root / f"{name}.sqlite"
            runtime = GraphRuntime(database)
            try:
                first = runtime.start(event)
                if name == "malformed_output":
                    raise AssertionError("malformed fixture unexpectedly succeeded")
                if name == "required_timeout":
                    print(json.dumps(_summary(name, first.value), sort_keys=True))
                    continue
                runtime.close()
                runtime = GraphRuntime(database)
                final = runtime.resume(
                    event.event_id,
                    HumanDecision(action="approve", actor_id="synthetic-human"),
                )
                extra = {"interrupt_survived_restart": bool(first.interrupts)}
                if name == "idempotent_replay":
                    replay = runtime.start(event)
                    extra["duplicate"] = replay.duplicate
                    extra["trace_count_after_replay"] = len(replay.value["traces"])
                print(json.dumps(_summary(name, final.value, **extra), sort_keys=True))
            except Exception as error:
                snapshot = runtime.committed_values(event.event_id)
                print(
                    json.dumps(
                        _summary(
                            name,
                            dict(snapshot),
                            expected_error=type(error).__name__,
                            error=str(error),
                        ),
                        sort_keys=True,
                    )
                )
            finally:
                runtime.close()


if __name__ == "__main__":
    main()
