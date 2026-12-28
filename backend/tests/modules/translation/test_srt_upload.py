import pytest

from backend.app.modules.translation.srt_upload import SrtUploadError, read_uploaded_srt

# Two blocks share the number 7: the engine matches lines by number, so they must be renumbered.
SRT = "7\n00:00:01,000 --> 00:00:02,000\n你好\n\n7\n00:00:03,000 --> 00:00:04,000\n再见\n"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "gb18030"])
def test_reads_common_encodings_and_renumbers(encoding):
    cues = read_uploaded_srt(SRT.encode(encoding))
    assert [(c.index, c.text) for c in cues] == [(1, "你好"), (2, "再见")]


def test_accepts_dot_milliseconds_and_short_hours():
    cues = read_uploaded_srt(b"1\r\n0:00:01.500 --> 0:00:02.000\r\nHi\r\nthere\r\n")
    assert [(c.start, c.end, c.text) for c in cues] == [("00:00:01,500", "00:00:02,000", "Hi there")]


@pytest.mark.parametrize("raw", [b"", b"hello", b"\xff\xfe\x00"])
def test_rejects_files_without_cues(raw):
    with pytest.raises(SrtUploadError, match="không có dòng phụ đề hợp lệ"):
        read_uploaded_srt(raw)


T1, T2 = "00:00:01,000 --> 00:00:02,000", "00:00:03,000 --> 00:00:04,000"


@pytest.mark.parametrize(
    "text, expected",
    [
        (f"1\n{T1}\n\n2\n{T2}\nHello\n", [("00:00:03,000", "Hello")]),
        (f"1\n{T1}\nA\n \n2\n{T2}\nB\n", [("00:00:01,000", "A"), ("00:00:03,000", "B")]),
        (f"1\n{T1}\nA\n2\n{T2}\nB\n", [("00:00:01,000", "A"), ("00:00:03,000", "B")]),
        # A spoken number stays; only the number line of the next cue is removed.
        (f"1\n{T1}\n3\n\n2\n{T2}\n5\n", [("00:00:01,000", "3"), ("00:00:03,000", "5")]),
        (f"{T1}\n100\n\n{T2}\nB\n", [("00:00:01,000", "100"), ("00:00:03,000", "B")]),
    ],
    ids=["empty cue", "space separator", "no separator", "spoken numbers", "file without numbers"],
)
def test_a_cue_never_swallows_the_next_one(text, expected):
    cues = read_uploaded_srt(text.encode())
    assert [(c.start, c.text) for c in cues] == expected
    assert [c.index for c in cues] == list(range(1, len(cues) + 1))


def test_one_corrupt_byte_does_not_garble_a_utf8_file():
    raw = f"1\n{T1}\nXin chào các bạn, rất vui được gặp lại mọi người\n".encode() + b"\xff"
    assert read_uploaded_srt(raw)[0].text.startswith("Xin chào các bạn")
