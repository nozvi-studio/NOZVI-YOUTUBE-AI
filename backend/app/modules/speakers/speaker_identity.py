"""Character identity: Male/Female (ECAPA-TDNN gender model / F0), KNN clustering and
voice borrowing.

Input is the diarization catalog (`people`: one entry per diarized character with its
speech spans) and the aligned subtitle rows. Output:

- `mapping`: character id -> voice role (1 = male, 2 = female, 0 = unknown),
- `characters`: per character `gender`, `genderConfidence`, `genderMethod`, `probMale`,
  `lineCount`, `durationMs`, `cluster`, `borrowedFrom`.

Gender sources, best first:
1. ECAPA-TDNN gender classifier (`JaesungHuh/voice-gender-classifier`, MIT, VoxCeleb2)
   run in a child interpreter (`backend/app/modules/speakers/sidecar/gender_id.py`): male probability per
   character from its longest spans.
2. The F0 heuristic (`voice_roles`), always computed, used as fallback and tie-breaker.

KNN step: characters with little speech or an undecided gender take the role of their
nearest well-attested characters in CAM++ speaker-embedding space (speaker identity, not
gender features). Near-identical centroids are grouped into one `cluster` (diarization
over-split). Cue-level KNN then resolves single subtitle lines that are still unassigned.
"""

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from functools import lru_cache
import importlib.util
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Any
import wave

import numpy as np

from backend.app.core.config import settings
from backend.app.modules.speakers import voice_roles
from backend.app.shared import resource_lanes

logger = logging.getLogger(__name__)

IDENTITY_VERSION = 1
RARE_DURATION_MS = 6000
RARE_LINE_COUNT = 3
KNN_K = 3
KNN_MIN_COSINE = 0.45
CLUSTER_MIN_COSINE = 0.78
CUE_KNN_K = 5
CUE_KNN_MIN_COSINE = 0.5
F0_CONFIDENCE = 0.7
DEFAULT_GENDER_MODEL = "JaesungHuh/voice-gender-classifier"
GENDER_MODULES = ("torch", "torchaudio", "huggingface_hub", "safetensors")

METHOD_GENDER_MODEL = "ecapa_gender"
METHOD_F0 = "f0"
METHOD_KNN = "knn"
METHOD_MANUAL = "manual"


# --------------------------------------------------------------------------- engines


def _python_candidates() -> list[str]:
    out: list[str] = []
    explicit = (os.getenv("GENDER_PYTHON") or "").strip()
    if explicit:
        out.append(explicit)
    out.append(sys.executable)
    diar = (os.getenv("DIARIZATION_PYTHON") or "").strip()
    if diar:
        out.append(diar)
    isolated = Path(sys.prefix) / "diarization" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if isolated.is_file():
        out.append(str(isolated))
    return list(dict.fromkeys(out))


def gender_model_disabled() -> bool:
    return (os.getenv("GENDER_DISABLED") or "").strip().lower() in ("1", "true", "yes")


@lru_cache(maxsize=1)
def gender_python() -> str | None:
    """First interpreter that can run the gender model (cached for the process)."""
    if gender_model_disabled():
        return None
    probe = "import " + ", ".join(GENDER_MODULES)
    for python in _python_candidates():
        if python == sys.executable:
            if all(importlib.util.find_spec(m) is not None for m in GENDER_MODULES):
                return python
            continue
        if not Path(python).is_file():
            continue
        try:
            proc = subprocess.run([python, "-c", probe], capture_output=True, timeout=90, check=False)
        except (OSError, subprocess.SubprocessError):
            continue
        if proc.returncode == 0:
            return python
    return None


def gender_model_name() -> str:
    return (os.getenv("GENDER_MODEL") or DEFAULT_GENDER_MODEL).strip()


def gender_cache_dir() -> Path:
    return Path(settings.MEDIA_DATA_DIR) / ".models" / "gender"


def gender_model_cached() -> bool:
    """True once the weights are in the local cache (no download needed)."""
    name = gender_model_name()
    if Path(name).is_dir():
        return True
    snapshot = gender_cache_dir() / ("models--" + name.replace("/", "--")) / "snapshots"
    return snapshot.is_dir() and any(snapshot.iterdir())


def engine_status() -> dict[str, Any]:
    python = gender_python()
    return {
        "genderModelAvailable": python is not None,
        "genderModel": gender_model_name(),
        "genderModelCached": gender_model_cached(),
        "campplusAvailable": importlib.util.find_spec("sherpa_onnx") is not None,
        "genderFallback": METHOD_F0,
    }


async def run_gender_model(wav: Path, people: list[dict]) -> dict[str, Any] | None:
    """Run `worker/gender_id.py`; None when the model is unavailable or fails."""
    python = gender_python()
    if python is None or not people:
        return None
    script = Path(__file__).resolve().parent / "sidecar" / "gender_id.py"
    cache = gender_cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    from backend.app.modules.speakers import speaker_review

    with TemporaryDirectory() as tmp:
        spans_file = Path(tmp) / "spans.json"
        out_file = Path(tmp) / "gender.json"
        spans_file.write_text(
            json.dumps([{"id": p["id"], "spans": p["spans"]} for p in people]),
            encoding="utf-8",
        )
        try:
            # 5s on the GPU against 106s on the CPU for an 87-minute video, so wait for the GPU.
            on_gpu = (os.getenv("GENDER_DEVICE") or "auto").strip().lower() != "cpu"
            async with (
                resource_lanes.lanes.gpu_compute.hold(
                    priority=resource_lanes.PRIORITY_TTS, order=0, label="gender"
                )
                if on_gpu
                else nullcontext()
            ):
                await speaker_review.command(python, script, wav, spans_file, out_file, cache, timeout=3600)
            data = json.loads(out_file.read_text(encoding="utf-8"))
        except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
            logger.warning("Gender model failed, using F0 fallback: %s", exc)
            return None
    return data if isinstance(data, dict) else None


# --------------------------------------------------------------------------- embeddings


def _read_span(audio: wave.Wave_read, start_ms: int, end_ms: int, max_ms: int = 4000) -> np.ndarray:
    rate = audio.getframerate()
    offset = min(audio.getnframes(), max(0, start_ms) * rate // 1000)
    audio.setpos(offset)
    raw = audio.readframes(max(0, min(end_ms - start_ms, max_ms)) * rate // 1000)
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


def _campplus():
    from backend.app.modules.tts import tts_qc

    return tts_qc._get_campplus_extractor()


def _embed(extractor, samples: np.ndarray) -> np.ndarray | None:
    from backend.app.modules.tts import tts_qc

    if samples.size < 16000 * 0.6:
        return None
    vector = tts_qc._compute_embedding_16k(extractor, samples)
    if vector is None:
        return None
    vector = np.asarray(vector, dtype=np.float32)
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm > 0 else None


def character_embeddings(wav: Path, people: list[dict]) -> dict[int, np.ndarray]:
    """CAM++ centroid per character from its longest spans (in-process, CPU)."""
    extractor = _campplus()
    if extractor is None:
        return {}
    out: dict[int, np.ndarray] = {}
    with wave.open(str(wav), "rb") as audio:
        for person in people:
            spans = sorted(person["spans"], key=lambda s: s[1] - s[0], reverse=True)[:6]
            vectors = [v for v in (_embed(extractor, _read_span(audio, a, b)) for a, b in spans) if v is not None]
            if vectors:
                centroid = np.mean(vectors, axis=0)
                out[int(person["id"])] = centroid / max(float(np.linalg.norm(centroid)), 1e-8)
    return out


def row_embeddings(wav: Path, rows: list[dict], indices: list[int]) -> dict[int, np.ndarray]:
    extractor = _campplus()
    if extractor is None:
        return {}
    out: dict[int, np.ndarray] = {}
    with wave.open(str(wav), "rb") as audio:
        for i in indices:
            row = rows[i]
            if int(row["end"]) - int(row["start"]) < 700:
                continue
            vector = _embed(extractor, _read_span(audio, int(row["start"]), int(row["end"])))
            if vector is not None:
                out[i] = vector
    return out


# --------------------------------------------------------------------------- decisions


def decide_gender(
    f0_role: int,
    prob_male: float | None,
) -> tuple[int, float, str]:
    """Combine the gender-model probability and the F0 role into (role, confidence, method)."""
    if prob_male is not None:
        model_role = 1 if prob_male >= 0.5 else 2
        model_conf = round(abs(prob_male - 0.5) * 2.0, 3)
        if f0_role in (0, model_role):
            return model_role, max(model_conf, F0_CONFIDENCE if f0_role == model_role else 0.0), METHOD_GENDER_MODEL
        # Disagreement: trust the model only when it is clearly confident.
        if model_conf >= 0.6:
            return model_role, model_conf, METHOD_GENDER_MODEL
        return f0_role, round(F0_CONFIDENCE * (1.0 - model_conf), 3), METHOD_F0
    if f0_role in (1, 2):
        return f0_role, F0_CONFIDENCE, METHOD_F0
    return 0, 0.0, METHOD_F0


def _cos(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / max(float(np.linalg.norm(a) * np.linalg.norm(b)), 1e-8))


def cluster_characters(
    embeddings: dict[int, np.ndarray],
    *,
    min_cosine: float = CLUSTER_MIN_COSINE,
) -> dict[int, int]:
    """Union characters whose centroids are near-identical; returns id -> cluster id."""
    ids = sorted(embeddings)
    parent = {i: i for i in ids}

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for pos, a in enumerate(ids):
        for b in ids[pos + 1 :]:
            if _cos(embeddings[a], embeddings[b]) >= min_cosine:
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
    return {i: find(i) for i in ids}


def borrow_roles(
    characters: dict[int, dict[str, Any]],
    embeddings: dict[int, np.ndarray],
    *,
    k: int = KNN_K,
    min_cosine: float = KNN_MIN_COSINE,
) -> None:
    """KNN voice borrowing for rare or undecided characters (mutates `characters`)."""
    anchors = [
        cid for cid, c in characters.items()
        if c["role"] in (1, 2) and not c["rare"] and c["confidence"] >= 0.5 and cid in embeddings
    ]
    # Cluster pass: an undecided / rare member takes its cluster's confident role.
    clusters: dict[int, list[int]] = {}
    for cid, c in characters.items():
        clusters.setdefault(c["cluster"], []).append(cid)
    for members in clusters.values():
        roles = {characters[m]["role"] for m in members if m in anchors}
        if len(roles) != 1:
            continue
        role = roles.pop()
        donor = max((m for m in members if m in anchors), key=lambda m: characters[m]["durationMs"])
        for m in members:
            c = characters[m]
            if m not in anchors and c["borrowedFrom"] is None and (c["role"] == 0 or c["confidence"] < 0.6):
                c.update(role=role, borrowedFrom=donor, method=f"{c['method']}+{METHOD_KNN}",
                         confidence=round(max(c["confidence"], 0.6), 3))
    for cid, c in characters.items():
        if cid in anchors or cid not in embeddings or c["borrowedFrom"] is not None:
            continue
        if not (c["rare"] or c["role"] == 0 or c["confidence"] < 0.6):
            continue
        sims = sorted(
            ((_cos(embeddings[cid], embeddings[a]), a) for a in anchors if a != cid),
            reverse=True,
        )[:k]
        sims = [(s, a) for s, a in sims if s >= min_cosine]
        if not sims:
            continue
        votes: dict[int, float] = {}
        for s, a in sims:
            votes[characters[a]["role"]] = votes.get(characters[a]["role"], 0.0) + s
        role = max(votes, key=votes.get)
        margin = votes[role] / sum(votes.values())
        if margin < 0.66:
            continue
        donor = next(a for s, a in sims if characters[a]["role"] == role)
        confidence = round(float(np.mean([s for s, a in sims if characters[a]["role"] == role])) * margin, 3)
        if c["role"] in (1, 2) and c["role"] != role and c["confidence"] >= confidence:
            continue
        c.update(role=role, borrowedFrom=donor, method=f"{c['method']}+{METHOD_KNN}",
                 confidence=max(c["confidence"], confidence))


def resolve_rows_by_knn(
    rows: list[dict],
    embeddings: dict[int, np.ndarray],
    *,
    k: int = CUE_KNN_K,
    min_cosine: float = CUE_KNN_MIN_COSINE,
) -> int:
    """Assign still-unknown subtitle rows from their acoustically nearest resolved rows."""
    known = [i for i in embeddings if rows[i]["speaker"] in (1, 2)]
    resolved = 0
    for i in [i for i in embeddings if not rows[i]["speaker"]]:
        if "Nhiều người nói trong đoạn này" in rows[i].get("warnings", []):
            continue
        sims = sorted(((_cos(embeddings[i], embeddings[j]), j) for j in known), reverse=True)[:k]
        sims = [(s, j) for s, j in sims if s >= min_cosine]
        if not sims:
            continue
        votes: dict[int, float] = {}
        for s, j in sims:
            votes[rows[j]["speaker"]] = votes.get(rows[j]["speaker"], 0.0) + s
        role = max(votes, key=votes.get)
        if votes[role] / sum(votes.values()) < 0.7:
            continue
        rows[i] = {**rows[i], "speaker": role, "speakers": [role], "roleSource": METHOD_KNN,
                   "warnings": voice_roles.sanitize_warnings(role, rows[i]["warnings"])}
        resolved += 1
    return resolved


# --------------------------------------------------------------------------- orchestration


def _line_stats(rows: list[dict]) -> dict[int, tuple[int, int]]:
    stats: dict[int, list[int]] = {}
    for row in rows:
        cid = int(row.get("character") or 0)
        if cid:
            entry = stats.setdefault(cid, [0, 0])
            entry[0] += 1
            entry[1] += max(0, int(row["end"]) - int(row["start"]))
    return {k: (v[0], v[1]) for k, v in stats.items()}


async def identify(
    people: list[dict],
    rows: list[dict],
    *,
    wav: Path | None,
    f0_mapping: dict[int, int],
    manual: dict[int, int] | None = None,
) -> tuple[dict[int, int], list[dict[str, Any]], str]:
    """Return (character -> role mapping, character summaries, engine label)."""
    manual = manual or {}
    model_out = await run_gender_model(wav, people) if wav is not None and people else None
    model_people = (model_out or {}).get("people") or {}
    engine = METHOD_GENDER_MODEL if model_people else METHOD_F0

    embeddings: dict[int, np.ndarray] = {}
    if wav is not None and people:
        try:
            embeddings = await asyncio.to_thread(character_embeddings, wav, people)
        except (OSError, wave.Error, ValueError):
            embeddings = {}

    stats = _line_stats(rows)
    characters: dict[int, dict[str, Any]] = {}
    for person in people:
        cid = int(person["id"])
        lines, duration = stats.get(cid, (0, int(person.get("duration") or 0)))
        prob = None
        entry = model_people.get(str(cid)) or model_people.get(cid)
        if isinstance(entry, dict) and isinstance(entry.get("probMale"), (int, float)):
            prob = float(entry["probMale"])
        role, confidence, method = decide_gender(int(f0_mapping.get(cid, 0) or 0), prob)
        if cid in manual:
            role, confidence, method = manual[cid], 1.0, METHOD_MANUAL
        characters[cid] = {
            "role": role,
            "confidence": confidence,
            "method": method,
            "probMale": None if prob is None else round(prob, 3),
            "lineCount": lines,
            "durationMs": max(duration, int(person.get("duration") or 0)),
            "rare": lines < RARE_LINE_COUNT or duration < RARE_DURATION_MS,
            "cluster": cid,
            "borrowedFrom": None,
        }
    if embeddings:
        for cid, cluster in cluster_characters(embeddings).items():
            if cid in characters:
                characters[cid]["cluster"] = cluster
        borrow_roles(
            {k: v for k, v in characters.items() if v["method"] != METHOD_MANUAL},
            embeddings,
        )
        # Manual choices are anchors too: run once more so rare characters can borrow from them.
        borrow_roles(characters, embeddings)

    mapping = {cid: c["role"] for cid, c in characters.items()}
    summaries = [
        {
            "id": cid,
            "gender": {1: "male", 2: "female"}.get(c["role"]),
            "genderConfidence": round(float(c["confidence"]), 3),
            "genderMethod": c["method"],
            "probMale": c["probMale"],
            "lineCount": c["lineCount"],
            "durationMs": c["durationMs"],
            "rare": c["rare"],
            "cluster": c["cluster"],
            "borrowedFrom": c["borrowedFrom"],
        }
        for cid, c in sorted(characters.items())
    ]
    return mapping, summaries, engine
