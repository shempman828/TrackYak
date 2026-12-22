"""Tests for time signature detection (docs/specs/time_signature_detection.md).
Each test maps 1:1 to a numbered acceptance criterion in that spec.
"""

import numpy as np
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.analysis.analysis_cache import REQUIRED_ANALYSIS_FIELDS, track_needs_analysis
from src.analysis.audio.calculations import AudioCalculations
from src.db.db_mapping_tracks import TRACK_FIELDS
from src.db.db_tables.base import Base
from src.db.db_tables.track import Track
from src.metadata.readers.metadata_mapping import VORBIS_TRACK_MAPPINGS
from src.statistics.stats.audio import AudioStats

SR = 22050  # half rate keeps the synthetic songs fast; the analysis scales with sr


class _FakeAudioCalculations(AudioCalculations):
    """Bypasses file loading -- feeds a synthetic waveform directly into the
    same calculate_time_signature()/run_all() code path real analysis uses."""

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


def _add(audio, t, sound):
    start = round(t * SR)
    end = min(len(audio), start + len(sound))
    if end > start:
        audio[start:end] += sound[: end - start]


def _song(bpm, pattern, subdivisions=2, duration=90.0, chords=(0, 5, 7, 3)):
    """
    A small band: per beat of `pattern`, "K" is a kick, "S" a snare and "-"
    nothing; a hi-hat plays `subdivisions` notes per beat (3 = triplets or
    shuffle); a sustained chord starts every bar and its root cycles through
    `chords` (semitones), so the harmony repeats every len(chords) bars.
    The detector needs at least 3 overlapping 30 s windows, hence 90 s.
    """
    rng = np.random.default_rng(0)
    audio = (rng.standard_normal(int(SR * duration)) * 0.005).astype(np.float32)
    beat = 60.0 / bpm
    bar = beat * len(pattern)
    t = np.arange(int(0.15 * SR)) / SR
    kick = (np.sin(2 * np.pi * (50 + 80 * np.exp(-t * 30)) * t) * np.exp(-t * 20)).astype(np.float32)
    t = np.arange(int(0.12 * SR)) / SR
    snare = (rng.standard_normal(len(t)) * np.exp(-t * 30) * 0.6).astype(np.float32)
    t = np.arange(int(0.03 * SR)) / SR
    hat = (np.diff(rng.standard_normal(len(t) + 1)) * np.exp(-t * 150) * 0.15).astype(np.float32)
    t = np.arange(int(bar * SR)) / SR
    for i in range(int(np.ceil(duration / bar))):
        bar_start = i * bar
        root = 110.0 * 2 ** (chords[i % len(chords)] / 12)
        chord = sum(np.sin(2 * np.pi * root * h * t) / h for h in (1, 1.5, 2, 2.5, 3)) * np.exp(-t * 1.5) * 0.15
        _add(audio, bar_start, chord.astype(np.float32))
        for b, hit in enumerate(pattern):
            beat_start = bar_start + b * beat
            if hit == "K":
                _add(audio, beat_start, kick)
            elif hit == "S":
                _add(audio, beat_start, snare)
            for k in range(subdivisions):
                _add(audio, beat_start + k * beat / subdivisions, hat * (1.0 if k == 0 else 0.6))
    return audio


def _detect(audio, bpm, tempo_confidence=0.9):
    return _FakeAudioCalculations(audio).calculate_time_signature(bpm=bpm, tempo_confidence=tempo_confidence)


# AC1 -------------------------------------------------------------------------
@pytest.mark.parametrize("bpm, pattern", [(90.0, "KSKS"), (120.0, "K-S-"), (150.0, "KSKS")])
def test_four_four_detected_at_multiple_tempos(bpm, pattern):
    label, confidence = _detect(_song(bpm, pattern), bpm)
    assert label == "4/4"
    assert confidence >= 0.5


# AC2 -------------------------------------------------------------------------
@pytest.mark.parametrize("bpm, pattern", [(90.0, "K-S"), (120.0, "K--"), (150.0, "KSS")])
def test_three_four_waltz_detected(bpm, pattern):
    label, confidence = _detect(_song(bpm, pattern), bpm)
    assert label == "3/4"
    assert confidence >= 0.66


# AC3 -------------------------------------------------------------------------
def test_twelve_eight_detected_from_slow_triplet_beat():
    # A slow 4-beat bar with every beat in three (a 12/8 ballad feel).
    label, confidence = _detect(_song(60.0, "KSKS", subdivisions=3), 60.0)
    assert label == "12/8"
    assert confidence >= 0.5


def test_fast_shuffle_stays_four_four():
    # The same triplet split at 120 BPM is a shuffle or swing 4/4, not 12/8
    # (see _COMPOUND_MAX_BPM): swing jazz and shuffles must not become 12/8.
    label, _ = _detect(_song(120.0, "KSKS", subdivisions=3), 120.0)
    assert label == "4/4"


# AC4 -------------------------------------------------------------------------
@pytest.mark.parametrize("chords", [(0,), (0, 7), (0, 5, 7, 3)])
def test_four_four_with_different_chord_loops_is_not_odd(chords):
    # The harmony repeats every 1, 2 or 4 bars: none of these may turn the
    # 4-beat bar into an odd or triple meter.
    label, _ = _detect(_song(120.0, "KSKS", chords=chords), 120.0)
    assert label == "4/4"


# AC5 -------------------------------------------------------------------------
@pytest.mark.parametrize("pattern, expected", [("KSKKS", "5/4"), ("KSKSKS-", "7/4")])
def test_odd_meters_detected(pattern, expected):
    label, confidence = _detect(_song(120.0, pattern), 120.0)
    assert label == expected
    assert confidence >= 0.34


def test_fast_seven_pulse_is_seven_eight():
    # Seven pulses per bar at 300 pulses a minute are eighth notes.
    label, _ = _detect(_song(300.0, "K-S-S--", subdivisions=1), 300.0)
    assert label == "7/8"


# AC6 -------------------------------------------------------------------------
@pytest.mark.parametrize("bpm_factor", [0.5, 2.0 / 3.0, 1.03, 2.0])
def test_meter_survives_a_half_double_or_slightly_wrong_bpm(bpm_factor):
    # Each window refines the beat, so a BPM at half, two thirds or double
    # the beat, or 3 % off, still gives the right meter.
    assert _detect(_song(120.0, "KSKKS"), 120.0 * bpm_factor)[0] == "5/4"
    assert _detect(_song(120.0, "KSKS"), 120.0 * bpm_factor)[0] == "4/4"


def test_low_tempo_confidence_does_not_veto_the_meter():
    # Real full mixes with a correct meter (Take Five) have tempo confidences
    # near 0.1, so only a failed BPM (confidence 0) blocks the analysis.
    assert _detect(_song(120.0, "KSKKS"), 120.0, tempo_confidence=0.1)[0] == "5/4"
    assert _detect(_song(120.0, "KSKS"), 120.0, tempo_confidence=0.0) == (None, 0.0)


# AC7 -------------------------------------------------------------------------
def test_silence_returns_no_label():
    assert _detect(np.zeros(int(SR * 90), dtype=np.float32), 120.0, tempo_confidence=0.5) == (None, 0.01)


def test_zero_bpm_returns_no_label():
    assert _detect(np.zeros(int(SR * 5), dtype=np.float32), 0.0) == (None, 0.0)


# AC8 -------------------------------------------------------------------------
def test_run_all_and_safe_defaults_include_time_signature_fields():
    defaults = AudioCalculations._safe_defaults()
    assert defaults["primary_time_signature"] is None
    assert defaults["time_signature_confidence"] == 0.0

    result = _FakeAudioCalculations(_song(120.0, "KSKS")).run_all()
    assert result["primary_time_signature"] == "4/4"
    assert 0.0 < result["time_signature_confidence"] <= 1.0


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    s = Session()
    yield s
    s.close()


def _make_track(session, **overrides):
    track = Track(track_name="Test Track", bpm=120.0, primary_time_signature="4/4", time_signature_confidence=0.8)
    for field, value in overrides.items():
        setattr(track, field, value)
    session.add(track)
    session.commit()
    return track


# AC10 ------------------------------------------------------------------------
def test_needs_analysis_true_when_time_signature_confidence_missing(session):
    # primary_time_signature is deliberately NOT in REQUIRED_ANALYSIS_FIELDS
    # (it can be a real, permanent None on a fully-analysed track -- see
    # calculate_time_signature's docstring) -- only time_signature_confidence
    # is the "was this analysed" signal.
    assert "primary_time_signature" not in REQUIRED_ANALYSIS_FIELDS
    assert "time_signature_confidence" in REQUIRED_ANALYSIS_FIELDS

    track = _make_track(session, primary_time_signature=None, time_signature_confidence=None)
    for field in REQUIRED_ANALYSIS_FIELDS:
        if field != "time_signature_confidence":
            setattr(track, field, 1.0)
    session.commit()
    assert track_needs_analysis(track) is True


def test_needs_analysis_false_once_confidently_unconfident(session):
    # A track can be fully, genuinely analysed and still end up with
    # primary_time_signature=None (not confident enough to guess) -- that
    # must not perpetually re-queue it, as long as time_signature_confidence
    # itself is set (the real, low-but-nonzero confidence value).
    track = _make_track(session, primary_time_signature=None, time_signature_confidence=0.08)
    for field in REQUIRED_ANALYSIS_FIELDS:
        if field != "time_signature_confidence":
            setattr(track, field, 1.0)
    session.commit()
    assert track_needs_analysis(track) is False


# AC11 ------------------------------------------------------------------------
def test_manual_override_of_time_signature_confidence_clears_needs_analysis(session):
    track = _make_track(session, primary_time_signature=None, time_signature_confidence=None)
    for field in REQUIRED_ANALYSIS_FIELDS:
        if field != "time_signature_confidence":
            setattr(track, field, 1.0)
    session.commit()
    assert track_needs_analysis(track) is True

    # Simulates a user manually correcting the field and bumping confidence,
    # same mechanism key_confidence already uses.
    track.primary_time_signature = "5/4"
    track.time_signature_confidence = 1.0
    session.commit()
    assert track_needs_analysis(track) is False


def test_time_signature_confidence_field_is_editable():
    spec = TRACK_FIELDS["time_signature_confidence"]
    assert spec.editable is True


# AC12 ------------------------------------------------------------------------
def test_confident_only_toggle_excludes_low_confidence_tracks(session):
    _make_track(session, primary_time_signature="7/8", time_signature_confidence=0.2)
    _make_track(session, primary_time_signature="4/4", time_signature_confidence=0.9)
    stats = AudioStats(lambda: session)
    dist = stats._time_signature_distribution(session)
    assert dist["all"] == {"7/8": 1, "4/4": 1}
    assert dist["confident"] == {"4/4": 1}


# AC13 ------------------------------------------------------------------------
def test_metadata_tag_mapping_covers_time_signature_confidence():
    assert VORBIS_TRACK_MAPPINGS["TIMESIGNATURECONFIDENCE"] == {"field": "time_signature_confidence", "type": float, "entity": "Track"}


def test_finished_analysis_without_a_meter_reports_minimum_confidence():
    # A finished analysis must never store 0.0: track_needs_analysis treats 0
    # as "not analysed" and would queue the track again on every scan.
    silent = _FakeAudioCalculations(np.zeros(int(SR * 90), dtype=np.float32))
    assert silent.calculate_time_signature(bpm=120.0, tempo_confidence=0.5) == (None, 0.01)

    # 40 s has room for fewer than 3 windows of 30 s (after the 5 % trims).
    too_short = _FakeAudioCalculations(_song(120.0, "KSKS", duration=40.0))
    assert too_short.calculate_time_signature(bpm=120.0, tempo_confidence=0.5) == (None, 0.01)

    tiny = _FakeAudioCalculations(_song(120.0, "KSKS", duration=3.0))
    assert tiny.calculate_time_signature(bpm=120.0, tempo_confidence=0.5) == (None, 0.01)
