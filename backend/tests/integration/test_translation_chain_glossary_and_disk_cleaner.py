"""Backend coverage for multi-provider translation, glossary injection, fonts and the disk cleaner."""

import json
import os
from pathlib import Path
import time
import uuid
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio

from backend.app.core.config import settings
from backend.app.schemas.market import (
    CreateGlossaryTermRequest,
    UpdateMarketGlobalConfigRequest,
)
from backend.app.modules.storage import disk_cleaner
from backend.app.modules.translation import glossary_service
from backend.app.modules.render import render_fonts
from backend.app.modules.translation import srt_translator
from backend.app.modules.translation import translation_providers as tp
from backend.app.shared.srt_utils import SrtCue


# ---------------------------------------------------------------------------
# Provider chain
# ---------------------------------------------------------------------------


def _cfg(name: str, key: str = "k", model: str | None = None) -> tp.TranslationProviderConfig:
    return tp.TranslationProviderConfig(
        name=name,
        api_key=key,
        model=model or f"{name}-model",
        input_cost_per_mtok=1.0,
        output_cost_per_mtok=2.0,
    )


def test_parse_provider_chain_normalizes_and_dedupes():
    assert tp.parse_provider_chain("Gemini, openai,unknown,gemini") == ["gemini", "openai"]
    assert tp.parse_provider_chain(["anthropic", "ANTHROPIC"]) == ["anthropic"]
    assert tp.parse_provider_chain(None) == []


@pytest.mark.asyncio
async def test_chain_falls_back_and_disables_failed_provider():
    calls: list[str] = []

    async def failing(client, **kwargs):
        calls.append("anthropic")
        raise RuntimeError("overloaded")

    async def openai_ok(client, **kwargs):
        calls.append("openai")
        return [{"index": 1, "text": "xin chao"}], 1000, 500, 0, 200

    chain = tp.TranslationProviderChain(
        providers=[_cfg("anthropic"), _cfg("openai"), _cfg("gemini", key="")],
        callers={"anthropic": failing, "openai": openai_ok},
    )
    assert [p.name for p in chain.usable_providers] == ["anthropic", "openai"]

    async with httpx.AsyncClient() as client:
        first = await chain.call(client, system_prompt="s", user_payload="u")
        second = await chain.call(client, system_prompt="s", user_payload="u")

    assert first[0] == [{"index": 1, "text": "xin chao"}]
    assert second[0] == first[0]
    # The failed provider is tried once, then skipped for the rest of the job.
    assert calls == ["anthropic", "openai", "openai"]
    usage = chain.usage_breakdown()
    assert [u.provider for u in usage] == ["openai"]
    assert usage[0].calls == 2 and usage[0].input_tokens == 2000 and usage[0].output_tokens == 1000
    assert usage[0].cost_usd > 0
    assert chain.model_label == "openai-model"


@pytest.mark.asyncio
async def test_chain_raises_when_every_provider_fails():
    async def boom(client, **kwargs):
        raise RuntimeError("down")

    chain = tp.TranslationProviderChain(
        providers=[_cfg("anthropic"), _cfg("openai")],
        callers={"anthropic": boom, "openai": boom},
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(tp.TranslationProviderError) as exc:
            await chain.call(client, system_prompt="s", user_payload="u")
    assert "Anthropic" in str(exc.value) or "anthropic" in str(exc.value)


@pytest.mark.asyncio
async def test_openai_call_forces_named_function_and_parses_arguments():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "type": "function",
                                    "function": {
                                        "name": tp.TOOL_NAME,
                                        "arguments": json.dumps({"items": [{"index": 3, "text": "hola"}]}),
                                    },
                                }
                            ]
                        }
                    }
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 30,
                    "prompt_tokens_details": {"cached_tokens": 20},
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        items, in_tok, out_tok, cw, cr = await tp.call_openai_chat(
            client, api_key="sk-test", model_name="gpt-x", system_prompt="sys", user_payload="u"
        )
    assert items == [{"index": 3, "text": "hola"}]
    assert (in_tok, out_tok, cw, cr) == (100, 30, 0, 20)
    assert seen["url"] == tp.OPENAI_CHAT_COMPLETIONS_URL
    assert seen["auth"] == "Bearer sk-test"
    assert seen["body"]["tool_choice"] == {"type": "function", "function": {"name": tp.TOOL_NAME}}
    assert seen["body"]["messages"][0] == {"role": "system", "content": "sys"}


@pytest.mark.asyncio
async def test_gemini_call_uses_mode_any_and_parses_function_call():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-goog-api-key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"functionCall": {"name": tp.TOOL_NAME, "args": {"items": [{"index": 1, "text": "ok"}]}}}
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 7, "thoughtsTokenCount": 3},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        items, in_tok, out_tok, _cw, _cr = await tp.call_gemini_generate(
            client, api_key="g-key", model_name="gemini-x", system_prompt="sys", user_payload="u"
        )
    assert items == [{"index": 1, "text": "ok"}]
    assert (in_tok, out_tok) == (50, 10)
    assert seen["url"].endswith("/models/gemini-x:generateContent")
    assert seen["key"] == "g-key"
    cfg = seen["body"]["toolConfig"]["functionCallingConfig"]
    assert cfg == {"mode": "ANY", "allowedFunctionNames": [tp.TOOL_NAME]}
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "sys"


@pytest.mark.asyncio
async def test_translate_uses_injected_chain_and_reports_provider_usage(tmp_path):
    async def gemini_fake(client, *, user_payload, **kwargs):
        payload = json.loads(user_payload[user_payload.index("["):])
        items = [{"index": c["index"], "text": f"T{c['index']}"} for c in payload]
        return items, 100, 40, 0, 0

    chain = srt_translator.build_translation_chain([_cfg("anthropic", key=""), _cfg("gemini")])
    chain.callers["gemini"] = gemini_fake
    cues = [SrtCue(index=i, start=f"00:00:0{i},000", end=f"00:00:0{i},900", text=f"line {i}") for i in (1, 2)]
    result = await srt_translator.translate_srt_cues_with_claude(
        cues,
        system_prompt="sys",
        chars_per_second=15.0,
        api_key="",
        model_name="unused",
        input_cost_per_mtok=0.0,
        output_cost_per_mtok=0.0,
        cache_dir=tmp_path / "cache",
        provider_chain=chain,
    )
    assert [c.text for c in result.cues] == ["T1", "T2"]
    assert [u.provider for u in result.provider_usage] == ["gemini"]
    assert result.model_name == "gemini-model"
    assert result.cost_usd == pytest.approx(sum(u.cost_usd for u in result.provider_usage))


@pytest.mark.asyncio
async def test_translate_without_any_key_keeps_anthropic_error():
    cues = [SrtCue(index=1, start="00:00:01,000", end="00:00:02,000", text="hi")]
    with pytest.raises(srt_translator.SrtTranslationError) as exc:
        await srt_translator.translate_srt_cues_with_claude(
            cues,
            system_prompt="sys",
            chars_per_second=15.0,
            api_key="",
            model_name="m",
            input_cost_per_mtok=0.0,
            output_cost_per_mtok=0.0,
        )
    assert "ANTHROPIC_API_KEY" in str(exc.value)


def test_resolve_provider_configs_uses_overrides(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_TRANSLATION_MODEL", "gpt-test")
    configs = tp.resolve_provider_configs(["openai", "gemini"], openai_api_key="o", gemini_api_key="")
    assert [(c.name, c.model, c.usable) for c in configs] == [
        ("openai", "gpt-test", True),
        ("gemini", settings.GEMINI_TRANSLATION_MODEL, False),
    ]


def test_global_config_request_rejects_duplicate_chain():
    ok = UpdateMarketGlobalConfigRequest.model_validate({"translationProviderChain": ["gemini", "anthropic"]})
    assert ok.translation_provider_chain == ["gemini", "anthropic"]
    with pytest.raises(ValueError):
        UpdateMarketGlobalConfigRequest.model_validate({"translationProviderChain": ["openai", "openai"]})
    with pytest.raises(ValueError):
        UpdateMarketGlobalConfigRequest.model_validate({"translationProviderChain": ["deepl"]})


# ---------------------------------------------------------------------------
# Glossary
# ---------------------------------------------------------------------------


def _term(source, target, *, market=None, active=True, case=False, note=""):
    return SimpleNamespace(
        source_term=source,
        target_term=target,
        market_id=market,
        is_active=active,
        case_sensitive=case,
        note=note,
    )


def test_glossary_selection_scope_boundaries_and_override():
    market = uuid.uuid4()
    other = uuid.uuid4()
    terms = [
        _term("Nozvi", "Nozvi Global"),
        _term("nozvi", "Nozvi KR", market=market),
        _term("cat", "meo"),
        _term("mana", "nang luong", note="game term"),
        _term("dragon", "rong", active=False),
        _term("boss", "trum", market=other),
        _term("魔法", "phep thuat"),
    ]
    text = "NOZVI presents: the catalog mana bar. 魔法少女 and the boss"
    selected = glossary_service.select_terms_for_prompt(terms, text, market_id=market, max_terms=50)
    by_source = {t.source_term.lower(): t.target_term for t in selected}
    assert by_source["nozvi"] == "Nozvi KR"  # market overrides global
    assert "cat" not in by_source  # word boundary: "catalog" is not "cat"
    assert by_source["mana"] == "nang luong"
    assert "dragon" not in by_source  # inactive
    assert "boss" not in by_source  # other market
    assert by_source["魔法"] == "phep thuat"  # CJK substring match

    block = glossary_service.render_glossary_block(selected)
    assert "BẢNG THUẬT NGỮ" in block and '"mana" => "nang luong" (ghi chú: game term)' in block

    capped = glossary_service.select_terms_for_prompt(terms, text, market_id=market, max_terms=1)
    assert len(capped) == 1
    assert glossary_service.select_terms_for_prompt(terms, text, market_id=market, max_terms=0) == []


def test_glossary_case_sensitive_term():
    terms = [_term("Apple", "Tao", case=True)]
    assert glossary_service.select_terms_for_prompt(terms, "an apple a day", market_id=None, max_terms=5) == []
    assert len(glossary_service.select_terms_for_prompt(terms, "Apple store", market_id=None, max_terms=5)) == 1


def test_glossary_request_normalizes_whitespace():
    req = CreateGlossaryTermRequest.model_validate({"sourceTerm": "  Mana   bar ", "targetTerm": "Thanh  mana"})
    assert req.source_term == "Mana bar" and req.target_term == "Thanh mana" and req.market_id is None
    with pytest.raises(ValueError):
        CreateGlossaryTermRequest.model_validate({"sourceTerm": "   ", "targetTerm": "x"})


# ---------------------------------------------------------------------------
# Fonts
# ---------------------------------------------------------------------------


def test_bundled_fonts_cover_every_market_family():
    coverage = render_fonts.describe_font_coverage()
    missing = [row["family"] for row in coverage if not row["installed"]]
    assert missing == []
    families = {row["family"] for row in coverage}
    for code in ("VN", "KR", "JP", "CN", "TW", "TH", "KH", "AR", "IN", "PH", "US"):
        font = render_fonts.resolve_font_for_market(code, "")
        assert font in families, (code, font)


# ---------------------------------------------------------------------------
# Disk cleaner
# ---------------------------------------------------------------------------


def _write(path: Path, size: int, age_hours: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0" * size)
    ts = time.time() - age_hours * 3600
    os.utime(path, (ts, ts))
    return path


def _age_dir(path: Path, age_hours: float) -> None:
    ts = time.time() - age_hours * 3600
    for root, dirs, files in os.walk(path):
        for name in dirs + files:
            os.utime(os.path.join(root, name), (ts, ts))
    os.utime(path, (ts, ts))


@pytest.fixture
def cleaner_env(tmp_path, monkeypatch):
    data = tmp_path / "data"
    ws = tmp_path / "ws"
    tmp = tmp_path / "tmp"
    for d in (data, ws, tmp):
        d.mkdir()
    monkeypatch.setattr(settings, "MEDIA_DATA_DIR", str(data))
    monkeypatch.setattr(settings, "MEDIA_WORKSPACE_DIR", str(ws))
    monkeypatch.setattr(settings, "DISK_CLEANER_RETENTION_HOURS", 72.0)
    monkeypatch.setattr(settings, "DISK_CLEANER_MAX_INTERMEDIATE_GB", 0.0)
    monkeypatch.setattr(disk_cleaner, "temp_root", lambda: tmp.resolve())

    task, market = uuid.uuid4(), uuid.uuid4()
    files = {
        "video": _write(data / "TT1" / "TT1.mp4", 100, 500),
        "srt": _write(data / "TT1" / "TT1.KR.srt", 10, 500),
        "export": _write(data / "TT1" / "TT1.KR.mp3", 10, 500),
        "stem": _write(data / "TT1" / "TT1.instrumental.m4a", 50, 500),
        "partial": _write(data / "TT1" / "TT1.KR.mp4.part", 7, 10),
        "dub": _write(data / ".narration" / str(task) / f"{market}.mp3", 20, 500),
        "cue_old": _write(data / ".narration" / str(task) / ".cache" / str(market) / "abc.flac", 30, 200),
        "cue_new": _write(data / ".narration" / str(task) / ".cache" / str(market) / "def.flac", 30, 0),
        "qc": _write(data / ".narration" / str(task) / ".cache" / str(market) / "qc_report.json", 5, 500),
        "tcache": _write(data / ".translation-cache" / str(task) / str(market) / "h" / "batch_0.json", 40, 100),
        "seg": _write(ws / "tasks" / str(task) / "segments" / "seg_000.wav", 60, 100),
        "upload": _write(ws / "uploads" / f"{task}.mp4", 70, 100),
    }
    preview = tmp / "nozvi_preview_x"
    _write(preview / "out.mp4", 9, 100)
    _age_dir(preview, 100)
    _age_dir(data / ".translation-cache" / str(task), 100)
    _age_dir(ws / "tasks" / str(task), 100)
    files["preview"] = preview
    return SimpleNamespace(data=data, ws=ws, tmp=tmp, files=files, task=task, market=market)


def test_disk_cleaner_dry_run_and_trash_restore(cleaner_env):
    f = cleaner_env.files
    report = disk_cleaner.storage_report()
    cats = {c["id"]: c for c in report["categories"]}
    assert cats["tts_cue_cache"]["bytes"] == 60  # qc_report.json is not counted
    assert cats["separation_stems"]["bytes"] == 50 and not cats["separation_stems"]["auto"]

    dry = disk_cleaner.run_cleanup(dry_run=True)
    assert dry.items == 6 and f["cue_old"].exists()

    result = disk_cleaner.run_cleanup()
    assert result.errors == []
    assert result.by_category["tts_cue_cache"]["items"] == 1
    assert result.trashed == 3  # cue cache, translation cache, .part file (data root)
    assert result.deleted == 3  # workspace task dir, workspace upload, preview dir
    # Deliverables and fresh/protected items survive.
    for key in ("video", "srt", "export", "stem", "dub", "cue_new", "qc"):
        assert f[key].exists(), key
    for key in ("cue_old", "tcache", "seg", "upload", "partial"):
        assert not f[key].exists(), key
    assert not f["preview"].exists()

    trash = disk_cleaner.list_trash()
    assert len(trash) == 3
    entry = next(e for e in trash if e["category"] == "tts_cue_cache")
    disk_cleaner.restore_trash_entry(str(entry["id"]))
    assert f["cue_old"].exists()
    assert len(disk_cleaner.list_trash()) == 2

    purged = disk_cleaner.purge_trash()
    assert purged["removed"] == 2 and disk_cleaner.list_trash() == []


@pytest.fixture
def cache_client(cleaner_env, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.app.core.local_db import get_local_db
    from backend.app.core.security import get_current_profile
    from backend.app.modules.storage import router as storage_router

    busy: set[uuid.UUID] = set()

    async def busy_task_ids(_db):
        return busy

    monkeypatch.setattr(storage_router.video_activity, "busy_task_ids", busy_task_ids)
    profile = SimpleNamespace(role="admin", is_active=True)
    app = FastAPI()
    app.include_router(storage_router.router)
    app.dependency_overrides[get_current_profile] = lambda: profile
    app.dependency_overrides[get_local_db] = lambda: None
    return SimpleNamespace(http=TestClient(app), profile=profile, busy=busy)


def test_clear_cache_removes_every_cache_at_once_and_nothing_else(cleaner_env, cache_client):
    f = cleaner_env.files
    inpaint = _write(cleaner_env.data / "TT1" / "TT1.inpaint.ab.mp4", 50, 500)
    recent = _write(cleaner_env.data / ".narration" / str(cleaner_env.task) / ".cache" / str(cleaner_env.market) / "two.flac", 30, 2)
    response = cache_client.http.post("/storage/cache/clear")
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["items"], body["trashed"], body["errors"]) == (7, 0, [])
    assert disk_cleaner.list_trash() == []
    for key in ("cue_old", "tcache", "seg", "upload", "partial", "preview"):
        assert not f[key].exists(), key
    assert not recent.exists()
    for key in ("video", "srt", "export", "stem", "dub", "cue_new", "qc"):
        assert f[key].exists(), key
    assert inpaint.exists()


def test_clear_cache_waits_for_running_videos_and_needs_an_admin(cleaner_env, cache_client):
    cache_client.busy.add(uuid.uuid4())
    assert cache_client.http.post("/storage/cache/clear").status_code == 409
    cache_client.busy.clear()
    cache_client.profile.role = "member"
    assert cache_client.http.post("/storage/cache/clear").status_code == 403
    assert cleaner_env.files["cue_old"].exists() and cleaner_env.files["upload"].exists()


def test_disk_cleaner_size_cap_evicts_oldest_first(cleaner_env, monkeypatch):
    f = cleaner_env.files
    policy = disk_cleaner.default_policy()
    policy.retention_hours = 10_000.0
    policy.max_intermediate_gb = 100 / 1024**3  # 100 bytes cap
    policy.auto_categories = ["tts_cue_cache", "workspace_scratch"]
    result = disk_cleaner.run_cleanup(policy=policy, use_trash=False, categories=policy.auto_categories)
    # Total 30 (old cue) + 30 (fresh cue, protected) + 60 (seg) + 70 (upload) = 190 -> needs >= 90 freed.
    assert not f["cue_old"].exists() or not f["upload"].exists()
    assert f["cue_new"].exists()
    assert result.bytes >= 90


def test_disk_cleaner_policy_persist_and_trash_id_validation(cleaner_env):
    saved = disk_cleaner.save_policy({"retentionHours": 5, "autoCategories": ["temp_files", "bogus"], "enabled": False})
    assert saved.retention_hours == 5.0 and saved.auto_categories == ["temp_files"] and saved.enabled is False
    loaded = disk_cleaner.load_policy()
    assert loaded.to_json() == saved.to_json()
    with pytest.raises(disk_cleaner.DiskCleanerError):
        disk_cleaner.restore_trash_entry("../etc")
    with pytest.raises(disk_cleaner.DiskCleanerError) as exc:
        disk_cleaner.delete_trash_entry("missing-entry")
    assert exc.value.status_code == 404


def test_render_subtitle_config_font_name_override(tmp_path):
    from backend.app.schemas.render import RenderSubtitleConfig
    from backend.app.modules.render import render_subtitles
    from backend.app.modules.render import video_renderer

    parsed = RenderSubtitleConfig.model_validate({"fontName": "  Noto Sans KR  "})
    assert parsed.font_name == "Noto Sans KR"

    normalized = video_renderer.normalize_subtitle_config({"fontName": "  Noto Sans KR  "})
    assert normalized["fontName"] == "Noto Sans KR"
    assert video_renderer.normalize_subtitle_config({"fontName": "   "})["fontName"] is None

    ass_path = tmp_path / "override.ass"
    render_subtitles.write_ass_subtitle_file(
        [(0, 1500, "Xin chao")],
        ass_path,
        video_width=1920,
        video_height=1080,
        subtitle_config=normalized,
        market_code="VN",
    )
    content = ass_path.read_text(encoding="utf-8")
    assert "Style: Default,Noto Sans KR," in content


def test_local_reconcile_prunes_stale_foreign_market_ids(tmp_path):
    """Regression: switching accounts/markets on shared SQLite /data must not leave duplicate '?' market rows."""
    import asyncio
    from contextlib import asynccontextmanager
    from datetime import datetime, timezone
    from uuid import uuid4
    from sqlalchemy import select, text
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    from backend.app.core import local_db
    from backend.app.models.narration import Narration
    from backend.app.models.render_job import RenderJob
    from backend.app.models.transvoice import DubBatch, DubTask
    from backend.app.modules.pipeline import local_data_scanner

    async def _run():
        db_file = tmp_path / "local.db"
        engine = create_async_engine(
            f"sqlite+aiosqlite:///{db_file.as_posix()}",
            execution_options={"schema_translate_map": {"public": None}},
        )
        async with engine.begin() as conn:
            for ddl in local_db._LOCAL_DDL_STATEMENTS:
                await conn.execute(text(ddl))
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        data_dir = tmp_path / "data"
        folder = data_dir / "TT142422"
        folder.mkdir(parents=True)
        (folder / "TT142422.mp4").write_bytes(b"video")
        (folder / "TT142422.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")
        (folder / "TT142422.KR.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nAnnyeong\n", encoding="utf-8")
        (folder / "TT142422.KR.mp3").write_bytes(b"mp3")
        (folder / "TT142422.KR.mp4").write_bytes(b"rendered-kr-mp4")

        current_user_id = uuid4()
        old_market_id = uuid4()
        new_market_id = uuid4()
        batch_id = uuid4()
        task_id = uuid4()
        now = datetime.now(timezone.utc)

        fake_market = SimpleNamespace(
            id=new_market_id,
            user_id=current_user_id,
            code="KR",
            name="Han Quoc",
            target_language="Korean",
            is_active=True,
            previous_ids=[],
        )

        class _FakeMarketResult:
            def scalars(self):
                return self

            def all(self):
                return [fake_market]

        class _FakeMarketDb:
            async def execute(self, _stmt):
                return _FakeMarketResult()

        @asynccontextmanager
        async def _fake_market_factory():
            yield _FakeMarketDb()

        async with factory() as db:
            db.add(
                DubBatch(
                    id=batch_id,
                    user_id=current_user_id,
                    total_files=1,
                    output_mode="per_video",
                    status="completed",
                )
            )
            db.add(
                DubTask(
                    id=task_id,
                    batch_id=batch_id,
                    user_id=uuid4(),
                    file_name="TT142422.mp4",
                    file_size=5,
                    source_type="upload",
                    target_output_folder_id="TT142422",
                    status="completed",
                    progress_pct=100,
                    resolved_output_folder_id="TT142422",
                    target_market_id=old_market_id,
                    target_market_ids=[str(old_market_id)],
                    market_translations={
                        str(old_market_id): {
                            "status": "completed",
                            "progressPct": 100,
                            "translatedSrtPath": "TT142422/TT142422.KR.srt",
                        }
                    },
                )
            )
            db.add(
                Narration(
                    task_id=task_id,
                    market_id=old_market_id,
                    state="ready",
                    volume="local",
                    version=1,
                    draft={},
                )
            )
            db.add(
                RenderJob(
                    task_id=task_id,
                    market_id=old_market_id,
                    state="ready",
                    progress_pct=100,
                    stage="done",
                    output_path=str(folder / "TT142422.KR.mp4"),
                    file_size=15,
                    created_at=now,
                    updated_at=now,
                )
            )
            await db.commit()

        await local_data_scanner.reconcile_local_data_for_user(
            user_id=current_user_id,
            data_dir=data_dir,
            force=True,
            session_factory=factory,
            cloud_session_factory=_fake_market_factory,
        )

        async with factory() as db:
            task = await db.get(DubTask, task_id)
            assert task is not None
            assert task.target_market_ids == [str(new_market_id)]
            assert task.target_market_id == new_market_id
            assert list((task.market_translations or {}).keys()) == [str(new_market_id)]

            rjobs = list((await db.execute(select(RenderJob).where(RenderJob.task_id == task_id))).scalars().all())
            assert [rj.market_id for rj in rjobs] == [new_market_id]

            narrs = list((await db.execute(select(Narration).where(Narration.task_id == task_id))).scalars().all())
            assert [n.market_id for n in narrs] == [new_market_id]

        await engine.dispose()

    asyncio.run(_run())


def test_runtime_status_and_bootstrap_manifest_bom(tmp_path):
    """Verify runtime_status reads PS 5.1 UTF-8 BOM manifest (scalar extras/reqs) and probes live env."""
    import asyncio
    import json

    from backend.app.modules.storage import runtime_status

    manifest_file = tmp_path / "bootstrap-manifest.json"
    # Simulate PowerShell 5.1 UTF-8 BOM + single-item non-array serialization
    payload = {
        "generatedAt": "2026-12-14T07:00:00Z",
        "python": {"version": "3.12.10"},
        "extras": "ocr",
        "requirements": {"file": "backend\\requirements.txt", "hashChecked": True},
    }
    manifest_file.write_bytes(b"\xef\xbb\xbf" + json.dumps(payload).encode("utf-8"))

    parsed = runtime_status.read_bootstrap_manifest(manifest_file)
    assert parsed["present"] is True
    assert parsed["pythonVersion"] == "3.12.10"
    assert parsed["extras"] == ["ocr"]
    assert parsed["requirementsCount"] == 1
    assert parsed["hashCheckedAll"] is True

    missing = runtime_status.read_bootstrap_manifest(tmp_path / "does-not-exist.json")
    assert missing["present"] is False
    assert missing["extras"] == []

    snapshot = asyncio.run(
        runtime_status.collect_runtime_status(manifest_path=manifest_file)
    )
    assert snapshot["python"]["version"]
    assert snapshot["bootstrap"]["extras"] == ["ocr"]
    assert "ffmpeg" in snapshot["binaries"]
    assert "ocr" in snapshot["services"]
    assert "sep3" in snapshot["services"]
    assert "omnivoice" in snapshot["services"]
    assert snapshot["fonts"]["total"] >= 10


def test_task_render_overrides_mask_mode():
    """Verify per-video Hardsub removal toggle persists via TaskRenderOverrides.maskMode."""
    from backend.app.schemas.render import TaskRenderOverrides
    from backend.app.modules.render import video_renderer

    ov = TaskRenderOverrides.model_validate({"aspectPreset": "9:16", "maskMode": "none"})
    assert ov.to_storage() == {"aspectPreset": "9:16", "maskMode": "none"}

    effective_off = video_renderer.apply_task_render_overrides(
        {"maskMode": "inpaint", "aspectPreset": "original"},
        ov.to_storage(),
    )
    assert effective_off["maskMode"] == "none"
    assert effective_off["aspectPreset"] == "9:16"

    effective_inherit = video_renderer.apply_task_render_overrides(
        {"maskMode": "inpaint", "aspectPreset": "original"},
        {"aspectPreset": "3:4", "maskMode": None},
    )
    assert effective_inherit["maskMode"] == "inpaint"
    assert effective_inherit["aspectPreset"] == "3:4"

@pytest_asyncio.fixture
async def glossary_db(tmp_path):
    """Real glossary queries on a temporary SQLite database, with one market owned by A."""
    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    from backend.app.models.market import Market, TranslationGlossaryTerm

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'glossary.db').as_posix()}",
        execution_options={"schema_translate_map": {"public": None}},
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _add_postgres_functions(connection, _record):
        connection.create_function("char_length", 1, len, deterministic=True)
        connection.create_function("gen_random_uuid", 0, lambda: uuid.uuid4().hex)

    async with engine.begin() as conn:
        for table in (Market.__table__, TranslationGlossaryTerm.__table__):
            await conn.run_sync(table.create)
    async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as db:
        db.market = Market(
            id=uuid.uuid4(), user_id=uuid.uuid4(), code="KR", name="Han Quoc", target_language="Korean",
            chars_per_second=8.0, tts_speaking_rate=1.0, is_active=True,
        )
        db.add(db.market)
        await db.commit()
        yield db
    await engine.dispose()


@pytest.mark.asyncio
async def test_glossary_is_shared_between_members(glossary_db):
    from fastapi import HTTPException

    from backend.app.schemas.market import UpdateGlossaryTermRequest

    member_a, member_b = uuid.uuid4(), uuid.uuid4()
    term = await glossary_service.create_term(
        glossary_db, member_a, CreateGlossaryTermRequest(source_term="林动", target_term="Lam Dong")
    )
    assert [t.source_term for t in await glossary_service.list_terms(glossary_db)] == ["林动"]
    with pytest.raises(HTTPException) as duplicate:
        await glossary_service.create_term(
            glossary_db, member_b, CreateGlossaryTermRequest(source_term="林动", target_term="Lin Dong")
        )
    assert duplicate.value.status_code == 409
    updated = await glossary_service.update_term(
        glossary_db, term.id, UpdateGlossaryTermRequest(target_term="Lâm Động")
    )
    assert updated.target_term == "Lâm Động"


@pytest.mark.asyncio
async def test_prompt_uses_terms_from_every_member(glossary_db):
    # Neither author owns the market the video is translated for.
    for source, target, market_id in (("林动", "Lam Dong", None), ("青阳镇", "Thanh Duong", glossary_db.market.id)):
        await glossary_service.create_term(
            glossary_db,
            uuid.uuid4(),
            CreateGlossaryTermRequest(source_term=source, target_term=target, market_id=market_id),
        )
    block, count = await glossary_service.build_glossary_prompt_block(
        glossary_db, market_id=glossary_db.market.id, source_text="林动在青阳镇"
    )
    assert count == 2
    assert "Lam Dong" in block and "Thanh Duong" in block


@pytest.mark.asyncio
@pytest.mark.parametrize("module", ["narration", "render"])
async def test_member_opens_a_shared_market(module, monkeypatch):
    from backend.app.core import local_db
    from backend.app.modules.narration import router as narration_router
    from backend.app.modules.render import router as render_router

    load = narration_router.context if module == "narration" else render_router._load_context
    monkeypatch.setattr(local_db, "is_sqlite_session", lambda _db: True)
    task = SimpleNamespace(id=uuid.uuid4(), user_id=uuid.uuid4())
    market = SimpleNamespace(id=uuid.uuid4(), user_id=uuid.uuid4())

    class _Db:
        def __init__(self, row):
            self.row = row

        async def get(self, _model, _key):
            return self.row

    member = SimpleNamespace(id=uuid.uuid4(), role="member")
    _db, got_task, got_market = await load(task.id, market.id, member, _Db(task), _Db(market))
    assert (got_task, got_market.id) == (task, market.id)
