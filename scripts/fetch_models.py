"""Download pinned AI model snapshots into models/ and verify them with SHA-256.

Usage:
    python scripts/fetch_models.py omnivoice            # download only if missing or corrupted
    python scripts/fetch_models.py omnivoice --check    # verify only, exit 1 if not complete
    python scripts/fetch_models.py omnivoice --root D:/tmp/x   # use another root folder

Called by setup/install.ps1 on machines with an NVIDIA GPU. Exit code 0: model ready, 1: failed.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class ModelSpec:
    repo_id: str
    revision: str
    local_dir: str
    sha256: dict[str, str] = field(default_factory=dict)


# Hashes match the copy verified working on the dev machine (checked 2026-12-21).
MODELS: dict[str, ModelSpec] = {
    "omnivoice": ModelSpec(
        repo_id="k2-fsa/OmniVoice",
        revision="3fc979d1cd72492cd679c5ac2611e0d7ac047ba1",
        local_dir="models/omnivoice",
        sha256={
            "model.safetensors": "730839316de585f4c8298ec0e1712efc10fb19c6fa4e36eb741cb8d51ebcf6aa",
            "audio_tokenizer/model.safetensors": "fe7c5e8785e0a05833e1bfc3e002ec7f55af21e306b2e7154a448c1f54ccfb0d",
            "tokenizer.json": "408f669b7e2b045fdf54201d815bd364e6667dbd845115da81239c40bc6dcfd1",
        },
    ),
}


class ModelFetchError(RuntimeError):
    """The model could not be downloaded or does not match its pinned hashes."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_model(spec: ModelSpec, repo_root: Path) -> list[str]:
    """Return the pinned files that are missing or whose SHA-256 does not match."""
    base = Path(repo_root) / spec.local_dir
    bad: list[str] = []
    for name, expected in spec.sha256.items():
        target = base / name
        if not target.is_file() or _sha256(target) != expected:
            bad.append(name)
    return bad


def _hf_download(**kwargs) -> None:
    from huggingface_hub import snapshot_download

    snapshot_download(**kwargs)


def fetch_model(name: str, repo_root: Path, *, download: Callable[..., object] = _hf_download) -> None:
    spec = MODELS[name]
    if not verify_model(spec, repo_root):
        return
    download(repo_id=spec.repo_id, revision=spec.revision, local_dir=str(Path(repo_root) / spec.local_dir))
    bad = verify_model(spec, repo_root)
    if bad:
        raise ModelFetchError(f"Model {name} tai ve khong khop ma kiem tra: {', '.join(bad)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name", choices=sorted(MODELS))
    parser.add_argument("--check", action="store_true", help="verify only, do not download")
    parser.add_argument("--root", default=str(ROOT_DIR), help="folder that contains models/")
    args = parser.parse_args(argv)
    root = Path(args.root)
    spec = MODELS[args.name]
    if args.check:
        bad = verify_model(spec, root)
        if bad:
            print(f"[LOI] Model {args.name} chua du hoac bi hong: {', '.join(bad)}")
            return 1
        print(f"[OK] Model {args.name} da du va dung phien ban.")
        return 0
    try:
        fetch_model(args.name, root)
    except ModelFetchError as exc:
        print(f"[LOI] {exc}")
        return 1
    except Exception as exc:
        print(f"[LOI] Khong tai duoc model {args.name} tu HuggingFace: {exc.__class__.__name__}: {exc}")
        return 1
    print(f"[OK] Model {args.name} da san sang: {root / spec.local_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
