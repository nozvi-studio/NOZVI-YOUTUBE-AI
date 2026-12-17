import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from backend.app.modules.narration import router as narration_ep
from backend.app.modules.render import router as render_ep
from backend.app.modules.pipeline import srt_router as transvoice_ep
from backend.app.modules.pipeline import batch_state
from backend.app.modules.narration import narration as narration_svc
from backend.app.modules.translation import srt_translator


class _FakeResult:
    def __init__(self, rows=None, single=None):
        self._rows = list(rows or [])
        self._single = single

    def scalar_one_or_none(self):
        return self._single

    def scalars(self):
        rows = self._rows

        class _S:
            def all(self):
                return rows

        return _S()


def test_cancel_task_translation_resets_active_markets_and_is_idempotent(monkeypatch):
    user_id = uuid4()
    task_id = uuid4()
    m1, m2 = uuid4(), uuid4()
    now = datetime.now(timezone.utc)

    task = SimpleNamespace(
        id=task_id,
        batch_id=uuid4(),
        user_id=user_id,
        file_name="demo.mp4",
        file_size=1024,
        duration=12.0,
        source_type="upload",
        source_drive_file_id=None,
        target_output_folder_id="demo",
        resolved_output_folder_id="demo",
        output_srt_drive_id=None,
        output_srt_link=None,
        pipeline_steps=["srt", "translate"],
        target_market_id=m1,
        target_market_ids=[str(m1), str(m2)],
        translate_status="translating",
        translate_progress_pct=40,
        translated_srt_path=None,
        translate_error_message=None,
        market_translations={
            str(m1): {"status": "translating", "progressPct": 40, "errorMessage": None},
            str(m2): {"status": "completed", "progressPct": 100, "translatedSrtPath": "x.srt"},
        },
        status="completed",
        progress_pct=100,
        error_message=None,
        create_video_subfolder=True,
        attempts=1,
        max_attempts=3,
        created_at=now,
        updated_at=now,
    )

    db = MagicMock()
    db.execute = AsyncMock(return_value=_FakeResult(single=task))
    db.commit = AsyncMock()
    profile = SimpleNamespace(id=user_id, role="member")

    paused_calls = []
    monkeypatch.setattr(
        srt_translator,
        "request_pause_translation",
        lambda tid, mid=None: paused_calls.append((tid, mid)),
    )
    emit_mock = AsyncMock()
    monkeypatch.setattr(batch_state, "emit_task_update", emit_mock)

    res1 = asyncio.run(
        transvoice_ep.cancel_task_translation(
            task_id=task_id,
            payload=None,
            current_profile=profile,
            db=db,
        )
    )
    assert paused_calls == [(task_id, None)]
    assert task.market_translations[str(m1)]["status"] == "idle"
    assert task.market_translations[str(m2)]["status"] == "completed"
    assert task.translate_status == "idle"
    assert res1.id == task_id
    assert emit_mock.await_count == 1
    assert db.commit.await_count == 1

    # Second call is idempotent and does not raise or re-commit unnecessarily
    res2 = asyncio.run(
        transvoice_ep.cancel_task_translation(
            task_id=task_id,
            payload=None,
            current_profile=profile,
            db=db,
        )
    )
    assert res2.id == task_id
    assert db.commit.await_count == 1


def test_cancel_task_narration_fences_version_and_preserves_reviewed_draft(monkeypatch):
    user_id = uuid4()
    task_id = uuid4()
    m1, m2 = uuid4(), uuid4()

    task = SimpleNamespace(id=task_id, user_id=user_id)
    row_running = SimpleNamespace(
        task_id=task_id,
        market_id=m1,
        state="running",
        version=3,
        locked_by=uuid4(),
        locked_at=datetime.now(timezone.utc),
        message=None,
        draft={"lines": [{"id": 1, "text": "hello"}], "progress": {"completed": 1, "total": 5}, "provider": "omnivoice"},
    )
    row_preparing_empty = SimpleNamespace(
        task_id=task_id,
        market_id=m2,
        state="preparing",
        version=1,
        locked_by=uuid4(),
        locked_at=datetime.now(timezone.utc),
        message=None,
        draft={},
    )

    db = MagicMock()
    db.get = AsyncMock(return_value=task)
    db.execute = AsyncMock(return_value=_FakeResult(rows=[row_running, row_preparing_empty]))
    db.delete = AsyncMock()
    db.commit = AsyncMock()
    profile = SimpleNamespace(id=user_id, role="member")

    emit_mock = AsyncMock()
    monkeypatch.setattr(narration_svc, "_safe_emit_narration_update", emit_mock)

    out = asyncio.run(
        narration_ep.cancel_task_narration(
            task_id=task_id,
            market_id=None,
            profile=profile,
            db=db,
        )
    )
    assert out == {"cancelled": 2, "taskId": str(task_id)}
    assert row_running.state == "review"
    assert row_running.version == 4
    assert row_running.locked_by is None
    assert db.delete.await_count == 1
    assert emit_mock.await_count == 2
    assert db.commit.await_count == 1

    # Idempotent when nothing is active
    db.execute = AsyncMock(return_value=_FakeResult(rows=[row_running]))
    out2 = asyncio.run(
        narration_ep.cancel_task_narration(
            task_id=task_id,
            market_id=None,
            profile=profile,
            db=db,
        )
    )
    assert out2 == {"cancelled": 0, "taskId": str(task_id)}
    assert db.commit.await_count == 1


def test_cancel_render_jobs_deletes_active_jobs_and_is_idempotent(monkeypatch):
    user_id = uuid4()
    task_id = uuid4()
    m1 = uuid4()

    task = SimpleNamespace(id=task_id, user_id=user_id)
    active_job = SimpleNamespace(
        task_id=task_id,
        market_id=m1,
        state="separating",
    )

    db = MagicMock()
    db.get = AsyncMock(return_value=task)
    db.execute = AsyncMock(return_value=_FakeResult(rows=[active_job]))
    db.delete = AsyncMock()
    db.commit = AsyncMock()
    profile = SimpleNamespace(id=user_id, role="member")

    emit_mock = AsyncMock()
    monkeypatch.setattr(batch_state, "emit_render_update", emit_mock)

    out = asyncio.run(
        render_ep.cancel_render_jobs(
            task_id=task_id,
            market_id=None,
            profile=profile,
            db=db,
        )
    )
    assert out == {"cancelled": 1, "taskId": str(task_id)}
    assert db.delete.await_count == 1
    assert emit_mock.await_count == 1
    assert db.commit.await_count == 1

    # Idempotent when no active jobs remain
    db.execute = AsyncMock(return_value=_FakeResult(rows=[]))
    out2 = asyncio.run(
        render_ep.cancel_render_jobs(
            task_id=task_id,
            market_id=None,
            profile=profile,
            db=db,
        )
    )
    assert out2 == {"cancelled": 0, "taskId": str(task_id)}
    assert db.commit.await_count == 1


def test_build_task_srt_compare_returns_assigned_markets_and_parallel_map(tmp_path):
    user_id = uuid4()
    task_id = uuid4()
    m_vi = SimpleNamespace(
        id=uuid4(),
        user_id=user_id,
        code="VI",
        name="Việt Nam",
        target_language="Vietnamese",
        chars_per_second=16.0,
    )
    m_th = SimpleNamespace(
        id=uuid4(),
        user_id=user_id,
        code="TH",
        name="Thái Lan",
        target_language="Thai",
        chars_per_second=12.0,
    )
    m_es = SimpleNamespace(
        id=uuid4(),
        user_id=user_id,
        code="ES",
        name="Tây Ban Nha",
        target_language="Spanish",
        chars_per_second=16.0,
    )

    video_dir = tmp_path / "demo"
    video_dir.mkdir(parents=True)
    (video_dir / "demo.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nHello world\n",
        encoding="utf-8",
    )
    (video_dir / "demo.VI.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nXin chào thế giới\n",
        encoding="utf-8",
    )
    (video_dir / "demo.TH.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nสวัสดีชาวโลก\n",
        encoding="utf-8",
    )

    task = SimpleNamespace(
        id=task_id,
        user_id=user_id,
        file_name="demo.mp4",
        status="completed",
        resolved_output_folder_id="demo",
        target_output_folder_id="demo",
        translated_srt_path=str(video_dir / "demo.VI.srt"),
        translate_status="translating",
        translate_progress_pct=70,
        translate_error_message=None,
        target_market_id=m_vi.id,
        target_market_ids=[str(m_vi.id), str(m_th.id), str(m_es.id)],
        market_translations={
            str(m_vi.id): {"status": "completed", "progressPct": 100},
            str(m_th.id): {"status": "completed", "progressPct": 100},
            str(m_es.id): {"status": "translating", "progressPct": 35},
        },
    )

    db = MagicMock()
    db.execute = AsyncMock(return_value=_FakeResult(rows=[m_vi, m_th, m_es]))

    # 1) Parallel mode includes all 3 assigned markets (including untranslated ES) + populated translations_by_market
    res = asyncio.run(
        srt_translator.build_task_srt_compare(
            task,
            db,
            data_dir=tmp_path,
            include_all_markets=True,
        )
    )
    codes = [item.market_code for item in res.available_translations]
    assert codes == ["VI", "TH", "ES"]
    es_item = next(i for i in res.available_translations if i.market_code == "ES")
    assert es_item.has_translated_srt is False
    assert es_item.translate_status == "translating"
    assert es_item.translate_progress_pct == 35

    assert len(res.cues) == 1
    cue_map = res.cues[0].translations_by_market
    assert set(cue_map.keys()) == {"VI", "TH"}
    assert cue_map["VI"].translated_text == "Xin chào thế giới"
    assert cue_map["TH"].translated_text == "สวัสดีชาวโลก"

    # 2) Switching tab to untranslated assigned market (ES) reflects ES metadata & status
    res_es = asyncio.run(
        srt_translator.build_task_srt_compare(
            task,
            db,
            data_dir=tmp_path,
            market_code="ES",
            include_all_markets=False,
        )
    )
    assert res_es.market_code == "ES"
    assert res_es.has_translated_srt is False
    assert res_es.translate_status == "translating"
    assert res_es.translate_progress_pct == 35
    assert res_es.cues[0].translated_text == ""
    assert res_es.cues[0].translations_by_market == {}
