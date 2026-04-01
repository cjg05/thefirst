from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from .models import ReviewReport, TaskState, to_dict, utc_now_iso


class PlatformStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_db(self) -> None:
        with closing(self._connect()) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS review_tasks (
                  id TEXT PRIMARY KEY,
                  contract_name TEXT NOT NULL,
                  contract_type TEXT NOT NULL,
                  rule_pack_id TEXT NOT NULL,
                  state TEXT NOT NULL,
                  created_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL,
                  report_json TEXT,
                  score_json TEXT
                );

                CREATE TABLE IF NOT EXISTS task_events (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  task_id TEXT NOT NULL,
                  timestamp TEXT NOT NULL,
                  state TEXT NOT NULL,
                  step TEXT NOT NULL,
                  message TEXT NOT NULL,
                  payload_json TEXT NOT NULL
                );
                """
            )
            connection.commit()

    def create_task(self, task_id: str, *, contract_name: str, contract_type: str, rule_pack_id: str) -> None:
        timestamp = utc_now_iso()
        with closing(self._connect()) as connection:
            connection.execute(
                """
                INSERT INTO review_tasks (id, contract_name, contract_type, rule_pack_id, state, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (task_id, contract_name, contract_type, rule_pack_id, "initialized", timestamp, timestamp),
            )
            connection.commit()

    def add_event(
        self,
        task_id: str,
        *,
        state: TaskState,
        step: str,
        message: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        timestamp = utc_now_iso()
        payload_json = json.dumps(payload or {}, ensure_ascii=False)
        with closing(self._connect()) as connection:
            connection.execute(
                """
                INSERT INTO task_events (task_id, timestamp, state, step, message, payload_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (task_id, timestamp, state, step, message, payload_json),
            )
            connection.execute(
                "UPDATE review_tasks SET state = ?, updated_at = ? WHERE id = ?",
                (state, timestamp, task_id),
            )
            connection.commit()

    def save_report(self, report: ReviewReport) -> None:
        with closing(self._connect()) as connection:
            connection.execute(
                """
                UPDATE review_tasks
                SET state = ?, updated_at = ?, report_json = ?, score_json = ?
                WHERE id = ?
                """,
                (
                    report.task_state,
                    utc_now_iso(),
                    json.dumps(to_dict(report), ensure_ascii=False),
                    json.dumps(to_dict(report.scorecard), ensure_ascii=False) if report.scorecard else None,
                    report.id,
                ),
            )
            connection.commit()

    def list_tasks(self, limit: int = 20) -> list[dict[str, Any]]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT id, contract_name, contract_type, rule_pack_id, state, created_at, updated_at
                FROM review_tasks
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT id, contract_name, contract_type, rule_pack_id, state, created_at, updated_at, report_json
                FROM review_tasks
                WHERE id = ?
                """,
                (task_id,),
            ).fetchone()
        return dict(row) if row else None

    def list_events(self, task_id: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT timestamp, state, step, message, payload_json
                FROM task_events
                WHERE task_id = ?
                ORDER BY id ASC
                """,
                (task_id,),
            ).fetchall()
        return [dict(row) for row in rows]
