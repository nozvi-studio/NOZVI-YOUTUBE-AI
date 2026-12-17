# Project-Local FFmpeg / FFprobe Directory

This directory holds project-local `ffmpeg` and `ffprobe` binaries (ignored by git).

The backend resolves media binaries in this order:
1. Explicit `FFMPEG_PATH` / `FFPROBE_PATH` environment variables (if set and valid).
2. Project-local binaries in `tools/ffmpeg/` (`ffmpeg.exe`/`ffprobe.exe` on Windows, `ffmpeg`/`ffprobe` on Linux/macOS).
3. Fallback to `ffmpeg` / `ffprobe` on the system `PATH`.

## Setup

Run the helper script from the repository root:

```bash
python scripts/setup_ffmpeg.py
```

- By default, if `ffmpeg` and `ffprobe` are already installed on your system `PATH`, the script copies them into `tools/ffmpeg/`.
- To force downloading the official Windows release essentials build from `gyan.dev` (with SHA-256 verification), run:

```bash
python scripts/setup_ffmpeg.py --download
```
