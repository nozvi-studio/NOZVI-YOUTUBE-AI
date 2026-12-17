"""Download the pinned subtitle font set into backend/assets/fonts/ with SHA-256 verification.

Usage:
    python scripts/fetch_fonts.py            # download only missing or corrupted fonts
    python scripts/fetch_fonts.py --force    # re-download every font
    python scripts/fetch_fonts.py --check    # verify only, exit 1 if anything is missing/corrupted

All fonts are licensed under the SIL Open Font License 1.1 (see backend/assets/fonts/licenses/).
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import sys
import tempfile
import urllib.request

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from backend.app.modules.render.render_fonts import BUNDLED_FONT_MANIFEST, default_fonts_dir  # noqa: E402

USER_AGENT = "nozvi-font-fetch/1.0"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, destination: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as resp, destination.open("wb") as out:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="re-download every font")
    parser.add_argument("--check", action="store_true", help="verify only, do not download")
    args = parser.parse_args()

    target_dir = default_fonts_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    failures = 0

    for spec in BUNDLED_FONT_MANIFEST:
        dest = target_dir / spec.file_name
        if dest.is_file() and not args.force and _sha256(dest) == spec.sha256:
            print(f"[ok]   {spec.file_name} ({spec.family})")
            continue
        if args.check:
            state = "corrupted" if dest.is_file() else "missing"
            print(f"[fail] {spec.file_name} is {state}")
            failures += 1
            continue
        with tempfile.NamedTemporaryFile(dir=target_dir, suffix=".part", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            _download(spec.url, tmp_path)
            actual = _sha256(tmp_path)
            if actual != spec.sha256:
                print(f"[fail] {spec.file_name}: checksum mismatch ({actual})")
                failures += 1
                continue
            tmp_path.replace(dest)
            print(f"[get]  {spec.file_name} ({spec.family})")
        except OSError as exc:
            print(f"[fail] {spec.file_name}: {exc}")
            failures += 1
        finally:
            tmp_path.unlink(missing_ok=True)

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
