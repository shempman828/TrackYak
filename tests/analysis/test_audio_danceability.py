"""Danceability: a steady bass-heavy beat scores high; free-tempo, bass-light
sound with pauses (speech, chant) scores low.

Regression for the old formula, whose balance factor was always 0 (scores
stopped at 0.65) and whose "beat strength" rose with pauses, which put
speech and chant at the top.
"""

import numpy as np
import pytest

from src.analysis.audio.calculations import AudioCalculations

SR = 22050


class _FakeAudioCalculations(AudioCalculations):
    """Feeds a synthetic waveform into the real calculation code, without a file."""

    def __init__(self, samples: np.ndarray, sr: int = SR):
        self.audio_file_path = "synthetic"
        self._audio = None
        self.samples = samples.reshape(1, -1).astype(np.float32)
        self.sr = sr
        self._loaded = True
        self._mono_cache = None
        self._onset_ac_cache = None

    def calculate_fingerprint(self) -> tuple:
        # The real one decodes self.audio_file_path, and there is no file.
        return None, None


def _four_on_the_floor(bpm=124.0, duration=40.0):
    """A 60 Hz kick on every beat plus a short hi-hat between beats."""
    rng = np.random.default_rng(1)
    n = int(SR * duration)
    audio = np.zeros(n, dtype=np.float32)
    period = 60.0 / bpm
    kick_t = np.arange(int(SR * 0.25)) / SR
    kick = np.sin(2 * np.pi * 60 * kick_t) * np.exp(-kick_t * 12)
    hat = rng.standard_normal(int(SR * 0.02)) * 0.1
    t = 0.0
    while t < duration - 0.3:
        i = int(t * SR)
        audio[i : i + len(kick)] += kick
        j = int((t + period / 2) * SR)
        audio[j : j + len(hat)] += hat
        t += period
    return audio


def _free_speech_like(duration=40.0):
    """Mid-frequency 'phrases' of random length with random pauses: no fixed beat, little bass."""
    rng = np.random.default_rng(2)
    n = int(SR * duration)
    audio = np.zeros(n, dtype=np.float32)
    i = 0
    while i < n:
        length = int(SR * rng.uniform(0.3, 2.0))
        t = np.arange(min(length, n - i)) / SR
        pitch = rng.uniform(300, 900)
        phrase = np.sin(2 * np.pi * pitch * t) * np.sin(np.pi * t / t[-1] if len(t) > 1 else 1) * 0.5
        audio[i : i + len(phrase)] += phrase
        i += len(phrase) + int(SR * rng.uniform(0.1, 1.2))
    return audio


def test_steady_beat_scores_above_old_ceiling():
    score = _FakeAudioCalculations(_four_on_the_floor()).calculate_danceability()
    assert score > 0.8  # the old formula could not go above 0.65


def test_free_tempo_speech_like_scores_low():
    score = _FakeAudioCalculations(_free_speech_like()).calculate_danceability()
    assert score < 0.35


def test_beat_pulse_finds_the_tempo():
    calc = _FakeAudioCalculations(_four_on_the_floor(bpm=124.0))
    clarity, tempo = calc._beat_pulse()
    assert clarity > 0.5
    assert abs(tempo - 124.0) < 3.0


def test_silence_is_safe():
    score = _FakeAudioCalculations(np.zeros(SR * 5, dtype=np.float32)).calculate_danceability()
    assert 0.0 <= score <= 1.0


# --------------------------------------------------------------------------- #
# BPM: the old estimate autocorrelated an envelope that was not zero-mean, so
# its peaks seldom passed the prominence limit and 80 % of a real library got
# the 120 BPM / 0.1 fallback.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("bpm", [84.0, 97.0, 124.0, 140.0, 160.0])
def test_bpm_of_a_steady_beat_is_accurate(bpm):
    found, confidence = _FakeAudioCalculations(_four_on_the_floor(bpm=bpm)).calculate_bpm()
    assert abs(found - bpm) < 1.0
    assert confidence > 0.5


def _beat_under_sustained_chord(bpm, duration=40.0):
    """The beat at low level under a loud sustained chord, as in a real mix.

    The chord gives the old amplitude envelope a large constant part, which
    hid the beat from its autocorrelation (the 120 BPM / 0.1 fallback).
    """
    t = np.arange(int(SR * duration)) / SR
    chord = sum(np.sin(2 * np.pi * f * t) for f in (220.0, 277.2, 329.6, 440.0)) * 0.2
    return (_four_on_the_floor(bpm=bpm, duration=duration) * 0.3 + chord).astype(np.float32)


@pytest.mark.parametrize("bpm", [92.0, 128.0])
def test_bpm_found_under_a_sustained_chord(bpm):
    found, confidence = _FakeAudioCalculations(_beat_under_sustained_chord(bpm)).calculate_bpm()
    assert abs(found - bpm) < 1.0
    assert confidence > 0.3


def test_very_fast_beat_may_be_counted_at_half_tempo():
    # 172 and 86 BPM are equally far from the 120 BPM prior: either octave is accepted.
    found, _ = _FakeAudioCalculations(_four_on_the_floor(bpm=172.0)).calculate_bpm()
    assert min(abs(found - 172.0), abs(found - 86.0)) < 1.0


def test_bpm_confidence_low_but_not_zero_without_a_beat():
    # 0 would mark the track as not analysed (track_needs_analysis), so a
    # finished analysis must report a small positive confidence instead.
    _, confidence = _FakeAudioCalculations(_free_speech_like()).calculate_bpm()
    assert 0.0 < confidence < 0.3


def test_bpm_on_silence_is_a_safe_fallback():
    found, confidence = _FakeAudioCalculations(np.zeros(SR * 5, dtype=np.float32)).calculate_bpm()
    assert found == 120.0
    assert confidence > 0.0


def test_run_all_stores_the_time_signature_fields():
    result = _FakeAudioCalculations(_beat_under_sustained_chord(120.0)).run_all()
    assert result["primary_time_signature"] is None or isinstance(result["primary_time_signature"], str)
    assert 0.0 < result["time_signature_confidence"] <= 1.0
