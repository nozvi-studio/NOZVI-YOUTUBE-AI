"""Built-in OmniVoice reference voice catalog backed by voices/omnivoice/ and voices/voice_speed.json."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from backend.app.core.config import settings

CATALOG_PREFIX = "catalog/omnivoice/"

LANGUAGE_LABELS_VI: dict[str, str] = {
    "ar": "Tiếng Ả Rập",
    "en": "Tiếng Anh",
    "es": "Tiếng Tây Ban Nha",
    "fil": "Tiếng Tagalog (Philippines)",
    "fr": "Tiếng Pháp",
    "hi": "Tiếng Hindi",
    "id": "Tiếng Indonesia",
    "ja": "Tiếng Nhật",
    "ko": "Tiếng Hàn",
    "ru": "Tiếng Nga",
    "th": "Tiếng Thái",
    "tr": "Tiếng Thổ Nhĩ Kỳ",
    "vi": "Tiếng Việt",
}

_MARKET_CODE_TO_LANG: dict[str, str] = {
    "AR": "ar",
    "SA": "ar",
    "AE": "ar",
    "EG": "ar",
    "EN": "en",
    "US": "en",
    "UK": "en",
    "GB": "en",
    "AU": "en",
    "CA": "en",
    "ES": "es",
    "MX": "es",
    "LATAM": "es",
    "PH": "fil",
    "FIL": "fil",
    "TL": "fil",
    "FR": "fr",
    "HI": "hi",
    "IN": "hi",
    "ID": "id",
    "JP": "ja",
    "JA": "ja",
    "KR": "ko",
    "KO": "ko",
    "RU": "ru",
    "TH": "th",
    "TR": "tr",
    "VN": "vi",
    "VI": "vi",
}

_LANGUAGE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("vi", ("viet", "tieng viet", "vietnamese")),
    ("fil", ("tagalog", "filipino", "philippines", "philippin")),
    ("ko", ("han", "korean", "korea")),
    ("ja", ("nhat", "japanese", "japan")),
    ("th", ("thai", "thailand")),
    ("id", ("indonesia", "indonesian", "bahasa")),
    ("en", ("anh", "english", "my", "usa", "uk")),
    ("es", ("tay ban nha", "spanish", "espanol", "spain", "mexico", "latam")),
    ("fr", ("phap", "french", "francais", "france")),
    ("ar", ("a rap", "arabic", "arab")),
    ("hi", ("hindi", "an do", "india")),
    ("ru", ("nga", "russian", "russia")),
    ("tr", ("tho nhi ky", "turkish", "turkey", "turkiye")),
)

_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")


@dataclass(frozen=True)
class CatalogVoice:
    lang: str
    voice_id: str
    gender: str  # "male" | "female"
    label: str
    style: str
    recommended: bool
    ref_text: str
    wav_filename: str
    wav_path: Path
    relative_path: str
    duration_seconds: float | None
    cps: float | None
    cer_mean_pct: float | None
    seed: int | None


_catalog_cache_root: str | None = None
_catalog_cache: dict[tuple[str, str], CatalogVoice] = {}


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    return stripped.replace("đ", "d").replace("Đ", "D").lower().strip()


def catalog_root() -> Path:
    return Path(settings.VOICES_CATALOG_DIR).resolve()


def omnivoice_catalog_root() -> Path:
    return catalog_root() / "omnivoice"


def clear_catalog_cache() -> None:
    global _catalog_cache_root, _catalog_cache
    _catalog_cache_root = None
    _catalog_cache = {}


def _load_speed_map(root: Path) -> dict[str, dict[str, object]]:
    speed_path = root / "voice_speed.json"
    if not speed_path.is_file():
        return {}
    try:
        payload = json.loads(speed_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    voices = payload.get("voices")
    return voices if isinstance(voices, dict) else {}


def _ensure_loaded() -> dict[tuple[str, str], CatalogVoice]:
    global _catalog_cache_root, _catalog_cache
    root = catalog_root()
    root_str = str(root)
    if _catalog_cache_root == root_str and _catalog_cache:
        return _catalog_cache

    omni_dir = root / "omnivoice"
    entries: dict[tuple[str, str], CatalogVoice] = {}
    if not omni_dir.is_dir():
        _catalog_cache_root = root_str
        _catalog_cache = entries
        return entries

    speed_map = _load_speed_map(root)

    for lang_dir in sorted(omni_dir.iterdir()):
        if not lang_dir.is_dir():
            continue
        lang = lang_dir.name.strip().lower()
        if not _SAFE_SEGMENT_RE.match(lang):
            continue
        meta_path = lang_dir / "voices.json"
        if not meta_path.is_file():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        voices_obj = meta.get("voices")
        if not isinstance(voices_obj, dict):
            continue

        for voice_id, info in voices_obj.items():
            if not isinstance(info, dict) or not _SAFE_SEGMENT_RE.match(str(voice_id)):
                continue
            gender = str(info.get("gender") or "").strip().lower()
            if gender not in ("male", "female"):
                continue
            wav_name = str(info.get("wav") or f"{voice_id}.wav").strip()
            if not _SAFE_SEGMENT_RE.match(wav_name):
                continue
            wav_path = (lang_dir / wav_name).resolve()
            if omni_dir not in wav_path.parents or not wav_path.is_file():
                continue

            speed_key = f"omnivoice/{lang}/{voice_id}"
            speed_info = speed_map.get(speed_key) or {}
            raw_cps = speed_info.get("cps")
            cps = round(float(raw_cps), 2) if isinstance(raw_cps, (int, float)) else None
            raw_cer = speed_info.get("cer_mean_pct")
            cer_mean = (
                round(float(raw_cer), 2)
                if isinstance(raw_cer, (int, float))
                else None
            )
            raw_ref_s = info.get("ref_s")
            dur = (
                round(float(raw_ref_s), 2)
                if isinstance(raw_ref_s, (int, float))
                else None
            )
            raw_seed = info.get("seed")
            seed = int(raw_seed) if isinstance(raw_seed, int) else None

            entries[(lang, str(voice_id))] = CatalogVoice(
                lang=lang,
                voice_id=str(voice_id),
                gender=gender,
                label=str(info.get("label") or voice_id).strip(),
                style=str(info.get("style") or "").strip().lower(),
                recommended=bool(info.get("recommended", False)),
                ref_text=str(info.get("text") or "").strip(),
                wav_filename=wav_name,
                wav_path=wav_path,
                relative_path=f"{CATALOG_PREFIX}{lang}/{wav_name}",
                duration_seconds=dur,
                cps=cps,
                cer_mean_pct=cer_mean,
                seed=seed,
            )

    _catalog_cache_root = root_str
    _catalog_cache = entries
    return entries


def language_of_market_code(market_code: str | None) -> str | None:
    return _MARKET_CODE_TO_LANG.get((market_code or "").strip().upper())


def resolve_catalog_language(
    market_code: str | None = None,
    target_language: str | None = None,
) -> str | None:
    """Resolve a market code or target language display name into a catalog language code."""
    entries = _ensure_loaded()
    available_langs = {lang for (lang, _vid) in entries.keys()}
    if not available_langs:
        return None

    code_upper = (market_code or "").strip().upper()
    if code_upper in _MARKET_CODE_TO_LANG:
        mapped = _MARKET_CODE_TO_LANG[code_upper]
        if mapped in available_langs:
            return mapped

    lang_norm = _strip_accents(target_language or "")
    if lang_norm in available_langs:
        return lang_norm

    for lang_code, keywords in _LANGUAGE_KEYWORDS:
        if lang_code not in available_langs:
            continue
        if any(kw in lang_norm for kw in keywords):
            return lang_code

    return None


def list_catalog_languages() -> list[dict[str, str]]:
    entries = _ensure_loaded()
    langs = sorted({lang for (lang, _vid) in entries.keys()})
    return [
        {"code": lang, "label": LANGUAGE_LABELS_VI.get(lang, lang.upper())}
        for lang in langs
    ]


def list_catalog_voices(
    *,
    lang: str | None = None,
    gender: str | None = None,
) -> list[CatalogVoice]:
    entries = _ensure_loaded()
    lang_filter = lang.strip().lower() if lang else None
    gender_filter = gender.strip().lower() if gender else None
    results: list[CatalogVoice] = []
    for voice in entries.values():
        if lang_filter and voice.lang != lang_filter:
            continue
        if gender_filter and voice.gender != gender_filter:
            continue
        results.append(voice)
    results.sort(
        key=lambda v: (
            v.lang,
            0 if v.gender == "male" else 1,
            0 if v.recommended else 1,
            v.label.lower(),
            v.voice_id.lower(),
        )
    )
    return results


def get_catalog_voice(lang: str, voice_id: str) -> CatalogVoice | None:
    entries = _ensure_loaded()
    return entries.get((lang.strip().lower(), voice_id.strip()))


def get_recommended_voice(lang: str | None, gender: str) -> CatalogVoice | None:
    """Return the recommended (or first available) catalog voice for (lang, gender)."""
    if not lang:
        return None
    voices = list_catalog_voices(lang=lang, gender=gender)
    if not voices:
        return None
    for v in voices:
        if v.recommended:
            return v
    return voices[0]


def resolve_catalog_sample_file(relative_path: str | None) -> Path | None:
    """Resolve a `catalog/omnivoice/<lang>/<wav>` path safely inside VOICES_CATALOG_DIR."""
    cleaned = (relative_path or "").strip().replace("\\", "/")
    if not cleaned.startswith(CATALOG_PREFIX):
        return None
    remainder = cleaned[len(CATALOG_PREFIX) :]
    parts = remainder.split("/")
    if len(parts) != 2 or not all(_SAFE_SEGMENT_RE.match(p) for p in parts):
        return None
    omni_dir = omnivoice_catalog_root()
    candidate = (omni_dir / parts[0] / parts[1]).resolve()
    if omni_dir not in candidate.parents:
        return None
    return candidate if candidate.is_file() else None


def find_voice_by_relative_path(relative_path: str | None) -> CatalogVoice | None:
    cleaned = (relative_path or "").strip().replace("\\", "/")
    if not cleaned.startswith(CATALOG_PREFIX):
        return None
    entries = _ensure_loaded()
    for voice in entries.values():
        if voice.relative_path == cleaned:
            return voice
    return None


def stable_seed_for_voice(
    *,
    explicit_seed: int | None = None,
    ref_hash: str | None = None,
    role: str = "male",
) -> int:
    """Return a deterministic positive 31-bit integer seed for consistent OmniVoice synthesis."""
    if explicit_seed is not None and explicit_seed > 0:
        return int(explicit_seed) & 0x7FFFFFFF
    basis = f"omnivoice:{role}:{(ref_hash or 'default').strip()}"
    digest = hashlib.sha256(basis.encode("utf-8")).digest()
    value = int.from_bytes(digest[:4], "big") & 0x7FFFFFFF
    return value if value > 0 else 42


def serialize_catalog_voice(voice: CatalogVoice) -> dict[str, object]:
    return {
        "lang": voice.lang,
        "langLabel": LANGUAGE_LABELS_VI.get(voice.lang, voice.lang.upper()),
        "voiceId": voice.voice_id,
        "gender": voice.gender,
        "label": voice.label,
        "style": voice.style,
        "recommended": voice.recommended,
        "refText": voice.ref_text,
        "durationSeconds": voice.duration_seconds,
        "cps": voice.cps,
        "cerMeanPct": voice.cer_mean_pct,
        "seed": voice.seed,
    }
