import asyncio
import base64
import hashlib
import io
import json
from pathlib import Path
from urllib.parse import unquote_plus
import uuid
import wave

import httpx
import numpy as np

from backend.app.shared import hardware_policy
from backend.app.shared import keep_awake
from backend.app.modules.narration import narration_cache
from backend.app.modules.tts import tts_engines
from backend.app.modules.tts import tts_qc
from backend.app.shared.srt_utils import SrtCue
from backend.app.modules.translation.srt_translator import (
    compute_cue_slot_sec,
    load_speaker_roles_for_srt,
    translate_srt_cues_with_claude,
)


def _sine_pcm(freq_hz: float, duration_sec: float, amplitude: float = 0.25) -> bytes:
    n = int(round(tts_qc.SAMPLE_RATE * duration_sec))
    t = np.arange(n, dtype=np.float32) / float(tts_qc.SAMPLE_RATE)
    samples = amplitude * np.sin(2.0 * np.pi * freq_hz * t)
    return np.clip(samples * 32767.0, -32768.0, 32767.0).astype("<i2").tobytes()


def _wav_from_pcm(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(tts_qc.SAMPLE_RATE)
        wf.writeframes(pcm)
    return buf.getvalue()


def test_compute_cue_slot_sec_respects_gap_and_max_spillover():
    cues = [
        SrtCue(index=1, start="00:00:00,000", end="00:00:01,000", text="A"),
        SrtCue(index=2, start="00:00:01,500", end="00:00:02,500", text="B"),
        SrtCue(index=3, start="00:00:10,000", end="00:00:11,000", text="C"),
        SrtCue(index=4, start="00:00:11,000", end="00:00:12,000", text="D"),
    ]
    # Gap to cue 2 is 500ms -> guard 40ms leaves +460ms -> 1.46s
    assert compute_cue_slot_sec(cues, 0) == 1.46
    # Gap to cue 3 is 7.5s -> capped at +1.20s -> 2.20s
    assert compute_cue_slot_sec(cues, 1) == 2.20
    # Back-to-back with cue 4 -> stays exact 1.00s
    assert compute_cue_slot_sec(cues, 2) == 1.00
    # Last cue gets +1.20s spillover -> 2.20s
    assert compute_cue_slot_sec(cues, 3) == 2.20


def test_load_speaker_roles_for_srt_and_pass_to_claude(tmp_path: Path):
    task_id = uuid.uuid4()
    orig_srt = "1\n00:00:00,000 --> 00:00:02,000\n你好\n\n2\n00:00:02,500 --> 00:00:04,500\n再见\n"
    speakers_dir = tmp_path / ".narration" / str(task_id)
    speakers_dir.mkdir(parents=True, exist_ok=True)
    speakers_dir.joinpath("speakers.json").write_text(
        json.dumps(
            {
                "source": hashlib.sha256(orig_srt.encode("utf-8")).hexdigest(),
                "rows": [
                    {"index": 1, "speaker": 1},
                    {"index": 2, "speaker": 2},
                ],
            }
        ),
        encoding="utf-8",
    )

    roles = load_speaker_roles_for_srt(tmp_path, task_id, orig_srt)
    assert roles == {1: "Nam", 2: "Nữ"}
    assert load_speaker_roles_for_srt(tmp_path, task_id, orig_srt + "changed") == {}

    captured_items: list[dict] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user_text = body["messages"][0]["content"]
        # Ensure existing `\n\n` JSON split contract remains intact
        items = json.loads(user_text.split("\n\n", 1)[1])
        captured_items.extend(items)
        return httpx.Response(
            200,
            json={
                "id": "msg_spk",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_spk",
                        "name": "submit_srt_translations",
                        "input": {
                            "items": [
                                {"index": 1, "text": "Chào em"},
                                {"index": 2, "text": "Tạm biệt anh"},
                            ]
                        },
                    }
                ],
                "usage": {"input_tokens": 50, "output_tokens": 20},
            },
        )

    cues = [
        SrtCue(index=1, start="00:00:00,000", end="00:00:02,000", text="你好"),
        SrtCue(index=2, start="00:00:02,500", end="00:00:04,500", text="再见"),
    ]
    res = asyncio.run(
        translate_srt_cues_with_claude(
            cues,
            system_prompt="Prompt",
            chars_per_second=10.0,
            api_key="test-key",
            model_name="claude-haiku-5-5",
            input_cost_per_mtok=0.1,
            output_cost_per_mtok=0.5,
            transport=httpx.MockTransport(_handler),
            speaker_roles=roles,
        )
    )
    assert [c.text for c in res.cues] == ["Chào em", "Tạm biệt anh"]
    assert captured_items[0]["speaker"] == "Nam"
    assert captured_items[1]["speaker"] == "Nữ"
    assert captured_items[0]["duration_sec"] == 2.46
    assert captured_items[0]["max_chars"] == 25


def test_resolve_max_natural_atempo_per_language():
    assert tts_qc.resolve_max_natural_atempo("KR", "Tiếng Hàn") == 1.20
    assert tts_qc.resolve_max_natural_atempo("JP", "Tiếng Nhật") == 1.20
    assert tts_qc.resolve_max_natural_atempo("AR", "Tiếng Ả Rập") == 1.25
    assert tts_qc.resolve_max_natural_atempo("PH", "Tiếng Tagalog") == 1.35
    assert tts_qc.resolve_max_natural_atempo("VN", "Tiếng Việt") == 1.35


def test_tts_qc_detects_internal_silence_shrillness_and_pitch_mismatch():
    clean_male = _sine_pcm(150.0, 1.0, amplitude=0.25)
    qc_clean = tts_qc.inspect_cue_pcm(clean_male, expected_role="male", check_drift=False)
    assert qc_clean.ok is True
    assert qc_clean.needs_deess is False

    # Two bursts separated by 1.0s dead silence
    silence = b"\x00\x00" * tts_qc.SAMPLE_RATE
    gapped = _sine_pcm(160.0, 0.3) + silence + _sine_pcm(160.0, 0.3)
    qc_gap = tts_qc.inspect_cue_pcm(gapped, expected_role="male", check_drift=False)
    assert qc_gap.ok is False
    assert qc_gap.reason == "internal_silence"
    assert qc_gap.max_internal_silence_ms >= 900

    # Shrill clip: strong 7 kHz metallic energy over weak 300 Hz core
    n = tts_qc.SAMPLE_RATE
    t = np.arange(n, dtype=np.float32) / float(tts_qc.SAMPLE_RATE)
    shrill_wave = 0.08 * np.sin(2.0 * np.pi * 300.0 * t) + 0.25 * np.sin(2.0 * np.pi * 7000.0 * t)
    shrill_pcm = np.clip(shrill_wave * 32767.0, -32768.0, 32767.0).astype("<i2").tobytes()
    qc_shrill = tts_qc.inspect_cue_pcm(shrill_pcm, check_pitch=False, check_drift=False)
    assert qc_shrill.ok is False
    assert qc_shrill.reason == "shrill"
    assert qc_shrill.needs_deess is True
    deessed = tts_qc.apply_deess_pcm(shrill_pcm)
    assert tts_qc.measure_high_band_ratio(deessed) < qc_shrill.high_band_ratio

    # Pitch mismatch checks (when parselmouth is installed)
    female_tone = _sine_pcm(310.0, 1.0, amplitude=0.25)
    qc_male_wrong = tts_qc.inspect_cue_pcm(female_tone, expected_role="male", check_drift=False)
    if qc_male_wrong.median_f0_hz is not None:
        assert qc_male_wrong.ok is False
        assert qc_male_wrong.reason == "pitch_mismatch"

    deep_male_tone = _sine_pcm(95.0, 1.0, amplitude=0.25)
    qc_female_wrong = tts_qc.inspect_cue_pcm(deep_male_tone, expected_role="female", check_drift=False)
    if qc_female_wrong.median_f0_hz is not None:
        assert qc_female_wrong.ok is False
        assert qc_female_wrong.reason == "pitch_mismatch"


def test_tts_qc_normalize_cue_pcm_levels_quiet_clip_without_clipping():
    quiet = _sine_pcm(200.0, 0.8, amplitude=0.04)  # ~ -31 dBFS
    _, before_db = tts_qc.check_internal_silence(quiet)
    leveled = tts_qc.normalize_cue_pcm(quiet)
    _, after_db = tts_qc.check_internal_silence(leveled)
    assert after_db > before_db + 4.0
    samples = np.frombuffer(leveled, dtype="<i2").astype(np.float32) / 32768.0
    assert float(np.max(np.abs(samples))) <= 0.95


def test_flac_cache_roundtrip_and_legacy_pcm_compat(tmp_path: Path):
    pcm = _sine_pcm(220.0, 1.0, amplitude=0.2)
    flac = tts_qc.encode_pcm_to_flac_bytes(pcm)
    assert flac is not None
    assert len(flac) < len(pcm)
    decoded = tts_qc.decode_flac_bytes_to_pcm(flac)
    assert decoded == pcm

    narration_cache._write_cached_pcm(tmp_path, "cue_flac", pcm)
    assert (tmp_path / "cue_flac.flac").is_file()
    assert narration_cache._read_cached_pcm(tmp_path, "cue_flac") == pcm

    # Legacy raw .pcm file still reads cleanly
    (tmp_path / "cue_legacy.pcm").write_bytes(pcm)
    assert narration_cache._read_cached_pcm(tmp_path, "cue_legacy") == pcm


def test_omnivoice_batch_qc_retries_shrill_cue_and_condenses_over_ceiling(tmp_path: Path):
    n = tts_qc.SAMPLE_RATE
    t = np.arange(n, dtype=np.float32) / float(tts_qc.SAMPLE_RATE)
    shrill_wave = 0.08 * np.sin(2.0 * np.pi * 300.0 * t) + 0.25 * np.sin(2.0 * np.pi * 7000.0 * t)
    shrill_pcm = np.clip(shrill_wave * 32767.0, -32768.0, 32767.0).astype("<i2").tobytes()
    clean_long_pcm = _sine_pcm(150.0, 2.0, amplitude=0.2)
    clean_short_pcm = _sine_pcm(150.0, 0.85, amplitude=0.2)

    clone_calls: list[str] = []
    condense_calls: list[tuple[str, int]] = []

    async def _condense(text: str, max_chars: int) -> str:
        condense_calls.append((text, max_chars))
        return "Ngắn gọn"

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/clone-batch"):
            return httpx.Response(
                200,
                json={"clips_b64": [base64.b64encode(shrill_pcm).decode("ascii")]},
            )
        if request.url.path.endswith("/clone"):
            body_text = unquote_plus(request.content.decode("utf-8", errors="ignore"))
            clone_calls.append(body_text)
            if "Ngắn gọn" in body_text:
                return httpx.Response(200, content=_wav_from_pcm(clean_short_pcm))
            return httpx.Response(200, content=_wav_from_pcm(clean_long_pcm))
        return httpx.Response(404)

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            return await tts_engines.synthesize_omnivoice_batch_pcm(
                client=client,
                api_url="http://127.0.0.1:8880",
                api_key="",
                items=[
                    {
                        "cue_index": 0,
                        "text": "Đây là câu thoại hơi dài cần rút gọn cho tự nhiên",
                        "max_duration_ms": 1000,
                    }
                ],
                voice_id="vid_1",
                ref_audio_path=None,
                ref_text="",
                instruct="male",
                speed=1.0,
                temp_dir=tmp_path,
                seed=42,
                expected_role="male",
                max_natural_atempo=1.20,
                condense_text_fn=_condense,
                enable_qc=True,
            )

    clips = asyncio.run(_run())
    assert len(clips) == 1
    assert len(clips[0]) <= 1000 * tts_qc.BYTES_PER_MS
    # 1st /clone = shifted-seed QC retry (42 + 7919 = 7961), 2nd /clone = condensed text resynth
    assert len(clone_calls) == 2
    assert "7961" in clone_calls[0]
    assert len(condense_calls) == 1
    assert "Ngắn gọn" in clone_calls[1]


def test_keep_awake_controller_is_idempotent():
    controller = keep_awake.KeepAwakeController()
    applied_states: list[bool] = []
    controller._apply_os_state = lambda active: (applied_states.append(active) or True)  # type: ignore[method-assign]

    assert controller.is_active is False
    assert controller.set_active(True) is True
    assert controller.set_active(True) is True
    assert controller.set_active(False) is False
    assert controller.set_active(False) is False
    assert applied_states == [True, False]


def test_probe_gpu_capabilities_returns_expected_schema():
    caps = hardware_policy.probe_gpu_capabilities(force_refresh=True)
    data = caps.to_dict()
    for key in (
        "hasNvidiaGpu",
        "gpuName",
        "vramGiB",
        "cudaAvailable",
        "ortProviders",
        "tensorrtAvailable",
        "supportsGpuInpaint",
        "supportsGpu3Stem",
        "supportsGpuOcr",
    ):
        assert key in data
