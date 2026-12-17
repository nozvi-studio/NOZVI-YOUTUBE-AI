# Bundled Subtitle Fonts for FFmpeg libass (`fontsdir`)

Step 4 burns subtitles with the ASS `Fontname` chosen by `backend/app/modules/render/render_fonts.py`
(`resolve_font_for_market`). When this directory (or `RENDER_FONTS_DIR`) contains font files,
`video_renderer.py` passes `fontsdir='<path>'` to FFmpeg's `ass=` filter so rendering is identical
on Windows and Linux and never shows missing-glyph boxes.

| File | Family (ASS `Fontname`) | Markets / languages |
| :--- | :--- | :--- |
| `BeVietnamPro-Bold.ttf` | Be Vietnam Pro | `VI`, `VN` |
| `NotoSans-Bold.ttf` | Noto Sans | Latin / Cyrillic / Greek default (`EN`, `PH`, `ID`, `ES`, `FR`, `DE`, `PT`, `RU`, ...) |
| `NotoSansKR-Bold.otf` | Noto Sans KR | `KR`, `KO` |
| `NotoSansJP-Bold.otf` | Noto Sans JP | `JP`, `JA` |
| `NotoSansSC-Bold.otf` | Noto Sans SC | `ZH`, `CN` |
| `NotoSansTC-Bold.otf` | Noto Sans TC | `TW`, `HK` |
| `NotoSansThai-Bold.ttf` | Noto Sans Thai | `TH` |
| `NotoSansKhmer-Bold.ttf` | Noto Sans Khmer | `KH`, `KM` |
| `NotoSansArabic-Bold.ttf` | Noto Sans Arabic | `AR`, `SA`, `EG`, `AE` |
| `NotoSansDevanagari-Bold.ttf` | Noto Sans Devanagari | `HI`, `IN` |

All files are SIL Open Font License 1.1 (texts in `licenses/`). Sources and SHA-256 checksums are
pinned in `render_fonts.BUNDLED_FONT_MANIFEST`.

- Verify: `python scripts/fetch_fonts.py --check`
- Restore missing or corrupted files: `python scripts/fetch_fonts.py`
- Runtime coverage (family names read from each file's `name` table):
  `GET /api/v1/render/capabilities` -> `fontCoverage`
