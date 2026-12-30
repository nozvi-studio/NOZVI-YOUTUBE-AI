"""The CSV copy of a character table: what Excel gives back, and where the files go."""

import codecs
import os
from types import SimpleNamespace

import pytest

from backend.app.core import config as config_module
from backend.app.modules.pipeline import local_data_scanner
from backend.app.modules.translation import film_files

ROWS = [
    {"source": "林动", "target": "Lâm Động", "gender": "male", "address": 'Gọi 青竹 là "muội",\nxưng huynh', "isNew": False},
    {"source": "=1+1", "target": "-Bà", "gender": "female", "address": "@x", "isNew": False},
    {"source": "'青竹", "target": "+a; b", "gender": "unknown", "address": "", "isNew": False},
]


def _again(text):
    return film_files.parse_copy(codecs.BOM_UTF8 + text.encode())


def test_a_table_comes_back_unchanged():
    data = film_files.render_copy(ROWS)
    assert data.startswith(codecs.BOM_UTF8)
    assert film_files.parse_copy(data) == ROWS


def test_no_cell_is_a_formula():
    lines = film_files.render_copy(ROWS).decode("utf-8-sig")
    assert "\r\n'=1+1,'-Bà,Nữ,'@x\r\n" in lines


@pytest.mark.parametrize("delimiter", [";", "\t"])
@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-8", "utf-16"])
def test_files_saved_by_excel_are_read(delimiter, encoding):
    text = f"Tên gốc{delimiter}Tên dịch{delimiter}Giới tính{delimiter}Xưng hô\r\n林动{delimiter}Lâm Động{delimiter}nam{delimiter}\r\n{delimiter * 3}\r\n"
    assert film_files.parse_copy(text.encode(encoding)) == [
        {"source": "林动", "target": "Lâm Động", "gender": "male", "address": "", "isNew": False}
    ]


@pytest.mark.parametrize("data", [
    b"", b"\x00\x01", "a,b\r\n1,2".encode(), "Tên gốc,Tên dịch,Giới tính,Xưng hô\r\nLâm".encode("cp1258", "replace"),
    codecs.BOM_UTF8 + "Tên gốc,Tên dịch,Giới tính,Xưng hô\r\n??,Lin Dong,Nam,".encode(),
    codecs.BOM_UTF8 + ("Tên gốc,Tên dịch,Giới tính,Xưng hô\r\n" + "".join(f"人{i},a,,\r\n" for i in range(301))).encode(),
    b"a" * (film_files.MAX_FILE_BYTES + 1),
])
def test_other_files_are_refused_with_a_reason(data):
    with pytest.raises(film_files.CsvError) as error:
        film_files.parse_copy(data)
    assert str(error.value)


def _episode(name, make=True):
    folder = film_files.Path(config_module.settings.MEDIA_DATA_DIR) / name
    if make:
        folder.mkdir(parents=True)
    return SimpleNamespace(
        file_name=f"{name}.mp4", resolved_output_folder_id=name, target_output_folder_id=name
    )


def test_every_episode_gets_the_table_and_one_open_file_stops_nothing(monkeypatch):
    first, opened, gone, last = _episode("Tap 1"), _episode("Tap 2"), _episode("Tap 3", make=False), _episode("Tap 4")
    root = film_files.Path(config_module.settings.MEDIA_DATA_DIR)
    assert film_files.write_copies([first, opened, gone, last], "KR", ROWS[:1]) == []
    before = (root / "Tap 2" / "Tap 2.KR.csv").read_bytes()

    real = os.replace

    def replace(source, target):
        if "Tap 2" in str(target):
            raise PermissionError
        real(source, target)

    monkeypatch.setattr(film_files.os, "replace", replace)
    assert film_files.write_copies([first, opened, gone, last], "KR", ROWS) == ["Tap 2.KR.csv"]
    assert (root / "Tap 2" / "Tap 2.KR.csv").read_bytes() == before
    for name in ("Tap 1", "Tap 4"):
        assert film_files.parse_copy((root / name / f"{name}.KR.csv").read_bytes()) == ROWS
    assert not (root / "Tap 3").exists()
    assert [p.name for p in (root / "Tap 2").iterdir()] == ["Tap 2.KR.csv"]


def test_the_scanner_does_not_take_the_file_for_a_subtitle():
    episode = _episode("Tap 1")
    root = film_files.Path(config_module.settings.MEDIA_DATA_DIR)
    (root / "Tap 1" / "Tap 1.mp4").write_bytes(b"v")
    film_files.write_copies([episode], "KR", ROWS)
    folder = local_data_scanner.scan_local_data_folders(root, known_market_codes={"KR"})["tap 1"]
    assert (folder.source_video.name, folder.original_srt, folder.translated_srts) == ("Tap 1.mp4", None, {})
    (root / "Tap 1" / "Tap 1.mp4").unlink()
    leftover = local_data_scanner.scan_local_data_folders(root, known_market_codes={"KR"}).get("tap 1")
    assert leftover is None or leftover.leftovers_only
