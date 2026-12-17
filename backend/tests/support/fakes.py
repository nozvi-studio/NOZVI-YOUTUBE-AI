from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.dialects import postgresql

from backend.app.models.transvoice import (
    DubBatch,
    DubTask,
    DubTaskChunk,
    UserDriveCredential,
)


class FakeScalars:
    def __init__(self, items: list[Any]) -> None:
        self._items = list(items)

    def all(self) -> list[Any]:
        return list(self._items)

    def first(self) -> Any:
        return self._items[0] if self._items else None

    def one_or_none(self) -> Any:
        if not self._items:
            return None
        return self._items[0]


class FakeMappings:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = list(rows)

    def all(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for row in self._rows:
            if isinstance(row, dict):
                result.append(dict(row))
            elif hasattr(row, "__table__"):
                result.append({c.name: getattr(row, c.name) for c in row.__table__.columns})
        return result

    def first(self) -> dict[str, Any] | None:
        mapped = self.all()
        return mapped[0] if mapped else None


class FakeResult:
    def __init__(
        self,
        rows: list[Any] | None = None,
        *,
        rowcount: int | None = None,
    ) -> None:
        self._rows = list(rows or [])
        self.rowcount = len(self._rows) if rowcount is None else rowcount

    def scalars(self) -> FakeScalars:
        return FakeScalars(self._rows)

    def mappings(self) -> FakeMappings:
        return FakeMappings(self._rows)

    def scalar_one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None

    def scalar_one(self) -> Any:
        if not self._rows:
            raise LookupError("No row was found when one was required")
        return self._rows[0]

    def scalar(self) -> Any:
        return self._rows[0] if self._rows else None

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def fetchone(self) -> Any:
        return self.first()

    def all(self) -> list[Any]:
        return list(self._rows)

    def fetchall(self) -> list[Any]:
        return list(self._rows)


class _NoopAsyncTx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, _exc_type, _exc, _tb):
        return False


def _compile_stmt(stmt: Any, extra_params: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    params: dict[str, Any] = {}
    if hasattr(stmt, "compile"):
        compiled = stmt.compile(dialect=postgresql.dialect())
        sql_text = str(compiled)
        if getattr(compiled, "params", None):
            params.update(compiled.params)
    else:
        sql_text = str(stmt)
    if extra_params:
        params.update(extra_params)
    return sql_text, params


def _coerce_uuid(value: Any) -> UUID | None:
    if isinstance(value, UUID):
        return value
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            return None
    return None


def _extract_param(params: dict[str, Any], *prefixes: str) -> Any:
    for prefix in prefixes:
        if prefix in params:
            return params[prefix]
    for key, val in params.items():
        lowered = key.lower()
        for prefix in prefixes:
            if lowered == prefix or lowered.startswith(f"{prefix}_"):
                return val
    return None


class FakeAsyncSession:
    """In-memory SQLAlchemy-compatible AsyncSession for Phase 3 Layer 2 spec tests."""

    def __init__(
        self,
        *,
        credentials: list[UserDriveCredential] | None = None,
        batches: list[DubBatch] | None = None,
        tasks: list[DubTask] | None = None,
        chunks: list[DubTaskChunk] | None = None,
    ) -> None:
        self.credentials: list[UserDriveCredential] = list(credentials or [])
        self.batches: list[DubBatch] = list(batches or [])
        self.tasks: list[DubTask] = list(tasks or [])
        self.chunks: list[DubTaskChunk] = list(chunks or [])
        self.executed_sql: list[str] = []
        self.notifications: list[tuple[str, str]] = []
        self.committed = 0
        self.rolled_back = 0
        for group in (self.credentials, self.batches, self.tasks, self.chunks):
            for obj in group:
                self._apply_defaults(obj)

    def begin(self) -> _NoopAsyncTx:
        return _NoopAsyncTx()

    async def __aenter__(self) -> "FakeAsyncSession":
        return self

    async def __aexit__(self, _exc_type, _exc, _tb) -> bool:
        return False

    @staticmethod
    def _apply_column_defaults(obj: Any) -> None:
        """Fill NOT NULL columns that a real INSERT would populate via their ORM default.

        Mirrors what Postgres returns for rows created through the ORM, so objects
        built directly in tests carry e.g. ``target_market_ids=[]`` instead of None.
        """
        table = getattr(obj, "__table__", None)
        if table is None:
            return
        for col in table.columns:
            default = col.default
            if default is None or col.nullable or not getattr(default, "is_scalar", False) and not getattr(default, "is_callable", False):
                continue
            if getattr(obj, col.key, None) is not None:
                continue
            value = default.arg(None) if default.is_callable else default.arg
            setattr(obj, col.key, value)

    def _apply_defaults(self, obj: Any) -> None:
        now = datetime.now(timezone.utc)
        self._apply_column_defaults(obj)
        if isinstance(obj, UserDriveCredential):
            if not getattr(obj, "status", None):
                obj.status = "active"
            if not getattr(obj, "connected_at", None):
                obj.connected_at = now
            if not getattr(obj, "updated_at", None):
                obj.updated_at = now
        elif isinstance(obj, DubBatch):
            if not getattr(obj, "id", None):
                obj.id = uuid4()
            if not getattr(obj, "status", None):
                obj.status = "queued"
            if not getattr(obj, "created_at", None):
                obj.created_at = now
            if not getattr(obj, "updated_at", None):
                obj.updated_at = now
        elif isinstance(obj, DubTask):
            if not getattr(obj, "id", None):
                obj.id = uuid4()
            if not getattr(obj, "status", None):
                obj.status = "queued"
            if getattr(obj, "progress_pct", None) is None:
                obj.progress_pct = 0
            if getattr(obj, "attempts", None) is None:
                obj.attempts = 0
            if getattr(obj, "max_attempts", None) is None:
                obj.max_attempts = 3
            if getattr(obj, "visibility_timeout_sec", None) is None:
                obj.visibility_timeout_sec = 90
            if getattr(obj, "create_video_subfolder", None) is None:
                obj.create_video_subfolder = True
            if not getattr(obj, "next_run_at", None):
                obj.next_run_at = now
            if not getattr(obj, "created_at", None):
                obj.created_at = now
            if not getattr(obj, "updated_at", None):
                obj.updated_at = now
        elif isinstance(obj, DubTaskChunk):
            if not getattr(obj, "id", None):
                obj.id = uuid4()
            if not getattr(obj, "status", None):
                obj.status = "pending"
            if not getattr(obj, "updated_at", None):
                obj.updated_at = now

    def add(self, obj: Any) -> None:
        self._apply_defaults(obj)
        if isinstance(obj, UserDriveCredential):
            self.credentials = [c for c in self.credentials if c.user_id != obj.user_id]
            self.credentials.append(obj)
        elif isinstance(obj, DubBatch):
            self.batches = [b for b in self.batches if b.id != obj.id]
            self.batches.append(obj)
        elif isinstance(obj, DubTask):
            self.tasks = [t for t in self.tasks if t.id != obj.id]
            self.tasks.append(obj)
        elif isinstance(obj, DubTaskChunk):
            self.chunks = [
                ch
                for ch in self.chunks
                if not (ch.task_id == obj.task_id and ch.chunk_index == obj.chunk_index)
            ]
            self.chunks.append(obj)

    def add_all(self, objs: list[Any]) -> None:
        for obj in objs:
            self.add(obj)

    async def delete(self, obj: Any) -> None:
        if isinstance(obj, UserDriveCredential):
            self.credentials = [c for c in self.credentials if c.user_id != obj.user_id]
        elif isinstance(obj, DubBatch):
            self.batches = [b for b in self.batches if b.id != obj.id]
            self.tasks = [t for t in self.tasks if t.batch_id != obj.id]
        elif isinstance(obj, DubTask):
            self.tasks = [t for t in self.tasks if t.id != obj.id]
            self.chunks = [ch for ch in self.chunks if ch.task_id != obj.id]
        elif isinstance(obj, DubTaskChunk):
            self.chunks = [ch for ch in self.chunks if ch.id != obj.id]

    async def flush(self) -> None:
        for group in (self.credentials, self.batches, self.tasks, self.chunks):
            for obj in group:
                self._apply_defaults(obj)

    async def refresh(self, obj: Any) -> None:
        self._apply_defaults(obj)

    async def commit(self) -> None:
        self.committed += 1

    async def rollback(self) -> None:
        self.rolled_back += 1

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> FakeResult:
        sql_text, bound = _compile_stmt(stmt, params)
        self.executed_sql.append(sql_text)
        sql_lower = sql_text.lower()

        if "pg_notify" in sql_lower:
            channel = str(_extract_param(bound, "channel", "param_1") or "dub_task_progress")
            payload = str(_extract_param(bound, "payload", "param_2") or "")
            self.notifications.append((channel, payload))
            return FakeResult(rows=[None], rowcount=1)

        if sql_lower.lstrip().startswith("insert into public.user_drive_credentials"):
            uid = _coerce_uuid(_extract_param(bound, "user_id"))
            cred = UserDriveCredential(
                user_id=uid,
                google_email=str(_extract_param(bound, "google_email") or ""),
                encrypted_refresh_token=str(_extract_param(bound, "encrypted_refresh_token") or ""),
                scope=str(_extract_param(bound, "scope") or ""),
                status=str(_extract_param(bound, "status") or "active"),
            )
            self.add(cred)
            return FakeResult(rows=[cred], rowcount=1)

        if "public.user_drive_credentials" in sql_lower:
            return self._handle_credentials(sql_lower, bound)

        if "public.dub_task_chunks" in sql_lower:
            return self._handle_chunks(sql_lower, bound)

        if "public.dub_tasks" in sql_lower:
            return self._handle_tasks(sql_lower, bound)

        if "public.dub_batches" in sql_lower:
            return self._handle_batches(sql_lower, bound)

        return FakeResult(rows=[], rowcount=0)

    def _handle_credentials(self, sql_lower: str, bound: dict[str, Any]) -> FakeResult:
        uid = _coerce_uuid(_extract_param(bound, "user_id"))
        matches = [c for c in self.credentials if uid is None or c.user_id == uid]
        if sql_lower.lstrip().startswith("delete"):
            before = len(self.credentials)
            self.credentials = [c for c in self.credentials if c not in matches]
            return FakeResult(rowcount=before - len(self.credentials))
        if sql_lower.lstrip().startswith("update"):
            new_status = _extract_param(bound, "status")
            for cred in matches:
                if new_status is not None:
                    cred.status = str(new_status)
                cred.updated_at = datetime.now(timezone.utc)
            return FakeResult(rows=matches, rowcount=len(matches))
        return FakeResult(rows=matches)

    def _handle_batches(self, sql_lower: str, bound: dict[str, Any]) -> FakeResult:
        where_parts = re.split(r"\bwhere\b", sql_lower, maxsplit=1)
        where_part = where_parts[1] if len(where_parts) > 1 else ""
        batch_id = _coerce_uuid(_extract_param(bound, "id", "batch_id"))
        user_id = _coerce_uuid(_extract_param(bound, "user_id"))
        matches = list(self.batches)
        if batch_id is not None and "dub_batches.id" in where_part:
            matches = [b for b in matches if b.id == batch_id]
        if user_id is not None and "dub_batches.user_id" in where_part:
            matches = [b for b in matches if b.user_id == user_id]
        if sql_lower.lstrip().startswith("update"):
            new_status = _extract_param(bound, "status")
            for batch in matches:
                if new_status is not None:
                    batch.status = str(new_status)
                batch.updated_at = datetime.now(timezone.utc)
            return FakeResult(rows=matches, rowcount=len(matches))
        if "dub_batches.status" in where_part:
            status_val = _extract_param(bound, "status")
            if status_val is not None:
                matches = [b for b in matches if b.status == str(status_val)]
        matches.sort(key=lambda b: b.created_at, reverse=True)
        offset_val = 0
        offset_match = re.search(r"\boffset\s+%\(([^)]+)\)s", sql_lower)
        if offset_match:
            raw_offset = bound.get(offset_match.group(1))
            if raw_offset is not None:
                offset_val = max(0, int(raw_offset))
        else:
            offset_lit = re.search(r"\boffset\s+(\d+)\b", sql_lower)
            if offset_lit:
                offset_val = max(0, int(offset_lit.group(1)))

        limit_val: int | None = None
        limit_match = re.search(r"\blimit\s+%\(([^)]+)\)s", sql_lower)
        if limit_match:
            raw_limit = bound.get(limit_match.group(1))
            if raw_limit is not None:
                limit_val = max(0, int(raw_limit))
        else:
            limit_lit = re.search(r"\blimit\s+(\d+)\b", sql_lower)
            if limit_lit:
                limit_val = max(0, int(limit_lit.group(1)))

        if limit_val is not None:
            matches = matches[offset_val : offset_val + limit_val]
        elif offset_val > 0:
            matches = matches[offset_val:]
        return FakeResult(rows=matches)

    def _handle_chunks(self, sql_lower: str, bound: dict[str, Any]) -> FakeResult:
        task_id = _coerce_uuid(_extract_param(bound, "task_id"))
        matches = [ch for ch in self.chunks if task_id is None or ch.task_id == task_id]
        if sql_lower.lstrip().startswith("delete"):
            before = len(self.chunks)
            self.chunks = [ch for ch in self.chunks if ch not in matches]
            return FakeResult(rowcount=before - len(self.chunks))
        matches.sort(key=lambda ch: ch.chunk_index)
        return FakeResult(rows=matches)

    def _handle_tasks(self, sql_lower: str, bound: dict[str, Any]) -> FakeResult:
        now = datetime.now(timezone.utc)
        where_parts = re.split(r"\bwhere\b", sql_lower, maxsplit=1)
        where_part = where_parts[1] if len(where_parts) > 1 else ""

        if sql_lower.lstrip().startswith("select"):
            matches = list(self.tasks)
            if "skip locked" in sql_lower:
                excluded_source = None
                if "source_type !=" in where_part or "source_type <>" in where_part:
                    excluded_source = _extract_param(bound, "source_type")
                matches = [
                    t
                    for t in matches
                    if t.status == "queued"
                    and (t.next_run_at is None or t.next_run_at <= now)
                    and (excluded_source is None or t.source_type != str(excluded_source))
                ]
                matches.sort(key=lambda t: (t.next_run_at or now, t.created_at))
                return FakeResult(rows=matches[:1])

            if "locked_at" in where_part and ("make_interval" in where_part or "visibility_timeout" in where_part or "interval" in where_part):
                expired = []
                for t in matches:
                    if t.status in {"downloading", "extracting", "transcribing", "uploading_output"} and t.locked_at is not None:
                        timeout_sec = t.visibility_timeout_sec or 90
                        if t.locked_at + timedelta(seconds=timeout_sec) < now:
                            expired.append(t)
                return FakeResult(rows=expired)

            if "tus_upload_id" in where_part:
                upload_id = _extract_param(bound, "tus_upload_id", "upload_id")
                if upload_id is not None:
                    matches = [t for t in matches if t.tus_upload_id == str(upload_id)]

            if "dub_tasks.id" in where_part or " id =" in where_part:
                task_id = _coerce_uuid(_extract_param(bound, "id", "task_id"))
                if task_id is not None:
                    matches = [t for t in matches if t.id == task_id]

            if "batch_id" in where_part:
                batch_ids = [
                    _coerce_uuid(v)
                    for k, v in bound.items()
                    if "batch_id" in k.lower() and _coerce_uuid(v) is not None
                ]
                if len(batch_ids) == 1:
                    matches = [t for t in matches if t.batch_id == batch_ids[0]]
                elif len(batch_ids) > 1:
                    matches = [t for t in matches if t.batch_id in set(batch_ids)]

            if "user_id" in where_part:
                user_id = _coerce_uuid(_extract_param(bound, "user_id"))
                if user_id is not None:
                    matches = [t for t in matches if t.user_id == user_id]

            if "dub_tasks.status" in where_part or " status =" in where_part:
                status_val = _extract_param(bound, "status")
                if isinstance(status_val, str):
                    matches = [t for t in matches if t.status == status_val]

            return FakeResult(rows=matches)

        if sql_lower.lstrip().startswith("update"):
            matches = list(self.tasks)
            if "dub_tasks.id" in where_part or " id =" in where_part:
                task_id = _coerce_uuid(_extract_param(bound, "id", "task_id"))
                if task_id is not None:
                    matches = [t for t in matches if t.id == task_id]

            if "locked_by" in where_part:
                worker_id = _coerce_uuid(_extract_param(bound, "locked_by", "worker_id"))
                if worker_id is not None:
                    matches = [t for t in matches if t.locked_by == worker_id]

            if "attempts" in where_part:
                expected_attempts = _extract_param(bound, "attempts")
                if isinstance(expected_attempts, int):
                    matches = [t for t in matches if t.attempts == expected_attempts]

            if "user_id" in where_part:
                user_id = _coerce_uuid(_extract_param(bound, "user_id"))
                if user_id is not None:
                    matches = [t for t in matches if t.user_id == user_id]

            if "batch_id" in where_part:
                batch_id = _coerce_uuid(_extract_param(bound, "batch_id"))
                if batch_id is not None:
                    matches = [t for t in matches if t.batch_id == batch_id]

            set_part = sql_lower.split(" where ", 1)[0]
            for task in matches:
                if "status" in set_part:
                    status_val = bound.get("status")
                    if isinstance(status_val, str):
                        task.status = status_val
                if "progress_pct" in set_part and "progress_pct" in bound:
                    task.progress_pct = int(bound["progress_pct"])
                if "locked_at" in set_part:
                    task.locked_at = bound.get("locked_at", now)
                if "output_srt_drive_file_id" in set_part and "output_srt_drive_file_id" in bound:
                    task.output_srt_drive_file_id = bound["output_srt_drive_file_id"]
                if "output_drive_web_link" in set_part and "output_drive_web_link" in bound:
                    task.output_drive_web_link = bound["output_drive_web_link"]
                task.updated_at = now

            return FakeResult(rows=matches, rowcount=len(matches))

        return FakeResult(rows=[], rowcount=0)


def use_legacy_postgres_state_mode(monkeypatch: Any) -> None:
    """Run the app in `LOCAL_STATE_MODE=postgres` (single shared Postgres DB).

    The Phase 3 suites model the Postgres deployment (pg_notify, SKIP LOCKED, one DB for
    cloud + local state). Since the local SQLite WAL store became the default, local
    sessions (`get_local_db` / `LocalAsyncSessionLocal`) only resolve to the patched
    `database.AsyncSessionLocal` / `get_db` in this legacy mode.

    Also disables the best-effort Supabase `job_runs` tracker, which otherwise opens a
    real `database.AsyncSessionLocal` connection (slow connect timeouts per task) in tests
    that do not patch it.
    """
    from backend.app.core import config as config_module
    from backend.app.modules.pipeline import job_tracker

    async def _skip_job_run_milestone(**_kwargs: Any) -> bool:
        return False

    monkeypatch.setattr(config_module.settings, "LOCAL_STATE_MODE", "postgres")
    monkeypatch.setattr(job_tracker, "record_job_run_milestone", _skip_job_run_milestone)
