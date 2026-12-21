"""Per-cue synthesis cache (PCM + QC sidecars) and the narration QC report."""

from contextlib import suppress
import hashlib
import json
import logging
from pathlib import Path
import shutil

from backend.app.modules.narration.narration_draft import output_path
from backend.app.modules.tts import tts_qc

logger = logging.getLogger(__name__)

# v2: builds before it could cache OmniVoice cues synthesized without the reference voice.
_CUE_CACHE_VERSION = "v2"


def cue_cache_dir(task, market) -> Path:
    """Persistent per-cue PCM cache directory enabling resume after interruption or error."""
    return output_path(task, market).parent / ".cache" / str(market.id)


def _cue_cache_key(
    *,
    provider: str,
    model: str,
    voice: str,
    rate: str | float,
    text: str,
    max_duration_ms: int,
    ref_hash: str = "",
) -> str:
    # Bump _CUE_CACHE_VERSION when cached audio from older builds must not be reused.
    raw = f"{_CUE_CACHE_VERSION}|{provider}|{model}|{voice}|{rate}|{max_duration_ms}|{ref_hash}|{text}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _read_cached_pcm(cache_root: Path, key: str) -> bytes | None:
    flac_path = cache_root / f"{key}.flac"
    if flac_path.is_file():
        try:
            decoded = tts_qc.decode_flac_bytes_to_pcm(flac_path.read_bytes())
            if decoded:
                return decoded
        except OSError:
            pass
    path = cache_root / f"{key}.pcm"
    if path.is_file():
        try:
            data = path.read_bytes()
            if data:
                return data
        except OSError:
            return None
    return None


def _write_cached_pcm(cache_root: Path, key: str, pcm: bytes) -> None:
    if not pcm:
        return
    try:
        cache_root.mkdir(parents=True, exist_ok=True)
        flac_bytes = tts_qc.encode_pcm_to_flac_bytes(pcm)
        if flac_bytes:
            tmp = cache_root / f"{key}.flac.tmp"
            dest = cache_root / f"{key}.flac"
            tmp.write_bytes(flac_bytes)
            tmp.replace(dest)
            return
        tmp = cache_root / f"{key}.pcm.tmp"
        dest = cache_root / f"{key}.pcm"
        tmp.write_bytes(pcm)
        tmp.replace(dest)
    except OSError:
        pass


QC_REPORT_FILENAME = "qc_report.json"


def qc_report_path(task, market) -> Path:
    """Per-market TTS acoustic QC report written by the latest OmniVoice render."""
    return cue_cache_dir(task, market) / QC_REPORT_FILENAME


def _qc_sidecar_path(cache_root: Path, key: str) -> Path:
    return cache_root / f"{key}.qc.json"


def _read_cached_qc(cache_root: Path, key: str) -> dict | None:
    path = _qc_sidecar_path(cache_root, key)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_cached_qc(cache_root: Path, key: str, record: dict) -> None:
    try:
        cache_root.mkdir(parents=True, exist_ok=True)
        tmp = _qc_sidecar_path(cache_root, key).with_suffix(".json.tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_qc_sidecar_path(cache_root, key))
    except OSError:
        pass


def _write_qc_report(task, market, records: list[dict], checked: int) -> None:
    """Persist only non-OK cue records (plus counts) so the review UI can surface QC outcomes."""
    path = qc_report_path(task, market)
    issues = [r for r in records if r.get("status") != tts_qc.QC_STATUS_OK]
    report = {
        "checked": int(checked),
        "recovered": sum(1 for r in issues if r.get("status") == tts_qc.QC_STATUS_RECOVERED),
        "flagged": sum(1 for r in issues if r.get("status") == tts_qc.QC_STATUS_FLAGGED),
        "cues": sorted(issues, key=lambda r: (int(r.get("start", 0)), int(r.get("end", 0)))),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        logger.debug("Could not write TTS QC report for task %s: %s", getattr(task, "id", "?"), exc)


def clear_cue_cache_keep_qc_report(cache_root: Path) -> None:
    """Drop cached cue audio after a finished render, keeping the QC report for the review UI."""
    if not cache_root.is_dir():
        return
    for child in cache_root.iterdir():
        if child.name == QC_REPORT_FILENAME:
            continue
        if child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
        else:
            with suppress(OSError):
                child.unlink()
    with suppress(OSError):
        cache_root.rmdir()  # only succeeds when no report was kept


def _clear_qc_report(task, market) -> None:
    with suppress(OSError):
        qc_report_path(task, market).unlink(missing_ok=True)


def load_qc_report(task, market) -> dict | None:
    try:
        data = json.loads(qc_report_path(task, market).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("cues"), list):
        return None
    return data


_QC_SEVERITY = {tts_qc.QC_STATUS_FLAGGED: 2, tts_qc.QC_STATUS_RECOVERED: 1}


def attach_qc_to_lines(lines: list[dict], report: dict | None) -> tuple[list[dict], dict | None]:
    """Map synthesized-cue QC records (keyed by split-cue start ms) onto review lines.

    Each review line gets the most severe record whose start falls inside [line.start, line.end).
    """
    if not report:
        return lines, None
    cues = [c for c in report.get("cues", []) if isinstance(c, dict)]
    out: list[dict] = []
    for line in lines:
        start, end = int(line.get("start", 0)), int(line.get("end", 0))
        best: dict | None = None
        for cue in cues:
            cue_start = int(cue.get("start", -1))
            if start <= cue_start < end:
                if best is None or _QC_SEVERITY.get(cue.get("status"), 0) > _QC_SEVERITY.get(best.get("status"), 0):
                    best = cue
        if best is not None:
            line = {**line, "qc": {k: v for k, v in best.items() if k not in ("start", "end")}}
        out.append(line)
    summary = {
        "checked": int(report.get("checked", 0) or 0),
        "recovered": int(report.get("recovered", 0) or 0),
        "flagged": int(report.get("flagged", 0) or 0),
    }
    return out, summary
