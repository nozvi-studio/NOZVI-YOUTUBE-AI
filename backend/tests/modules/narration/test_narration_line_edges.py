"""Lines are cut close to the voice, so their edges must fade or every line ends in a tick."""

import io

import numpy as np

from backend.app.modules.narration import narration_render


def _mix(*clips: np.ndarray) -> np.ndarray:
    track = io.BytesIO()
    for clip in clips:
        narration_render._mix_into_track(track, 0, clip.astype("<i2").tobytes())
    return np.frombuffer(track.getvalue(), dtype="<i2").astype(int)


def test_line_edges_fade_and_the_voice_between_them_is_untouched():
    out = _mix(np.full(24000, 8000))
    assert out.size == 24000
    assert abs(out[0]) < 100 and abs(out[-1]) < 100
    assert np.abs(np.diff(out)).max() < 100  # no step anywhere, the edges included
    assert (out[240:-600] == 8000).all()


def test_very_short_and_empty_clips_are_safe():
    assert _mix(np.full(10, 8000)).size == 10
    assert _mix(np.full(1, 8000)).size == 1
    assert _mix(np.array([], dtype="<i2")).size == 0


def test_fading_a_line_does_not_fade_the_line_under_it():
    base = np.full(24000, 3000)
    out = _mix(base, np.zeros(12000))
    assert (out[240:-600] == 3000).all()
