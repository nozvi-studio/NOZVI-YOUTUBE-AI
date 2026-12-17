"""Backend contracts behind the FE catch-up: TTS QC report, SRT source engine, local data scan."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import text

from backend.app.modules.pipeline import batches_router as transvoice_endpoints
from backend.app.core import local_db
from backend.app.modules.pipeline import local_data_scanner
from backend.app.modules.narration import narration
from backend.app.modules.narration import narration_cache
from backend.app.modules.tts import tts_qc
from backend.app.worker.stages.srt_stage import resolve_srt_source_engine


def test_summarize_qc_outcome_classifies_ok_recovered_and_flagged():
    ok = tts_qc.QcReport(ok=True, high_band_ratio=0.2)
    silence = tts_qc.QcReport(ok=False, reason="internal_silence", max_internal_silence_ms=1300)
    drift = tts_qc.QcReport(ok=False, reason="voice_drift", speaker_similarity=0.31234)

    assert tts_qc.summarize_qc_outcome(ok)["status"] == "ok"

    recovered = tts_qc.summarize_qc_outcome(silence, retry=ok, used_retry=True, retried=True)
    assert recovered["status"] == "recovered"
    assert recovered["reason"] == "internal_silence"
    assert recovered["finalReason"] is None
    assert recovered["retried"] is True

    # Retry attempted but produced unusable audio: still flagged with the first failure.
    flagged = tts_qc.summarize_qc_outcome(silence, retry=None, used_retry=False, retried=True)
    assert flagged["status"] == "flagged"
    assert flagged["finalReason"] == "internal_silence"
    assert flagged["maxInternalSilenceMs"] == 1300
    assert flagged["retried"] is True

    # Retry kept (less shrill) but still failing a different check.
    still_bad = tts_qc.summarize_qc_outcome(silence, retry=drift, used_retry=True, retried=True)
    assert still_bad["status"] == "flagged"
    assert still_bad["finalReason"] == "voice_drift"
    assert still_bad["speakerSimilarity"] == 0.312


def test_qc_report_roundtrip_and_line_mapping(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(narration_cache, "cue_cache_dir", lambda task, market: tmp_path)
    task, market = SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())

    records = [
        {"status": "ok", "reason": None, "start": 0, "end": 900},
        {"status": "recovered", "reason": "shrill", "start": 1000, "end": 1500},
        # Two split parts of the same review line: the flagged one must win.
        {"status": "flagged", "reason": "pitch_mismatch", "start": 1500, "end": 2000},
    ]
    narration_cache._write_qc_report(task, market, records, checked=3)
    report = narration.load_qc_report(task, market)
    assert report is not None
    assert report["checked"] == 3
    assert report["recovered"] == 1
    assert report["flagged"] == 1
    assert all(c["status"] != "ok" for c in report["cues"])

    lines = [
        {"start": 0, "end": 900, "text": "a"},
        {"start": 1000, "end": 2000, "text": "b"},
        {"start": 2000, "end": 2600, "text": "c"},
    ]
    mapped, summary = narration.attach_qc_to_lines(lines, report)
    assert summary == {"checked": 3, "recovered": 1, "flagged": 1}
    assert "qc" not in mapped[0]
    assert mapped[1]["qc"]["status"] == "flagged"
    assert "start" not in mapped[1]["qc"]
    assert "qc" not in mapped[2]
    # Input lines are not mutated (draft stored in DB must stay free of QC data).
    assert "qc" not in lines[1]

    narration_cache._clear_qc_report(task, market)
    assert narration.load_qc_report(task, market) is None
    assert narration.attach_qc_to_lines(lines, None) == (lines, None)


def test_resolve_srt_source_engine_reports_actual_engine():
    kw = dict(used_ocr_only=False, hybrid_merged=False, ocr_fell_back_to_asr=False)
    assert resolve_srt_source_engine("faster_whisper", **kw) == "faster_whisper"
    assert resolve_srt_source_engine("groq", **kw) == "groq"
    assert resolve_srt_source_engine("hardsub_ocr", **{**kw, "used_ocr_only": True}) == "hardsub_ocr"
    assert (
        resolve_srt_source_engine("hardsub_ocr", **{**kw, "ocr_fell_back_to_asr": True})
        == "ocr_fallback_asr"
    )
    assert resolve_srt_source_engine("hybrid_ocr", **{**kw, "hybrid_merged": True}) == "hybrid_ocr"
    assert resolve_srt_source_engine("hybrid_ocr", **kw) == "ocr_fallback_asr"


def test_init_sqlite_schema_adds_srt_source_engine_to_existing_db(tmp_path: Path):
    async def _run() -> set[str]:
        engine = local_db.create_sqlite_local_engine(tmp_path / "local.db")
        try:
            await local_db.init_sqlite_schema(engine)
            async with engine.begin() as conn:
                await conn.execute(text("ALTER TABLE dub_tasks DROP COLUMN srt_source_engine"))
            # Second init simulates starting the new code against a DB created by an older build.
            await local_db.init_sqlite_schema(engine)
            await local_db.init_sqlite_schema(engine)
            async with engine.begin() as conn:
                rows = (await conn.execute(text("PRAGMA table_info(dub_tasks)"))).fetchall()
            return {row[1] for row in rows}
        finally:
            await engine.dispose()

    assert "srt_source_engine" in asyncio.run(_run())


def test_scan_local_data_endpoint_summarizes_folders_without_paths(tmp_path: Path, monkeypatch):
    older = local_data_scanner.LocalVideoFolder(
        folder_name="old",
        folder_path=tmp_path / "old",
        source_video=None,
        file_name="old.mp4",
        file_size=1,
        original_srt=tmp_path / "old" / "old.srt",
        mtime=100.0,
    )
    newer = local_data_scanner.LocalVideoFolder(
        folder_name="new",
        folder_path=tmp_path / "new",
        source_video=tmp_path / "new" / "new.mp4",
        file_name="new.mp4",
        file_size=2048,
        original_srt=None,
        translated_srts={"VN": tmp_path / "x", "EN": tmp_path / "y"},
        narration_mp3s={"VN": tmp_path / "z"},
        rendered_mp4s={"VN": tmp_path / "w"},
        mtime=200.0,
    )
    calls: list[dict] = []

    async def _fake_reconcile(user_id, **kwargs):
        calls.append({"user_id": user_id, **kwargs})
        return {"old": older, "new": newer}

    monkeypatch.setattr(local_data_scanner, "reconcile_local_data_for_user", _fake_reconcile)
    profile = SimpleNamespace(id=uuid4())
    resp = asyncio.run(transvoice_endpoints.scan_local_data(current_profile=profile))

    assert calls == [{"user_id": profile.id, "force": True}]
    assert resp.total_folders == 2
    assert [f.folder_name for f in resp.folders] == ["new", "old"]
    first = resp.folders[0]
    assert first.has_source_video is True
    assert first.has_original_srt is False
    assert first.translated_markets == ["EN", "VN"]
    assert first.narration_markets == ["VN"]
    assert first.rendered_markets == ["VN"]
    dumped = resp.model_dump(by_alias=True, mode="json")
    assert set(dumped) == {"scannedAt", "totalFolders", "folders"}
    assert str(tmp_path) not in str(dumped)
