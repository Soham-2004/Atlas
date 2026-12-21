import json
from pathlib import Path

from agentic_project_manager.evaluation.demo import build_demo_snapshot


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_integrated_demo_runs_all_product_slices() -> None:
    snapshot = build_demo_snapshot()
    assert snapshot["synthetic"] is True
    assert snapshot["project"]["current_version"] == 6
    assert len(snapshot["versions"]) == 6
    assert snapshot["pending_approval"]["status"] == "awaiting_manager"
    assert snapshot["pending_approval"]["target_before"] == "2026-09-19"
    assert snapshot["pending_approval"]["target_after"] == "2026-09-21"
    shifts = [
        item["delta_days"]
        for item in snapshot["pending_approval"]["operations"]
        if item["operation"] == "shift_date"
    ]
    assert shifts == [2, 2]
    assert snapshot["communication"]["partial_reply_status"] == "awaiting_answer"
    assert snapshot["communication"]["answer_status"] == "satisfied"
    assert snapshot["communication"]["sandbox_messages"] == 1


def test_demo_preserves_completed_work_and_human_authority() -> None:
    snapshot = build_demo_snapshot()
    work = {item["key"]: item for item in snapshot["work_items"]}
    assert work["implement_api"]["state"] == "done"
    assert snapshot["pending_approval"]["status"] == "awaiting_manager"
    assert all(version["decision"] == "approved" for version in snapshot["versions"])
    assert all(version["actor"].startswith("synthetic-") for version in snapshot["versions"])


def test_committed_demo_snapshot_matches_generated_product_state() -> None:
    committed = json.loads((PROJECT_ROOT / "artifacts" / "demo-snapshot.json").read_text())
    generated = build_demo_snapshot()
    assert committed == generated
    assert json.loads(
        (PROJECT_ROOT / "web" / "public" / "demo-snapshot.json").read_text()
    ) == committed


def test_known_failure_register_has_at_least_ten_entries() -> None:
    text = (PROJECT_ROOT / "docs" / "known-failures.md").read_text()
    assert sum(line.startswith("## KF-") for line in text.splitlines()) >= 10
