"""Populate project-local tools/ffmpeg/ with ffmpeg and ffprobe binaries.

Default behavior:
1. If ffmpeg and ffprobe already exist in tools/ffmpeg/ (unless --force), do nothing.
2. Copy ffmpeg and ffprobe from OS PATH when both are available (unless --download).
3. On Windows, download gyan.dev ffmpeg-release-essentials.zip, verify SHA-256,
   and extract only ffmpeg.exe and ffprobe.exe into tools/ffmpeg/.
"""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import platform
import shutil
import sys
import tempfile
import urllib.request
import zipfile

ROOT_DIR = Path(__file__).resolve().parent.parent
TARGET_DIR = ROOT_DIR / "tools" / "ffmpeg"

GYAN_ZIP_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
GYAN_SHA256_URL = (
    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip.sha256"
)


def _binary_names() -> tuple[str, str]:
    if platform.system().lower() == "windows":
        return ("ffmpeg.exe", "ffprobe.exe")
    return ("ffmpeg", "ffprobe")


def _copy_from_path(target_dir: Path, force: bool = False) -> bool:
    ffmpeg_name, ffprobe_name = _binary_names()
    src_ffmpeg = shutil.which("ffmpeg")
    src_ffprobe = shutil.which("ffprobe")
    if not src_ffmpeg or not src_ffprobe:
        return False

    target_dir.mkdir(parents=True, exist_ok=True)
    for src, dst_name in ((src_ffmpeg, ffmpeg_name), (src_ffprobe, ffprobe_name)):
        dst = target_dir / dst_name
        src_path = Path(src).resolve()
        if dst.exists() and dst.resolve() == src_path:
            print(f"[skip] {dst} already points to source binary")
            continue
        if dst.exists() and not force:
            print(f"[skip] {dst} already exists (use --force to overwrite)")
            continue
        shutil.copy2(src_path, dst)
        print(f"[ok] Copied {src_path} -> {dst}")
    return True


def _download_file(url: str, destination: Path) -> None:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "NOZVI-Studio-FFmpeg-Setup/1.0"},
    )
    with urllib.request.urlopen(req, timeout=180) as response, destination.open(
        "wb"
    ) as out:
        shutil.copyfileobj(response, out)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def _download_windows_essentials(target_dir: Path, force: bool = False) -> None:
    if platform.system().lower() != "windows":
        raise RuntimeError(
            "Automatic download is only supported on Windows. "
            "Install ffmpeg via your OS package manager (apt/brew) and rerun."
        )

    ffmpeg_name, ffprobe_name = _binary_names()
    target_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="nozvi-ffmpeg-") as tmp:
        tmp_dir = Path(tmp)
        zip_path = tmp_dir / "ffmpeg-release-essentials.zip"
        sha_path = tmp_dir / "ffmpeg-release-essentials.zip.sha256"

        print(f"[download] Fetching checksum from {GYAN_SHA256_URL}")
        _download_file(GYAN_SHA256_URL, sha_path)
        expected_sha = sha_path.read_text(encoding="utf-8").strip().split()[0].lower()
        if len(expected_sha) != 64:
            raise RuntimeError(f"Unexpected SHA-256 format: {expected_sha!r}")

        print(f"[download] Fetching archive from {GYAN_ZIP_URL}")
        _download_file(GYAN_ZIP_URL, zip_path)

        actual_sha = _sha256_file(zip_path)
        if actual_sha != expected_sha:
            raise RuntimeError(
                f"SHA-256 mismatch: expected {expected_sha}, got {actual_sha}"
            )
        print(f"[ok] Verified SHA-256: {actual_sha}")

        wanted = {ffmpeg_name.lower(): ffmpeg_name, ffprobe_name.lower(): ffprobe_name}
        extracted: set[str] = set()
        with zipfile.ZipFile(zip_path, "r") as archive:
            for member in archive.infolist():
                if member.is_dir():
                    continue
                base = Path(member.filename).name.lower()
                if base not in wanted:
                    continue
                dst = target_dir / wanted[base]
                if dst.exists() and not force:
                    print(f"[skip] {dst} already exists (use --force to overwrite)")
                    extracted.add(base)
                    continue
                with archive.open(member, "r") as src_stream, dst.open("wb") as out:
                    shutil.copyfileobj(src_stream, out)
                print(f"[ok] Extracted {dst}")
                extracted.add(base)

        missing = set(wanted.keys()) - extracted
        if missing:
            raise RuntimeError(f"Missing expected binaries in archive: {sorted(missing)}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Populate tools/ffmpeg/ with ffmpeg and ffprobe binaries."
    )
    parser.add_argument(
        "--download",
        action="store_true",
        help="Download official Windows release essentials build instead of copying from PATH.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing binaries in tools/ffmpeg/.",
    )
    args = parser.parse_args()

    ffmpeg_name, ffprobe_name = _binary_names()
    existing_ffmpeg = TARGET_DIR / ffmpeg_name
    existing_ffprobe = TARGET_DIR / ffprobe_name
    if (
        not args.force
        and not args.download
        and existing_ffmpeg.is_file()
        and existing_ffprobe.is_file()
    ):
        print(f"[ok] Project-local binaries already ready in {TARGET_DIR}")
        return 0

    if not args.download:
        if _copy_from_path(TARGET_DIR, force=args.force):
            return 0
        print("[info] ffmpeg/ffprobe not found on PATH; falling back to download.")

    try:
        _download_windows_essentials(TARGET_DIR, force=args.force)
    except Exception as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
