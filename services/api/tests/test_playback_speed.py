import pytest
from pydantic import ValidationError

from app.schemas import ClipCreate, ClipSequenceCreate, ClipSequenceSegment


def test_clip_playback_speed_defaults_to_normal():
    clip = ClipCreate(start_seconds=0, end_seconds=2)
    assert clip.playback_speed == 1.0


@pytest.mark.parametrize("speed", [0.49, 2.01, float("inf"), float("nan")])
def test_clip_rejects_unsupported_playback_speed(speed):
    with pytest.raises(ValidationError):
        ClipCreate(start_seconds=0, end_seconds=2, playback_speed=speed)


def test_montage_accepts_playback_speed_in_supported_range():
    montage = ClipSequenceCreate(
        segments=[ClipSequenceSegment(start_seconds=0, end_seconds=1), ClipSequenceSegment(start_seconds=2, end_seconds=3)],
        playback_speed=1.5,
    )
    assert montage.playback_speed == 1.5



def test_export_quality_preset_defaults_to_standard_and_rejects_unknown_values():
    from app.schemas import ClipCreate

    assert ClipCreate(start_seconds=0, end_seconds=2).quality_preset == "standard"
    for preset in ("compact", "standard", "high"):
        assert ClipCreate(start_seconds=0, end_seconds=2, quality_preset=preset).quality_preset == preset
    with pytest.raises(ValidationError):
        ClipCreate(start_seconds=0, end_seconds=2, quality_preset="lossless")
