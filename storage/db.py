from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterator


DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "task_weaver.db"


def get_local_timestamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class StorageManager:
    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self._init_db()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self.connect() as conn:
            cols = [
                row["name"]
                for row in conn.execute("PRAGMA table_info(execution_runs)").fetchall()
            ]
            if cols and "updated_nodes_json" not in cols:
                conn.execute("DROP TABLE IF EXISTS execution_traces;")
                conn.execute("DROP TABLE IF EXISTS execution_runs;")

            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS nodes (
                    node_id TEXT PRIMARY KEY,
                    operation TEXT NOT NULL,
                    params_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS edges (
                    source_id TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (source_id, target_id),
                    FOREIGN KEY (source_id) REFERENCES nodes(node_id) ON DELETE CASCADE,
                    FOREIGN KEY (target_id) REFERENCES nodes(node_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS artifact_cache (
                    signature TEXT PRIMARY KEY,
                    node_id TEXT NOT NULL,
                    output_json TEXT NOT NULL,
                    output_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS execution_runs (
                    run_id TEXT PRIMARY KEY,
                    updated_nodes_json TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    total_nodes INTEGER NOT NULL DEFAULT 0,
                    recomputed_count INTEGER NOT NULL DEFAULT 0,
                    cache_hit_count INTEGER NOT NULL DEFAULT 0,
                    cutoff_count INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS execution_traces (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    node_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    signature TEXT NOT NULL,
                    output_hash TEXT,
                    duration_ms REAL NOT NULL,
                    recorded_at TEXT NOT NULL,
                    FOREIGN KEY (run_id) REFERENCES execution_runs(run_id) ON DELETE CASCADE
                );
                """
            )

    def upsert_node(self, node_id: str, operation: str, params: dict[str, Any]) -> None:
        now = get_local_timestamp()
        params_json = json.dumps(params, sort_keys=True)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO nodes (node_id, operation, params_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(node_id) DO UPDATE SET
                    operation = excluded.operation,
                    params_json = excluded.params_json,
                    updated_at = excluded.updated_at
                """,
                (node_id, operation, params_json, now),
            )

    def delete_node(self, node_id: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM nodes WHERE node_id = ?", (node_id,))

    def get_all_nodes(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM nodes ORDER BY node_id").fetchall()
            return [
                {
                    "node_id": row["node_id"],
                    "operation": row["operation"],
                    "params": json.loads(row["params_json"]),
                    "updated_at": row["updated_at"],
                }
                for row in rows
            ]

    def add_edge(self, source_id: str, target_id: str) -> None:
        now = get_local_timestamp()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO edges (source_id, target_id, created_at)
                VALUES (?, ?, ?)
                """,
                (source_id, target_id, now),
            )

    def remove_edge(self, source_id: str, target_id: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM edges WHERE source_id = ? AND target_id = ?",
                (source_id, target_id),
            )

    def get_all_edges(self) -> list[tuple[str, str]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT source_id, target_id FROM edges ORDER BY source_id, target_id"
            ).fetchall()
            return [(row["source_id"], row["target_id"]) for row in rows]

    def get_cached_artifact(self, signature: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM artifact_cache WHERE signature = ?",
                (signature,),
            ).fetchone()
            if row is None:
                return None
            return {
                "signature": row["signature"],
                "node_id": row["node_id"],
                "output": json.loads(row["output_json"]),
                "output_hash": row["output_hash"],
                "created_at": row["created_at"],
            }

    def save_cached_artifact(
        self,
        signature: str,
        node_id: str,
        output: Any,
        output_hash: str,
    ) -> None:
        now = get_local_timestamp()
        output_json = json.dumps(output, sort_keys=True, default=str)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO artifact_cache (signature, node_id, output_json, output_hash, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(signature) DO UPDATE SET
                    output_json = excluded.output_json,
                    output_hash = excluded.output_hash,
                    created_at = excluded.created_at
                """,
                (signature, node_id, output_json, output_hash, now),
            )

    def create_run(self, run_id: str, updated_nodes: list[str]) -> None:
        now = get_local_timestamp()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO execution_runs (run_id, updated_nodes_json, started_at)
                VALUES (?, ?, ?)
                """,
                (run_id, json.dumps(updated_nodes), now),
            )

    def record_trace(
        self,
        run_id: str,
        node_id: str,
        status: str,
        signature: str,
        output_hash: str | None,
        duration_ms: float,
    ) -> None:
        now = get_local_timestamp()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO execution_traces (
                    run_id, node_id, status, signature, output_hash, duration_ms, recorded_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, node_id, status, signature, output_hash, round(duration_ms, 3), now),
            )

    def finalize_run(
        self,
        run_id: str,
        total_nodes: int,
        recomputed_count: int,
        cache_hit_count: int,
        cutoff_count: int,
    ) -> None:
        now = get_local_timestamp()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE execution_runs
                SET finished_at = ?,
                    total_nodes = ?,
                    recomputed_count = ?,
                    cache_hit_count = ?,
                    cutoff_count = ?
                WHERE run_id = ?
                """,
                (now, total_nodes, recomputed_count, cache_hit_count, cutoff_count, run_id),
            )

    def get_recent_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM execution_runs ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [
                {
                    "run_id": row["run_id"],
                    "updated_nodes": json.loads(row["updated_nodes_json"]),
                    "started_at": row["started_at"],
                    "finished_at": row["finished_at"],
                    "total_nodes": row["total_nodes"],
                    "recomputed_count": row["recomputed_count"],
                    "cache_hit_count": row["cache_hit_count"],
                    "cutoff_count": row["cutoff_count"],
                }
                for row in rows
            ]

    def get_run_traces(self, run_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM execution_traces WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            ).fetchall()
            return [dict(row) for row in rows]