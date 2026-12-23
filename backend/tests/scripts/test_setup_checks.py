"""Tests for scripts/setup_checks.py (package check and .env line helper used by setup/install.ps1)."""

import sys

import pytest

from scripts import setup_checks as sc

URL = "http://127.0.0.1:8882"
KEY = "AUDIO_SEP3_API_URL"


def _req(tmp_path, text: str):
    path = tmp_path / "r.txt"
    path.write_text(text, encoding="utf-8")
    return path


def test_reports_missing_package(tmp_path):
    req = _req(tmp_path, "jieba>=0.42.1\n")
    assert sc.find_requirement_problems([req], installed={}) == [f"{req.name}: thieu jieba>=0.42.1"]


def test_reports_wrong_version(tmp_path):
    req = _req(tmp_path, "fastapi>=0.110\n")
    problems = sc.find_requirement_problems([req], installed={"fastapi": "0.1"})
    assert len(problems) == 1
    assert "sai phien ban" in problems[0]


def test_ok_when_satisfied(tmp_path):
    req = _req(tmp_path, "jieba>=0.42.1  # chinese words\n")
    assert sc.find_requirement_problems([req], installed={"jieba": "0.42.1"}) == []


@pytest.mark.skipif(sys.platform != "win32", reason="marker targets non-Windows")
def test_skips_options_comments_and_foreign_markers(tmp_path):
    req = _req(
        tmp_path,
        "--extra-index-url https://x\n# c\n\nuvloop; sys_platform != \"win32\"\n",
    )
    assert sc.find_requirement_problems([req], installed={}) == []


def test_onnxruntime_gpu_satisfies_onnxruntime(tmp_path):
    req = _req(tmp_path, "onnxruntime>=1.20\n")
    assert sc.find_requirement_problems([req], installed={"onnxruntime-gpu": "1.22.0"}) == []


def test_name_normalization(tmp_path):
    req = _req(tmp_path, "Rapidocr_Onnxruntime>=1.4\n")
    assert sc.find_requirement_problems([req], installed={"rapidocr-onnxruntime": "1.4.4"}) == []


def test_env_line_appended_when_missing(tmp_path):
    env = tmp_path / ".env"
    env.write_bytes(b"A=1\r\n# AUDIO_SEP3_API_URL=old\r\n")
    assert sc.ensure_env_line(env, KEY, URL) is True
    assert env.read_bytes() == b"A=1\r\n# AUDIO_SEP3_API_URL=old\r\nAUDIO_SEP3_API_URL=http://127.0.0.1:8882\r\n"


def test_env_line_newline_added_when_file_lacks_trailing_newline(tmp_path):
    env = tmp_path / ".env"
    env.write_bytes(b"A=1")
    assert sc.ensure_env_line(env, KEY, URL) is True
    assert env.read_bytes() == b"A=1\nAUDIO_SEP3_API_URL=http://127.0.0.1:8882\n"


def test_env_line_kept_when_present_with_other_value(tmp_path):
    env = tmp_path / ".env"
    original = b"\xef\xbb\xbf  AUDIO_SEP3_API_URL=http://10.0.0.5:8882\n"
    env.write_bytes(original)
    assert sc.ensure_env_line(env, KEY, URL) is False
    assert env.read_bytes() == original


def test_env_line_detected_as_first_line_after_bom(tmp_path):
    env = tmp_path / ".env"
    original = b"\xef\xbb\xbfAUDIO_SEP3_API_URL=http://127.0.0.1:8882\r\nB=2\r\n"
    env.write_bytes(original)
    assert sc.ensure_env_line(env, KEY, URL) is False
    assert env.read_bytes() == original


def test_cli_requirements_exit_codes(tmp_path, capsys):
    bad = _req(tmp_path, "surely-not-installed-pkg-xyz>=1\n")
    assert sc.main(["requirements", str(bad)]) == 1
    assert "thieu surely-not-installed-pkg-xyz" in capsys.readouterr().out
    good = tmp_path / "ok.txt"
    good.write_text("pytest\n", encoding="utf-8")
    assert sc.main(["requirements", str(good)]) == 0
    assert "[OK] Thu vien day du." in capsys.readouterr().out


def test_cli_env_line(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_bytes(b"A=1\n")
    assert sc.main(["env-line", str(env), KEY, URL]) == 0
    assert "[OK] Da them AUDIO_SEP3_API_URL vao .env." in capsys.readouterr().out
    assert sc.main(["env-line", str(env), KEY, URL]) == 0
    assert "[OK] .env da co AUDIO_SEP3_API_URL." in capsys.readouterr().out


@pytest.mark.parametrize(
    "content",
    [b"  AUDIO_SEP3_API_URL=http://127.0.0.1:8882\n", b"AUDIO_SEP3_API_URL=\n"],
)
def test_cli_env_line_warns_when_launcher_would_ignore_line(tmp_path, capsys, content):
    # setup/launch.ps1 starts the sidecar only for a line matching ^AUDIO_SEP3_API_URL=.+
    env = tmp_path / ".env"
    env.write_bytes(content)
    assert sc.main(["env-line", str(env), KEY, URL]) == 0
    out = capsys.readouterr().out
    assert "[CANH BAO]" in out
    assert env.read_bytes() == content


def test_cli_env_line_no_warning_for_valid_line(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_bytes(b"\xef\xbb\xbfAUDIO_SEP3_API_URL=http://10.0.0.5:8882\r\n")
    assert sc.main(["env-line", str(env), KEY, URL]) == 0
    assert "[CANH BAO]" not in capsys.readouterr().out
