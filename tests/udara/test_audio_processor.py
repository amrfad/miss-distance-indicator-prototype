"""
[UT-DSP-01..03] Unit tests for udara AudioProcessor channel extraction & format mapping.
"""

import numpy as np
import pytest
import soundfile as sf

from drone_system.audio.processor import AudioProcessor

pytestmark = pytest.mark.unit


def test_when_nonexistent_wav_file_provided_then_returns_empty_tuple(tmp_path):
    """UT-DSP-01: Missing WAV path returns empty list and zero duration without raising."""
    proc = AudioProcessor()
    fake_path = str(tmp_path / "does_not_exist.wav")

    files, data, sr, duration = proc.extract_channels(fake_path, output_dir=str(tmp_path))

    assert files == []
    assert data is None
    assert duration == 0


def test_when_valid_multichannel_file_extracted_then_creates_individual_files(tmp_path):
    """UT-DSP-02: Extracting selected channels writes per-channel WAVs with matching sample rate."""
    proc = AudioProcessor(output_format="S16_LE")
    wav_path = str(tmp_path / "raw_recording.wav")
    dummy_audio = np.zeros((4800, 4), dtype=np.float32)
    sf.write(wav_path, dummy_audio, 48000, subtype="PCM_16")

    files, data, sr, duration = proc.extract_channels(
        wav_path, output_dir=str(tmp_path), channel_indices=[0, 1]
    )

    assert len(files) == 2
    assert sr == 48000
    assert duration == pytest.approx(0.1, abs=0.01)


@pytest.mark.parametrize(
    "alsa_fmt,expected_subtype",
    [
        ("S16_LE", "PCM_16"),
        ("S24_3LE", "PCM_24"),
        ("S32_LE", "PCM_32"),
    ],
)
def test_when_configured_alsa_format_then_maps_to_expected_soundfile_subtype(alsa_fmt, expected_subtype):
    """UT-DSP-03: ALSA sample formats map deterministically to SoundFile PCM subtypes."""
    proc = AudioProcessor(output_format=alsa_fmt)
    assert proc.sf_subtype == expected_subtype
