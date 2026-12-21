import pytest
from pydantic import ValidationError

from agentic_project_manager.graph.reducers import merge_stub_results


def test_reducer_sorts_typed_results() -> None:
    merged = merge_stub_results(
        [{"node": "b", "branch": "planning", "status": "ok", "payload": {}}],
        [{"node": "a", "branch": "planning", "status": "ok", "payload": {}}],
    )
    assert [item["node"] for item in merged] == ["a", "b"]


def test_reducer_rejects_malformed_output() -> None:
    with pytest.raises(ValidationError):
        merge_stub_results([], [{"node": "bad", "branch": "planning", "status": "wat"}])


def test_reducer_rejects_conflicting_output() -> None:
    left = [{"node": "same", "branch": "planning", "status": "ok", "payload": {"a": 1}}]
    right = [{"node": "same", "branch": "planning", "status": "ok", "payload": {"a": 2}}]
    with pytest.raises(ValueError, match="conflicting"):
        merge_stub_results(left, right)

