"""Small checks used by setup/install.ps1. Standard library plus `packaging` only, no network.

Usage:
    python scripts/setup_checks.py requirements <file>...      # exit 1 if a package is missing or wrong
    python scripts/setup_checks.py env-line <env_path> <KEY> <value>   # append KEY=value if KEY is absent
"""

from __future__ import annotations

import argparse
import importlib.metadata as metadata
from pathlib import Path
import re

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

# A requirement on the left is also met by the distribution on the right (same import name).
ALTERNATIVES: dict[str, tuple[str, ...]] = {"onnxruntime": ("onnxruntime-gpu",)}
BOM = b"\xef\xbb\xbf"


def installed_distributions() -> dict[str, str]:
    found: dict[str, str] = {}
    for dist in metadata.distributions():
        name = dist.metadata.get("Name")
        if name:
            found.setdefault(canonicalize_name(name), dist.version)
    return found


def _requirement_lines(path: Path) -> list[str]:
    lines: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        lines.append(line)
    return lines


def find_requirement_problems(req_files: list[Path], installed: dict[str, str] | None = None) -> list[str]:
    """Return one message per requirement that is not installed or whose version does not match."""
    have = installed_distributions() if installed is None else {canonicalize_name(k): v for k, v in installed.items()}
    problems: list[str] = []
    for path in req_files:
        path = Path(path)
        for line in _requirement_lines(path):
            try:
                req = Requirement(line)
            except InvalidRequirement:
                problems.append(f"{path.name}: khong doc duoc dong '{line}'")
                continue
            if req.marker is not None and not req.marker.evaluate():
                continue
            name = canonicalize_name(req.name)
            candidates = (name, *ALTERNATIVES.get(name, ()))
            versions = [have[c] for c in candidates if c in have]
            if not versions:
                problems.append(f"{path.name}: thieu {line}")
                continue
            if req.specifier and not any(req.specifier.contains(v, prereleases=True) for v in versions):
                problems.append(f"{path.name}: sai phien ban {req.name} (co {versions[0]}, can {req.specifier})")
    return problems


def ensure_env_line(env_path: Path, key: str, value: str) -> bool:
    """Append `key=value` to the env file unless an uncommented `key=` line exists. True if appended."""
    env_path = Path(env_path)
    data = env_path.read_bytes() if env_path.exists() else b""
    text = (data[len(BOM):] if data.startswith(BOM) else data).decode("utf-8", errors="replace")
    prefix = key + "="
    if any(line.strip().startswith(prefix) for line in text.splitlines()):
        return False
    newline = b"\r\n" if b"\r\n" in data else b"\n"
    chunk = b""
    if data and not data.endswith(b"\n"):
        chunk += newline
    chunk += f"{key}={value}".encode("utf-8") + newline
    with env_path.open("ab") as fh:
        fh.write(chunk)
    return True


def env_line_active(env_path: Path, key: str) -> bool:
    """Whether a line matches ^KEY=.+ , the rule setup/launch.ps1 uses to start the matching service."""
    data = Path(env_path).read_bytes() if Path(env_path).exists() else b""
    text = (data[len(BOM):] if data.startswith(BOM) else data).decode("utf-8", errors="replace")
    pattern = re.compile("^" + re.escape(key) + "=.+")
    return any(pattern.match(line.rstrip("\r")) for line in text.split("\n"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    req = sub.add_parser("requirements", help="check installed packages against requirement files")
    req.add_argument("files", nargs="+")
    env = sub.add_parser("env-line", help="append KEY=value to an env file if KEY is absent")
    env.add_argument("env_path")
    env.add_argument("key")
    env.add_argument("value")
    args = parser.parse_args(argv)

    if args.command == "requirements":
        problems = find_requirement_problems([Path(f) for f in args.files])
        for problem in problems:
            print(f"[THIEU] {problem}")
        if problems:
            return 1
        print("[OK] Thu vien day du.")
        return 0

    if ensure_env_line(Path(args.env_path), args.key, args.value):
        print(f"[OK] Da them {args.key} vao .env.")
    else:
        print(f"[OK] .env da co {args.key}.")
    if not env_line_active(Path(args.env_path), args.key):
        print(
            f"[CANH BAO] Dong {args.key} trong .env co khoang trang o dau dong hoac khong co gia tri, "
            f"start-nozvi.bat se khong bat dich vu nay. Sua thanh {args.key}={args.value}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
