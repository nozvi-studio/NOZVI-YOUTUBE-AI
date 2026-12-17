from backend.app.shared.srt_utils import parse_srt_cues, render_srt_cues


def test_parse_and_render_srt_cues_roundtrip():
    sample = (
        "1\n00:00:00,000 --> 00:00:02,500\nXin chào mọi người.\n\n"
        "2\n00:00:02,600 --> 00:00:05,100\nHôm nay trời đẹp quá.\n"
    )
    cues = parse_srt_cues(sample)
    assert len(cues) == 2
    assert cues[0].start == "00:00:00,000"
    assert cues[1].text == "Hôm nay trời đẹp quá."
    assert render_srt_cues(cues) == sample
