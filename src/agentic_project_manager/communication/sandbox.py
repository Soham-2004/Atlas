from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from agentic_project_manager.graph.identifiers import stable_id

from .schemas import OutboundMessage, SandboxReceipt


class SlackSandbox:
    """SQLite outbox that never contacts Slack or another external service."""

    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.database_path)
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS part4_sandbox_messages (
                action_id TEXT PRIMARY KEY,
                sandbox_message_id TEXT NOT NULL,
                event_id TEXT NOT NULL,
                policy_id TEXT NOT NULL,
                dependency_key TEXT NOT NULL,
                recipient_id TEXT NOT NULL,
                channel TEXT NOT NULL,
                body TEXT NOT NULL,
                sent_at TEXT NOT NULL
            )
            """
        )
        self.connection.commit()

    def send(self, message: OutboundMessage) -> SandboxReceipt:
        existing = self.connection.execute(
            """
            SELECT sandbox_message_id, event_id, policy_id, dependency_key,
                   recipient_id, channel, body, sent_at
            FROM part4_sandbox_messages WHERE action_id = ?
            """,
            (message.action_id,),
        ).fetchone()
        if existing is not None:
            expected = (
                existing[1],
                existing[2],
                existing[3],
                existing[4],
                existing[5],
                existing[6],
            )
            actual = (
                message.event_id,
                message.policy_id,
                message.dependency_key,
                message.recipient_id,
                message.channel,
                message.body,
            )
            if expected != actual:
                raise ValueError("action ID was reused for a different sandbox message")
            return SandboxReceipt(
                sandbox_message_id=existing[0],
                action_id=message.action_id,
                sent_at=datetime.fromisoformat(existing[7]),
                duplicate=True,
            )

        sent_at = datetime.now(timezone.utc)
        sandbox_message_id = stable_id("sandbox", message.action_id)
        self.connection.execute(
            """
            INSERT INTO part4_sandbox_messages (
                action_id, sandbox_message_id, event_id, policy_id,
                dependency_key, recipient_id, channel, body, sent_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                message.action_id,
                sandbox_message_id,
                message.event_id,
                message.policy_id,
                message.dependency_key,
                message.recipient_id,
                message.channel,
                message.body,
                sent_at.isoformat(),
            ),
        )
        self.connection.commit()
        return SandboxReceipt(
            sandbox_message_id=sandbox_message_id,
            action_id=message.action_id,
            sent_at=sent_at,
        )

    def messages(self) -> list[dict[str, str]]:
        rows = self.connection.execute(
            """
            SELECT action_id, sandbox_message_id, event_id, policy_id,
                   dependency_key, recipient_id, channel, body, sent_at
            FROM part4_sandbox_messages ORDER BY sent_at, action_id
            """
        ).fetchall()
        names = (
            "action_id",
            "sandbox_message_id",
            "event_id",
            "policy_id",
            "dependency_key",
            "recipient_id",
            "channel",
            "body",
            "sent_at",
        )
        return [dict(zip(names, row, strict=True)) for row in rows]

    def close(self) -> None:
        self.connection.close()
