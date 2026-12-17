"""Target-language identity for Step 2 translation and a script check on each translated batch.

The translation prompt is written in Vietnamese, so a model sometimes answers a whole batch
in Vietnamese. The check below catches that before a batch is cached or saved.
"""

from dataclasses import dataclass
import re
import unicodedata

_MARKET_CODE_TO_LANG: dict[str, str] = {
    "KR": "ko", "KO": "ko",
    "JP": "ja", "JA": "ja",
    "TH": "th",
    "RU": "ru",
    "HI": "hi", "IN": "hi",
    "AR": "ar", "SA": "ar", "AE": "ar", "EG": "ar",
    "VN": "vi", "VI": "vi",
    "US": "en", "GB": "en", "UK": "en", "AU": "en", "CA": "en", "EN": "en",
    "ES": "es", "MX": "es", "LATAM": "es",
    "ID": "id", "PH": "fil", "FIL": "fil", "TL": "fil",
    "FR": "fr", "TR": "tr", "DE": "de", "BR": "pt", "PT": "pt",
}

_LANGUAGE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("vi", ("tieng viet", "vietnamese")),
    ("ko", ("tieng han", "korean")),
    ("ja", ("tieng nhat", "japanese")),
    ("th", ("tieng thai", "thai")),
    ("ru", ("tieng nga", "russian")),
    ("hi", ("hindi",)),
    ("ar", ("a rap", "arabic")),
)

# Letters a cue must contain to count as written in the target script.
_SCRIPT_PATTERNS: dict[str, re.Pattern[str]] = {
    "ko": re.compile(r"[\uac00-\ud7a3\u1100-\u11ff\u3130-\u318f]"),
    "ja": re.compile(r"[\u3040-\u30ff]"),
    "th": re.compile(r"[\u0e00-\u0e7f]"),
    "ru": re.compile(r"[\u0400-\u04ff]"),
    "hi": re.compile(r"[\u0900-\u097f]"),
    "ar": re.compile(r"[\u0600-\u06ff]"),
}

# Letters only Vietnamese uses among Latin-script languages.
_VIETNAMESE_LETTERS = re.compile(
    "[ăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]"
)
_LETTER = re.compile(r"[^\W\d_]")
_MIN_LETTERS = 2
# Share of checked cues allowed outside the target script (names, interjections, "Ding!").
_MAX_WRONG_SHARE = 0.5


@dataclass(frozen=True, slots=True)
class TargetLanguage:
    name: str
    code: str | None


def _fold(text: str) -> str:
    stripped = "".join(
        ch for ch in unicodedata.normalize("NFD", text) if unicodedata.category(ch) != "Mn"
    )
    return stripped.replace("đ", "d").replace("Đ", "D").lower().strip()


def resolve_target_language(market_code: str | None, target_language: str | None) -> TargetLanguage:
    """Market code first, then the display name (e.g. "Tiếng Hàn", "Korean")."""
    name = (target_language or "").strip()
    code = _MARKET_CODE_TO_LANG.get((market_code or "").strip().upper())
    if code is None and name:
        folded = _fold(name)
        code = next(
            (lang for lang, words in _LANGUAGE_KEYWORDS if any(w in folded for w in words)),
            None,
        )
    return TargetLanguage(name=name, code=code)


def batch_language_mismatch(texts: list[str], target: TargetLanguage) -> bool:
    """True when most cues of a batch are not written in the target language.

    Script languages (Korean, Thai...) need their own letters; every other non-Vietnamese
    target must not carry Vietnamese-only letters. A Vietnamese target is never flagged.
    """
    if target.code == "vi" or (target.code is None and not target.name):
        return False
    checked = [t for t in texts if len(_LETTER.findall(t)) >= _MIN_LETTERS]
    if not checked:
        return False
    script = _SCRIPT_PATTERNS.get(target.code or "")
    if script is not None:
        wrong = sum(1 for t in checked if not script.search(t))
    else:
        wrong = sum(1 for t in checked if _VIETNAMESE_LETTERS.search(t.lower()))
    return wrong / len(checked) > _MAX_WRONG_SHARE
