"""Multi-language subtitle font resolution and bundled `fontsdir` discovery for Step 4 render."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct

from backend.app.core.config import settings
from backend.app.core.config import ROOT_DIR

_FONT_EXTENSIONS: frozenset[str] = frozenset({".ttf", ".otf", ".ttc"})

# Canonical ASS Fontname per market code / language family.
_MARKET_CODE_FONTS: dict[str, str] = {
    "KR": "Noto Sans KR",
    "KO": "Noto Sans KR",
    "JP": "Noto Sans JP",
    "JA": "Noto Sans JP",
    "TH": "Noto Sans Thai",
    "AR": "Noto Sans Arabic",
    "SA": "Noto Sans Arabic",
    "EG": "Noto Sans Arabic",
    "AE": "Noto Sans Arabic",
    "HI": "Noto Sans Devanagari",
    "IN": "Noto Sans Devanagari",
    "VI": "Be Vietnam Pro",
    "VN": "Be Vietnam Pro",
    "ZH": "Noto Sans SC",
    "CN": "Noto Sans SC",
    "TW": "Noto Sans TC",
    "HK": "Noto Sans TC",
    "KH": "Noto Sans Khmer",
    "KM": "Noto Sans Khmer",
}

_LANGUAGE_KEYWORD_FONTS: tuple[tuple[str, str], ...] = (
    ("korean", "Noto Sans KR"),
    ("han quoc", "Noto Sans KR"),
    ("japanese", "Noto Sans JP"),
    ("nhat", "Noto Sans JP"),
    ("thai", "Noto Sans Thai"),
    ("arabic", "Noto Sans Arabic"),
    ("hindi", "Noto Sans Devanagari"),
    ("vietnam", "Be Vietnam Pro"),
    ("tieng viet", "Be Vietnam Pro"),
    ("chinese", "Noto Sans SC"),
    ("mandarin", "Noto Sans SC"),
    ("khmer", "Noto Sans Khmer"),
    ("campuchia", "Noto Sans Khmer"),
)

DEFAULT_SUBTITLE_FONT = "Noto Sans"


@dataclass(frozen=True, slots=True)
class BundledFontSpec:
    """One bundled subtitle font (SIL OFL 1.1) and the language groups it covers."""

    family: str
    file_name: str
    languages: tuple[str, ...]
    sha256: str
    url: str


_NOTO_HINTED = "https://github.com/notofonts/notofonts.github.io/raw/main/fonts"
_NOTO_CJK = "https://github.com/notofonts/noto-cjk/raw/main/Sans/SubsetOTF"

# Pinned manifest used by `scripts/fetch_fonts.py` and the render capability coverage report.
BUNDLED_FONT_MANIFEST: tuple[BundledFontSpec, ...] = (
    BundledFontSpec(
        "Be Vietnam Pro", "BeVietnamPro-Bold.ttf", ("vi",),
        "7f738fe5c43c8872807b20e2d30d42163618de8a4daf7f48a939adac32c16847",
        "https://github.com/google/fonts/raw/main/ofl/bevietnampro/BeVietnamPro-Bold.ttf",
    ),
    BundledFontSpec(
        "Noto Sans", "NotoSans-Bold.ttf", ("latin", "cyrillic", "greek"),
        "1df075a380fc7cb898acf64c1f7b3b4dd780de3caa860178bf929de35817a913",
        f"{_NOTO_HINTED}/NotoSans/hinted/ttf/NotoSans-Bold.ttf",
    ),
    BundledFontSpec(
        "Noto Sans KR", "NotoSansKR-Bold.otf", ("ko",),
        "5a6ceb287ed2fc6cfc6213144ebea68cbd94b20fc9eb873d8486493bf02d9bda",
        f"{_NOTO_CJK}/KR/NotoSansKR-Bold.otf",
    ),
    BundledFontSpec(
        "Noto Sans JP", "NotoSansJP-Bold.otf", ("ja",),
        "1b0edfb500b73a4fa8a4fcaae1bbbd403994e08e73e3e0da37e70d3853f42c5f",
        f"{_NOTO_CJK}/JP/NotoSansJP-Bold.otf",
    ),
    BundledFontSpec(
        "Noto Sans SC", "NotoSansSC-Bold.otf", ("zh-Hans",),
        "c6cb5a93abaa9edc8ee7463b7ebb7f42d618d40e6ed2f7a5371c97b0b64767c0",
        f"{_NOTO_CJK}/SC/NotoSansSC-Bold.otf",
    ),
    BundledFontSpec(
        "Noto Sans TC", "NotoSansTC-Bold.otf", ("zh-Hant",),
        "55420b259eb119bf5f2a0aadba10cf9d736c12d64ab93e78546d69ef5f43558b",
        f"{_NOTO_CJK}/TC/NotoSansTC-Bold.otf",
    ),
    BundledFontSpec(
        "Noto Sans Thai", "NotoSansThai-Bold.ttf", ("th",),
        "2ac6c6e8a478e23b15f76e4894af1fa2210f8f350e4e6e54aad530bec03efbfb",
        f"{_NOTO_HINTED}/NotoSansThai/hinted/ttf/NotoSansThai-Bold.ttf",
    ),
    BundledFontSpec(
        "Noto Sans Khmer", "NotoSansKhmer-Bold.ttf", ("km",),
        "17e5bb518c0ea3d998d42bf920d0771a79dc6f3c12c5d9f3c122c7e6c8ce3076",
        f"{_NOTO_HINTED}/NotoSansKhmer/hinted/ttf/NotoSansKhmer-Bold.ttf",
    ),
    BundledFontSpec(
        "Noto Sans Arabic", "NotoSansArabic-Bold.ttf", ("ar",),
        "4e5462d2e8be880317b9f49b5b2da109ddb6a3563d91cc604b67f3535832a555",
        f"{_NOTO_HINTED}/NotoSansArabic/hinted/ttf/NotoSansArabic-Bold.ttf",
    ),
    BundledFontSpec(
        "Noto Sans Devanagari", "NotoSansDevanagari-Bold.ttf", ("hi",),
        "6a09c8d797cfc803d32cdc731e809424d74cbaff59f503de34ade421a08e5bc2",
        f"{_NOTO_HINTED}/NotoSansDevanagari/hinted/ttf/NotoSansDevanagari-Bold.ttf",
    ),
)

_NAME_ID_FAMILY = 1
_NAME_ID_TYPO_FAMILY = 16
_family_cache: dict[tuple[str, int, float], frozenset[str]] = {}


def read_font_family_names(path: Path) -> frozenset[str]:
    """Read family names (name IDs 1 and 16) from a TTF/OTF `name` table without fontTools.

    Returns an empty set for unreadable or non-sfnt files. For `.ttc` only the first face is read.
    """
    try:
        stat = path.stat()
    except OSError:
        return frozenset()
    cache_key = (str(path), stat.st_size, stat.st_mtime)
    cached = _family_cache.get(cache_key)
    if cached is not None:
        return cached

    names: set[str] = set()
    try:
        with path.open("rb") as fh:
            head = fh.read(12)
            base = 0
            if head[:4] == b"ttcf":
                fh.seek(12)
                base = struct.unpack(">I", fh.read(4))[0]
                fh.seek(base)
                head = fh.read(12)
            if len(head) < 12:
                raise ValueError("truncated sfnt header")
            num_tables = struct.unpack(">H", head[4:6])[0]
            name_offset = None
            for _ in range(min(num_tables, 512)):
                rec = fh.read(16)
                if len(rec) < 16:
                    break
                if rec[:4] == b"name":
                    name_offset = struct.unpack(">I", rec[8:12])[0]
                    break
            if name_offset is not None:
                fh.seek(name_offset)
                _fmt, count, string_offset = struct.unpack(">HHH", fh.read(6))
                records = [struct.unpack(">HHHHHH", fh.read(12)) for _ in range(min(count, 4096))]
                for platform_id, encoding_id, _lang, name_id, length, offset in records:
                    if name_id not in (_NAME_ID_FAMILY, _NAME_ID_TYPO_FAMILY):
                        continue
                    fh.seek(name_offset + string_offset + offset)
                    raw = fh.read(length)
                    if platform_id in (0, 3):
                        value = raw.decode("utf-16-be", errors="ignore")
                    elif platform_id == 1 and encoding_id == 0:
                        value = raw.decode("latin-1", errors="ignore")
                    else:
                        continue
                    value = value.strip()
                    if value:
                        names.add(value)
    except (OSError, ValueError, struct.error):
        names = set()

    result = frozenset(names)
    _family_cache[cache_key] = result
    return result


def installed_font_families(fonts_dir: Path | None = None) -> dict[str, str]:
    """Map family name -> font file name for every font in the active fonts directory."""
    directory = fonts_dir if fonts_dir is not None else resolve_fonts_dir()
    if directory is None:
        return {}
    families: dict[str, str] = {}
    try:
        entries = sorted(directory.iterdir())
    except OSError:
        return {}
    for entry in entries:
        if entry.is_file() and entry.suffix.lower() in _FONT_EXTENSIONS:
            for family in read_font_family_names(entry):
                families.setdefault(family, entry.name)
    return families


def describe_font_coverage(fonts_dir: Path | None = None) -> list[dict[str, object]]:
    """Report, for each language group of the manifest, whether its subtitle font is installed."""
    families = installed_font_families(fonts_dir)
    return [
        {
            "family": spec.family,
            "languages": list(spec.languages),
            "installed": spec.family in families,
            "fileName": families.get(spec.family),
        }
        for spec in BUNDLED_FONT_MANIFEST
    ]


def default_fonts_dir() -> Path:
    """Return the built-in backend/assets/fonts directory."""
    return ROOT_DIR / "backend" / "assets" / "fonts"


def resolve_fonts_dir() -> Path | None:
    """Return the active fonts directory if it contains at least one font file."""
    override = (getattr(settings, "RENDER_FONTS_DIR", "") or "").strip()
    candidates = [Path(override)] if override else []
    candidates.append(default_fonts_dir())
    for directory in candidates:
        try:
            resolved = directory.resolve()
            if not resolved.is_dir():
                continue
            for entry in resolved.iterdir():
                if entry.is_file() and entry.suffix.lower() in _FONT_EXTENSIONS:
                    return resolved
        except OSError:
            continue
    return None


def list_bundled_fonts() -> list[str]:
    """Return sorted filenames of bundled font files available for FFmpeg libass."""
    fonts_dir = resolve_fonts_dir()
    if fonts_dir is None:
        return []
    try:
        return sorted(
            entry.name
            for entry in fonts_dir.iterdir()
            if entry.is_file() and entry.suffix.lower() in _FONT_EXTENSIONS
        )
    except OSError:
        return []


def resolve_font_for_market(
    market_code: str | None = None,
    target_language: str | None = None,
    font_override: str | None = None,
) -> str:
    """Choose the best ASS Fontname for the given market code / target language."""
    if font_override and font_override.strip():
        return font_override.strip()[:80]
    code = (market_code or "").strip().upper()
    if code in _MARKET_CODE_FONTS:
        return _MARKET_CODE_FONTS[code]
    prefix = code.split("-", 1)[0].split("_", 1)[0]
    if prefix in _MARKET_CODE_FONTS:
        return _MARKET_CODE_FONTS[prefix]
    lang = (target_language or "").strip().lower()
    if lang:
        for keyword, font_name in _LANGUAGE_KEYWORD_FONTS:
            if keyword in lang:
                return font_name
    return DEFAULT_SUBTITLE_FONT
