"""Danceability: a steady bass-heavy beat scores high; free-tempo, bass-light
sound with pauses (speech, chant) scores low.

Regression for the old formula, whose balance factor was always 0 (scores
stopped at 0.65) and whose "beat strength" rose with pauses, which put
speech and chant at the top.
"""

import numpy as np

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
    clarity, tempo = calc._beat_pulse(calc._mono())
    assert clarity > 0.5
    assert abs(tempo - 124.0) < 3.0


def test_silence_is_safe():
    score = _FakeAudioCalculations(np.zeros(SR * 5, dtype=np.float32)).calculate_danceability()
    assert 0.0 <= score <= 1.0
