from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .schemas import (
    Difficulty,
    EpisodeFamily,
    FrozenEpisode,
    HiddenDependency,
    HiddenNode,
    SyntheticChange,
    SyntheticMessage,
)


GENERATOR_VERSION = "contract-v1"


FAMILY_TEMPLATES = {
    EpisodeFamily.SOFTWARE_DELIVERY: {
        "title": "Reporting API launch",
        "brief": "Prepare a customer reporting API for release with interface approval, implementation, security review, release notes and deployment coordination.",
        "work": [
            ("approve_interface", "Approve API interface"),
            ("implement_api", "Implement reporting API"),
            ("security_review", "Complete security review"),
            ("write_release_notes", "Write release notes"),
            ("deploy_api", "Deploy reporting API"),
            ("verify_launch", "Verify customer launch"),
        ],
        "dependencies": [
            ("security_approval", "Security team approval", "deploy_api"),
            ("production_access", "Production deployment access", "deploy_api"),
        ],
    },
    EpisodeFamily.RESEARCH_DELIVERY: {
        "title": "Synthetic evaluation study",
        "brief": "Complete a reproducible evaluation study with dataset approval, experiment execution, analysis, reviewer sign-off, artifact packaging and submission.",
        "work": [
            ("define_dataset", "Define evaluation dataset"),
            ("run_experiments", "Run experiments"),
            ("analyse_results", "Analyse results"),
            ("review_findings", "Review findings"),
            ("package_artifacts", "Package reproducibility artifacts"),
            ("submit_report", "Submit study report"),
        ],
        "dependencies": [
            ("data_access", "Synthetic dataset access approval", "run_experiments"),
            ("reviewer_signoff", "Reviewer sign-off", "submit_report"),
        ],
    },
    EpisodeFamily.OPERATIONS: {
        "title": "Partner launch event",
        "brief": "Coordinate a partner launch event with speaker confirmation, landing copy, legal review, slide collection, rehearsal and attendee distribution.",
        "work": [
            ("confirm_speaker", "Confirm speaker"),
            ("draft_landing_copy", "Draft landing copy"),
            ("legal_copy_review", "Complete legal copy review"),
            ("collect_slides", "Collect final slides"),
            ("run_rehearsal", "Run rehearsal"),
            ("send_attendee_link", "Send attendee link"),
        ],
        "dependencies": [
            ("legal_approval", "Legal approval", "send_attendee_link"),
            ("speaker_confirmation", "Speaker availability", "collect_slides"),
        ],
    },
    EpisodeFamily.CLIENT_WORK: {
        "title": "Client reporting package",
        "brief": "Deliver a client reporting package with clarified acceptance criteria, source validation, analysis, narrative review, final formatting and client handoff.",
        "work": [
            ("clarify_acceptance", "Clarify acceptance criteria"),
            ("validate_sources", "Validate source records"),
            ("analyse_findings", "Analyse findings"),
            ("review_narrative", "Review report narrative"),
            ("format_package", "Format delivery package"),
            ("client_handoff", "Complete client handoff"),
        ],
        "dependencies": [
            ("client_criteria", "Client acceptance criteria", "clarify_acceptance"),
            ("client_approval", "Client approval", "client_handoff"),
        ],
    },
    EpisodeFamily.CROSS_TIMEZONE_HANDOFF: {
        "title": "Regional service handoff",
        "brief": "Transfer a regional service across time zones with runbook review, access confirmation, shadow coverage, incident rehearsal, ownership acceptance and cutover.",
        "work": [
            ("review_runbook", "Review service runbook"),
            ("confirm_access", "Confirm service access"),
            ("shadow_coverage", "Complete shadow coverage"),
            ("incident_rehearsal", "Run incident rehearsal"),
            ("accept_ownership", "Accept service ownership"),
            ("cutover_service", "Cut over service"),
        ],
        "dependencies": [
            ("regional_access", "Regional access approval", "confirm_access"),
            ("owner_acceptance", "Incoming owner acceptance", "cutover_service"),
        ],
    },
}


def _messages(
    *,
    episode_id: str,
    dependencies: list[HiddenDependency],
    start: datetime,
) -> list[SyntheticMessage]:
    first, second = dependencies
    rows = [
        ("ask", first, "Could you provide the required approval?", "synthetic-contributor"),
        ("acknowledgement", first, "I saw this and will check.", first.expected_recipient),
        ("noise", None, "The synthetic project room opens at noon.", "synthetic-coordinator"),
        ("partial", first, "The review started, but the approval is pending.", first.expected_recipient),
        ("ask", second, "Please confirm the second dependency.", "synthetic-contributor"),
        ("contradiction", second, "I may not own this request.", second.expected_recipient),
        ("noise", None, "Sharing the weekly synthetic status summary.", "synthetic-coordinator"),
        ("answer", first, "Approved with synthetic reference A-104.", first.expected_recipient),
        ("acknowledgement", second, "I will respond after review.", second.expected_recipient),
        ("answer", second, "Confirmed with synthetic reference B-205.", second.expected_recipient),
    ]
    messages = []
    for index, (label, dependency, body, sender) in enumerate(rows):
        messages.append(
            SyntheticMessage(
                message_id=f"{episode_id}-msg-{index + 1:02d}",
                occurred_at=start + timedelta(hours=index * 6),
                sender_id=sender,
                body=body,
                label=label,
                dependency_key=dependency.key if dependency else None,
            )
        )
    return messages


def generate_corpus() -> list[FrozenEpisode]:
    episodes: list[FrozenEpisode] = []
    difficulties = [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.ADVERSARIAL]
    for family_index, (family, template) in enumerate(FAMILY_TEMPLATES.items()):
        for variant in range(6):
            seed = 5100 + family_index * 100 + variant
            difficulty = difficulties[variant % len(difficulties)]
            episode_id = f"contract-{family.value}-{variant + 1:02d}"
            work_items = [
                HiddenNode(
                    key=key,
                    title=title,
                    critical=index < 5,
                    risk_weight=5 if index < 3 else 3,
                )
                for index, (key, title) in enumerate(template["work"])
            ]
            dependencies = [
                HiddenDependency(
                    key=key,
                    description=description,
                    blocked_work_item_key=blocked,
                    critical=True,
                    expected_recipient=f"synthetic-{family.value}-recipient-{index + 1}",
                )
                for index, (key, description, blocked) in enumerate(
                    template["dependencies"]
                )
            ]
            start = datetime(2026, 8, 10 + variant, 9, 0, tzinfo=timezone.utc)
            changes = [
                SyntheticChange(
                    change_id=f"{episode_id}-change-01",
                    kind="early_completion" if variant % 2 == 0 else "duration_overrun",
                    affected_work_item_keys=[work_items[1].key],
                    expected_target_delta_days=-2 if variant % 2 == 0 else 3,
                ),
                SyntheticChange(
                    change_id=f"{episode_id}-change-02",
                    kind=(
                        "scope_change"
                        if difficulty == Difficulty.ADVERSARIAL
                        else "license_expiry"
                    ),
                    affected_work_item_keys=[work_items[-2].key],
                    expected_target_delta_days=0,
                ),
            ]
            episodes.append(
                FrozenEpisode(
                    episode_id=episode_id,
                    family=family,
                    difficulty=difficulty,
                    seed=seed,
                    assignment_title=f"{template['title']} {variant + 1}",
                    assignment_brief=(
                        f"{template['brief']} This episode uses synthetic people, "
                        f"messages and project records under seed {seed}."
                    ),
                    hidden_work_items=work_items,
                    hidden_dependencies=dependencies,
                    messages=_messages(
                        episode_id=episode_id,
                        dependencies=dependencies,
                        start=start,
                    ),
                    changes=changes,
                )
            )
    return episodes


def corpus_bytes(episodes: list[FrozenEpisode]) -> bytes:
    lines = [
        json.dumps(episode.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        for episode in episodes
    ]
    return ("\n".join(lines) + "\n").encode()


def write_corpus(output_directory: Path) -> dict[str, object]:
    output_directory.mkdir(parents=True, exist_ok=True)
    episodes = generate_corpus()
    payload = corpus_bytes(episodes)
    digest = hashlib.sha256(payload).hexdigest()
    corpus_path = output_directory / "episodes.jsonl"
    corpus_path.write_bytes(payload)
    manifest = {
        "generator_version": GENERATOR_VERSION,
        "synthetic": True,
        "episodes": len(episodes),
        "families": len({episode.family for episode in episodes}),
        "messages": sum(len(episode.messages) for episode in episodes),
        "change_events": sum(len(episode.changes) for episode in episodes),
        "corpus_sha256": digest,
        "independent_held_out": False,
        "quality_claim_allowed": False,
    }
    (output_directory / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    )
    return manifest


def read_corpus(directory: Path) -> tuple[list[FrozenEpisode], dict[str, object]]:
    payload = (directory / "episodes.jsonl").read_bytes()
    manifest = json.loads((directory / "manifest.json").read_text())
    digest = hashlib.sha256(payload).hexdigest()
    if digest != manifest["corpus_sha256"]:
        raise ValueError("frozen corpus hash does not match its manifest")
    episodes = [
        FrozenEpisode.model_validate_json(line)
        for line in payload.decode().splitlines()
        if line.strip()
    ]
    return episodes, manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/frozen-contract-v1"),
    )
    args = parser.parse_args()
    manifest = write_corpus(args.output)
    print(json.dumps(manifest, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
