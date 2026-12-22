"""
AudioRhythmMixin — tempo, key, and transient-attack analysis.

Expects the host class to provide: self._ensure_loaded(), self._mono(),
self._segment(), self.sr, self.samples.
"""

import numpy as np
from scipy import signal

from src.foundation.logger_config import logger

# ----------------------------------------------------------------------
# Time signature  (see calculate_time_signature)
#
# Calibrated on the real recordings in scripts/time_signature_reference.py
# (odd meters, 12/8 and 6/8 songs, waltzes and plain 4/4 anchors). Run that
# script after a change here.
# ----------------------------------------------------------------------

# Lowest confidence of a finished meter analysis. 0.0 is kept for "not
# analysed" (invalid input, load or calculation failure): track_needs_analysis
# treats 0 as missing, so a finished analysis must never store it.
_MIN_METER_CONFIDENCE = 0.01

# The track is analysed in overlapping windows, and each window votes for a
# meter family. The first and last 5 % (intro, fade-out) are skipped, and at
# most the centre 8 minutes are used.
_METER_WINDOW_S = 30.0
_METER_HOP_S = 15.0
_METER_TRIM = 0.05
_METER_MAX_SPAN_S = 480.0
_METER_MIN_WINDOWS = 3

# Analysis frames: about 86 per second at every sample rate.
_METER_FRAME_RATE = 44100.0 / 512.0
_METER_BANDS = 48
_METER_FLUX_GROUPS = 8

# Bar grouping (pulses per bar) -> meter family. Multiples of a bar (two or
# four bars) map to the same family as the bar.
_METER_FAMILY = {**dict.fromkeys((2, 4, 8, 16), "duple"), **dict.fromkeys((3, 6, 12), "triple"), **dict.fromkeys((5, 10, 15), "5"), **dict.fromkeys((7, 14), "7"), **{n: str(n) for n in (9, 11, 13)}}
_COMMON_FAMILIES = ("duple", "triple")
_COMMON_GROUPINGS = (2, 3, 4, 6, 8)

# Width (in octaves) of the prior that keeps the pulse near the detected beat.
_PULSE_PRIOR_OCTAVES = 0.5
# A smaller grouping wins when its repetition score is this close to the best.
_GROUPING_TOLERANCE = 0.03
# An odd grouping (5, 7, 9, 11, 13) counts in a window only when its bar
# repeats more clearly than the best 2/3/4/6/8 grouping of the same pulse, both
# in rhythm and harmony together (_ODD_MARGIN) and in rhythm alone
# (_ODD_RHYTHM_MARGIN). The rhythm-only test stops 4/4 songs with an odd-length
# chord loop (Everlong, Jolene) from being called 7/4 or 5/4.
_ODD_MARGIN = 0.08
_ODD_RHYTHM_MARGIN = 0.03
# Share of windows an odd family needs to be reported. Odd-meter songs often
# have a long section in 4/4 (the solo in Money), so this is below half; the
# highest share on a 4/4 reference track is about 0.23.
_ODD_MIN_SHARE = 0.34
# Shares of agreeing windows below which no label is reported. Most music is
# in 4/4, so a triple meter needs a clear majority: slow jazz ballads in 4/4
# (White Christmas, April in Paris) get 0.57-0.65 triple windows, and 13 of the
# 14 reference waltzes 0.70 or more.
_MIN_DUPLE_SHARE = 0.5
_MIN_TRIPLE_SHARE = 0.66
# A duple meter is reported as 12/8 when its beat divides in three: the onset
# autocorrelation at 1/3 and 2/3 of the beat exceeds the one at 1/2 by this
# much. Plain 4/4 reference tracks, shuffles included, are below -0.04.
_COMPOUND_MARGIN = 0.03
# ... and when that beat is at most this fast. Swing jazz leans toward
# triplets too, but at 108-170 BPM (Freddie Freeloader, Flying Home); the 12/8
# and 6/8 reference songs have their dotted-quarter beat at 60-95 BPM.
_COMPOUND_MAX_BPM = 100.0
# A 7-pulse bar is written 7/8 when its pulse is faster than this, else 7/4.
_EIGHTH_PULSE_BPM = 200.0


class AudioRhythmMixin:
    # ------------------------------------------------------------------
    # BPM  (onset-strength + multi-resolution autocorrelation)
    # ------------------------------------------------------------------

    # Onset-curve frame hop in samples (~86 frames/s at 44.1 kHz)
    _ONSET_HOP = 512

    def _onset_autocorr(self) -> tuple[np.ndarray | None, float]:
        """
        Normalised autocorrelation of a spectral-flux onset curve over the
        centre 60 s, and the curve's frame rate. Computed once per file and
        shared by calculate_bpm and calculate_danceability.

        The onset curve is the positive frame-to-frame rise of log magnitude,
        summed over frequency, with its one-second moving mean removed so
        that only onsets remain. The curve is made zero-mean before the
        autocorrelation (see _normalized_autocorr), so a steady beat gives
        clear peaks at its period. Returns (None, frame_rate) for silence.
        """
        cache = getattr(self, "_onset_ac_cache", None)
        if cache is not None:
            return cache
        hop = self._ONSET_HOP
        seg = self._segment(self._mono(), 60.0)
        frame_rate = self.sr / hop
        if len(seg) < 2048 + hop:
            self._onset_ac_cache = (None, frame_rate)
            return self._onset_ac_cache
        _, _, z = signal.stft(seg, fs=self.sr, nperseg=2048, noverlap=2048 - hop)
        log_mag = np.log1p(100.0 * np.abs(z))
        flux = np.maximum(np.diff(log_mag, axis=1), 0.0).sum(axis=0)
        trend_win = max(1, int(frame_rate))
        flux = np.maximum(flux - np.convolve(flux, np.ones(trend_win) / trend_win, mode="same"), 0.0)
        self._onset_ac_cache = (self._normalized_autocorr(flux), frame_rate)
        return self._onset_ac_cache

    def _beat_pulse(self) -> tuple[float, float]:
        """
        Pulse clarity (0-1) and pulse tempo (BPM, folded into 70-180).

        Clarity is the highest onset autocorrelation at a lag of 50-200 BPM.
        A steady beat repeats its onsets at a fixed lag (high clarity);
        speech, chant and rubato music do not (low clarity), even when they
        are loud and intermittent.
        """
        ac, frame_rate = self._onset_autocorr()
        min_lag = int(frame_rate * 60.0 / 200.0)
        max_lag = int(frame_rate * 60.0 / 50.0)
        if ac is None or max_lag >= len(ac):
            return 0.0, 0.0
        region = ac[min_lag:max_lag]
        best = int(np.argmax(region))
        tempo = 60.0 * frame_rate / (best + min_lag)
        while tempo < 70.0:
            tempo *= 2.0
        while tempo > 180.0:
            tempo /= 2.0
        return float(np.clip(region[best], 0.0, 1.0)), float(tempo)

    def calculate_bpm(self) -> tuple[float, float]:
        """
        Estimate tempo from the onset autocorrelation (see _onset_autocorr).

        Every autocorrelation peak at a lag of 40-240 BPM is weighted by a
        log-normal tempo prior (centre 120 BPM, one octave wide), which
        settles the octave choice between a beat and its half or double.
        The winning lag is refined by parabolic interpolation, because one
        frame is about 3 BPM at 120 BPM.

        Returns (bpm, confidence). Confidence is the autocorrelation at the
        chosen lag (0.01-1): about 0.5-0.9 for a steady beat, below 0.3 for
        free-tempo music and speech. It is never 0 for a finished analysis,
        because 0 marks a track as not analysed (see track_needs_analysis).
        """
        if not self._ensure_loaded():
            return 120.0, 0.0

        try:
            ac, frame_rate = self._onset_autocorr()
            min_lag = max(2, int(frame_rate * 60.0 / 240.0))
            max_lag = int(frame_rate * 60.0 / 40.0)
            if ac is None or max_lag + 1 >= len(ac):
                return 120.0, 0.01

            lags = np.arange(min_lag, max_lag + 1)
            values = ac[lags]
            is_peak = (values > ac[lags - 1]) & (values >= ac[lags + 1]) & (values > 0.0)
            if not np.any(is_peak):
                return 120.0, 0.01

            peak_lags = lags[is_peak]
            peak_bpms = 60.0 * frame_rate / peak_lags
            prior = np.exp(-0.5 * np.log2(peak_bpms / 120.0) ** 2)
            best_lag = int(peak_lags[np.argmax(ac[peak_lags] * prior)])

            # Parabolic interpolation around the integer peak
            y0, y1, y2 = ac[best_lag - 1], ac[best_lag], ac[best_lag + 1]
            denom = y0 - 2.0 * y1 + y2
            offset = 0.5 * (y0 - y2) / denom if denom < 0 else 0.0
            bpm = 60.0 * frame_rate / (best_lag + float(np.clip(offset, -0.5, 0.5)))

            while bpm < 60.0:
                bpm *= 2.0
            while bpm > 180.0:
                bpm /= 2.0

            confidence = float(np.clip(y1, 0.01, 1.0))
            return round(bpm, 1), confidence

        except (ValueError, ZeroDivisionError) as e:
            logger.error(f"BPM calculation failed: {e}")
            return 120.0, 0.0

    # ------------------------------------------------------------------
    # Time signature  (bar repetition -> pulse -> grouping, voted over windows)
    # ------------------------------------------------------------------

    @staticmethod
    def _normalized_autocorr(x: np.ndarray) -> np.ndarray | None:
        """Zero-mean, zero-lag-normalised autocorrelation, non-negative lags
        only. Returns None if the signal is too flat (silence, no rhythmic
        pattern) for periodicity to mean anything."""
        x = x - x.mean()
        if np.std(x) < 1e-9:
            return None
        ac = signal.correlate(x, x, mode="full")
        ac = ac[len(ac) // 2 :]
        return ac / (ac[0] + 1e-12)

    @staticmethod
    def _lag_similarity(rows: np.ndarray, max_lag: int) -> np.ndarray:
        """
        Autocorrelation summed over the rows of a feature matrix, for lags
        0..max_lag-1: how similar the features are to themselves that many
        frames later. Each lag is divided by its overlap length (so long lags
        are not penalised) and the result by its lag-0 value.
        """
        rows = rows - rows.mean(axis=1, keepdims=True)
        n = rows.shape[1]
        nfft = 1 << int(np.ceil(np.log2(2 * n)))
        spectrum = np.fft.rfft(rows, nfft, axis=1)
        ac = np.fft.irfft((spectrum * spectrum.conj()).sum(axis=0), nfft)[:max_lag]
        ac = ac / (n - np.arange(max_lag))
        return ac / (ac[0] + 1e-12)

    @staticmethod
    def _peak_at(curve: np.ndarray, lags, width: int = 1) -> np.ndarray:
        """Highest value of curve within ±width frames of each (fractional) lag."""
        lags = np.asarray(lags, dtype=float)[..., None] + np.arange(-width, width + 1)
        i = np.clip(np.floor(lags).astype(int), 0, len(curve) - 2)
        frac = np.clip(lags - i, 0.0, 1.0)
        return np.max(curve[i] * (1.0 - frac) + curve[i + 1] * frac, axis=-1)

    def _repetition(self, sim: np.ndarray, periods: np.ndarray, beat: float, span: float) -> np.ndarray:
        """
        For each candidate period, how much more the music repeats at its
        multiples (up to span frames) than one and two beats either side of
        them. A real bar length stands out; a lag that is only "some beats
        later" does not. NaN where no multiple fits.
        """
        periods = np.atleast_1d(np.asarray(periods, dtype=float))
        multiples = np.arange(1, int(span // periods.min()) + 1)
        x = periods[:, None] * multiples[None, :]
        valid = x <= span
        x = np.where(valid, x, periods[:, None])
        hi = len(sim) - 3
        nearby = (
            self._peak_at(sim, np.maximum(x - 2 * beat, 1))
            + self._peak_at(sim, np.maximum(x - beat, 1))
            + self._peak_at(sim, np.minimum(x + beat, hi))
            + self._peak_at(sim, np.minimum(x + 2 * beat, hi))
        )
        contrast = self._peak_at(sim, x) - 0.25 * nearby
        counts = valid.sum(axis=1)
        with np.errstate(invalid="ignore"):
            return np.where(counts > 0, (contrast * valid).sum(axis=1) / np.maximum(counts, 1), np.nan)

    def _meter_features(self) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
        """
        Frame features of the analysed span (see _METER_TRIM and
        _METER_MAX_SPAN_S), at _METER_FRAME_RATE:

        * rhythm: rise of log energy in 8 frequency groups (where each
          instrument hits), lightly smoothed;
        * chroma: energy per pitch class, 55 Hz-4 kHz (where the chords change);
        * onset: rise of log energy summed over all bands (the pulse).

        The STFT is done in blocks so a long track does not need one large
        spectrogram in memory. Returns None when the span is too short.
        """
        mono = self._mono()
        trim = int(len(mono) * _METER_TRIM)
        span = self._segment(mono[trim : len(mono) - trim], _METER_MAX_SPAN_S)
        hop = max(1, round(self.sr / _METER_FRAME_RATE))
        nfft = int(2 ** round(np.log2(2048 * self.sr / 44100.0)))
        if len(span) < nfft + 4 * hop:
            return None

        # Bands and semitones are contiguous bin ranges [lo, hi): they are
        # summed with a cumulative sum over bins, not a matrix product, so
        # that the analysis worker processes do not each start BLAS threads.
        freqs = np.fft.rfftfreq(nfft, 1.0 / self.sr)
        edges = np.geomspace(30.0, min(16000.0, self.sr / 2.0 - 1.0), _METER_BANDS + 1)
        band_lo = np.searchsorted(freqs, edges[:-1])
        band_hi = np.searchsorted(freqs, edges[1:])
        empty = band_hi <= band_lo
        band_lo[empty] = np.minimum(band_lo[empty], len(freqs) - 1)
        band_hi[empty] = band_lo[empty] + 1
        pitched = np.flatnonzero((freqs >= 55.0) & (freqs <= 4000.0))
        semitone = np.round(12.0 * np.log2(freqs[pitched] / 440.0)).astype(int)
        starts = np.flatnonzero(np.diff(semitone, prepend=semitone[0] - 1))
        semi_lo = pitched[starts]
        semi_hi = np.append(pitched[starts[1:]], pitched[-1] + 1)
        semi_class = semitone[starts] % 12

        def range_sums(mag: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
            cumulative = np.vstack([np.zeros((1, mag.shape[1]), dtype=np.float64), np.cumsum(mag, axis=0, dtype=np.float64)])
            return (cumulative[hi] - cumulative[lo]).astype(np.float32)

        frames = np.lib.stride_tricks.sliding_window_view(span, nfft)[::hop]
        window = np.hanning(nfft).astype(np.float32)
        bands, chroma = [], []
        for start in range(0, len(frames), 1024):
            mag = np.abs(np.fft.rfft(frames[start : start + 1024] * window, axis=1)).astype(np.float32).T
            bands.append(range_sums(np.log1p(100.0 * mag), band_lo, band_hi) / (band_hi - band_lo)[:, None])
            per_semitone = range_sums(mag, semi_lo, semi_hi)
            folded = np.zeros((12, mag.shape[1]), dtype=np.float32)
            np.add.at(folded, semi_class, per_semitone)
            chroma.append(folded)
        bands = np.concatenate(bands, axis=1)
        chroma = np.concatenate(chroma, axis=1)

        rise = np.maximum(np.diff(bands, axis=1), 0.0)
        onset = rise.sum(axis=0)
        trend_win = max(1, int(_METER_FRAME_RATE))
        onset = np.maximum(onset - np.convolve(onset, np.ones(trend_win) / trend_win, mode="same"), 0.0)
        groups = np.array_split(np.arange(_METER_BANDS), _METER_FLUX_GROUPS)
        rhythm = np.log1p(np.stack([rise[g].sum(axis=0) for g in groups]))
        rhythm = signal.fftconvolve(rhythm, np.array([[0.25, 0.5, 0.25]]), mode="same", axes=1)
        chroma = chroma[:, 1:] / (chroma[:, 1:].sum(axis=0, keepdims=True) + 1e-9)
        return rhythm, chroma, onset

    @staticmethod
    def _refine_beat(onset_ac: np.ndarray, beat: float) -> float:
        """The beat period (frames) refined to this window: the onset
        autocorrelation peak near 8 beats (or fewer, if 8 do not fit), with
        parabolic interpolation."""
        for count in (8, 4, 2, 1):
            lag = count * beat
            if lag * 1.06 + 2 >= len(onset_ac):
                continue
            lo, hi = int(lag * 0.94), int(np.ceil(lag * 1.06))
            i = lo + int(np.argmax(onset_ac[lo : hi + 1]))
            if 0 < i < len(onset_ac) - 1:
                y0, y1, y2 = onset_ac[i - 1], onset_ac[i], onset_ac[i + 1]
                denom = y0 - 2.0 * y1 + y2
                offset = 0.5 * (y0 - y2) / denom if denom < 0 else 0.0
                return (i + offset) / count
            break
        return beat

    def _window_meter(self, rhythm: np.ndarray, chroma: np.ndarray, onset: np.ndarray, beat0: float) -> dict | None:
        """
        Meter evidence of one window (all lengths in frames):

        1. Bar length: the period whose multiples repeat best, in rhythm and
           harmony together (_repetition), between 1 s and 6 s.
        2. Pulse: the division of that period into n equal pulses that puts
           onsets on every grid point, preferring pulses near the detected beat.
        3. Grouping: how many pulses one bar has; when a smaller grouping
           repeats almost as well, it is the bar (two bars of 3/4 are 3/4).

        An odd grouping is kept only if it beats the best common grouping of
        the same pulse (see _ODD_MARGIN). Returns the window's family, its
        common fallback, the pulse and the beat subdivision (for 12/8).
        """
        fr = _METER_FRAME_RATE
        if float(np.std(onset)) < 1e-6:  # silence: no onsets to find a meter in
            return None
        span = rhythm.shape[1]
        max_lag = int(min(span * 0.6, fr * 16.0))
        onset_ac = self._lag_similarity(onset[None, :], max_lag)
        beat = self._refine_beat(onset_ac, beat0)
        rhythm_sim = self._lag_similarity(rhythm, max_lag)
        sim = rhythm_sim + self._lag_similarity(chroma, max_lag)
        limit = max_lag - 2 * beat - 4
        reach = min(24.0 * beat, limit)
        periods = np.arange(max(1.0 * fr, 1.8 * beat), min(6.0 * fr, 14.5 * beat, reach / 2), 0.5)
        if len(periods) == 0:
            return None
        repeat = self._repetition(sim, periods, beat, reach)
        if np.all(np.isnan(repeat)):
            return None
        period = float(periods[int(np.nanargmax(repeat))])

        best, pulses = -np.inf, None
        for n in range(2, 17):
            pulse = period / n
            if not 0.18 * fr <= pulse <= 1.3 * fr:
                continue
            grid = float(np.mean(self._peak_at(onset_ac, np.arange(1, n) * pulse)))
            score = grid * np.exp(-0.5 * (np.log2(pulse / beat) / _PULSE_PRIOR_OCTAVES) ** 2)
            if score > best:
                best, pulses = score, n
        if pulses is None:
            return None
        pulse = period / pulses
        reach = min(24.0 * pulse, limit)

        def repeats(grouping: int, sim_curve: np.ndarray) -> float:
            return float(self._repetition(sim_curve, [grouping * pulse], pulse, reach)[0])

        scores = {m: repeats(m, sim) for m in range(2, pulses + 1) if pulses % m == 0 and m in _METER_FAMILY and 2 * m * pulse <= reach}
        scores = {m: v for m, v in scores.items() if not np.isnan(v)}
        if not scores:
            return None
        top = max(scores, key=scores.get)
        grouping = min(m for m in scores if top % m == 0 and scores[m] >= scores[top] - _GROUPING_TOLERANCE)

        family = _METER_FAMILY[grouping]
        if family not in _COMMON_FAMILIES:
            common = {m: repeats(m, sim) for m in _COMMON_GROUPINGS if 2 * m * pulse <= reach}
            common = {m: v for m, v in common.items() if not np.isnan(v)}
            if not common:
                family = "duple"
            else:
                rival = max(common, key=common.get)
                rhythm_rival = max(repeats(m, rhythm_sim) for m in common)
                if scores[grouping] - common[rival] < _ODD_MARGIN or repeats(grouping, rhythm_sim) - rhythm_rival < _ODD_RHYTHM_MARGIN:
                    family = _METER_FAMILY[rival]

        halves = float(self._peak_at(onset_ac, pulse / 2.0))
        thirds = 0.5 * float(self._peak_at(onset_ac, pulse / 3.0) + self._peak_at(onset_ac, 2.0 * pulse / 3.0))
        return {"family": family, "pulse": pulse, "triplet_lean": thirds - halves}

    def calculate_time_signature(self, bpm: float, tempo_confidence: float) -> tuple[str | None, float]:
        """
        Classify the track's primary time signature.

        The track (without its first and last 5 %) is cut into 30 s windows
        with 15 s overlap. In each window (see _window_meter) the bar length
        is found from how the music repeats, the bar is divided into pulses
        from the onsets, and the pulses per bar give a family: duple (2/4/8),
        triple (3/6/12), or odd (5, 7, 9, 11, 13). The windows then vote:

        * an odd family wins with _ODD_MIN_SHARE of the windows: each odd
          window has already passed a strict check against 4/4 and 3/4, and
          odd-meter songs often have long sections in 4/4;
        * otherwise the larger of duple and triple wins, with at least
          _MIN_DUPLE_SHARE or _MIN_TRIPLE_SHARE of the windows (else no label);
        * a duple meter whose beats divide in three, at a dotted-quarter tempo
          of at most _COMPOUND_MAX_BPM, is 12/8, else 4/4;
          a triple meter is 3/4. 2/4, 6/8 and 6/4 are not reported: on audio
          they differ from 4/4, 12/8 and 3/4 mostly in notation.

        bpm sets the starting beat for each window; each window refines it, so
        a BPM that is a little off (or half or a third of the beat) still
        works. tempo_confidence is not used as a gate: correct analyses of
        real music (Take Five, Everything In Its Right Place) have tempo
        confidences near 0.1. It only rejects a failed BPM (0).

        Returns (label, confidence). confidence is the share of windows that
        agree with the reported family (_MIN_METER_CONFIDENCE-1). label is None
        when the track is too short for _METER_MIN_WINDOWS windows or the vote
        is too split (see above). Known limits: additive meters such
        as 9/8 as 2+2+2+3 (Blue Rondo a la Turk) and changing meters (Schism)
        usually come out as 3/4 or 4/4, and a 12/8 ballad whose detected beat
        is the triplet (At Last) comes out as 3/4.
        """
        if not self._ensure_loaded() or tempo_confidence <= 0.0 or bpm <= 0.0:
            return None, 0.0

        try:
            features = self._meter_features()
            if features is None:
                return None, _MIN_METER_CONFIDENCE
            rhythm, chroma, onset = features
            beat = _METER_FRAME_RATE * 60.0 / bpm
            smooth_win = int(beat / 2.0)
            if smooth_win >= 2:
                kernel = np.hanning(smooth_win + 2)[1:-1]
                chroma = signal.fftconvolve(chroma, (kernel / kernel.sum())[None, :], mode="same", axes=1)

            n = rhythm.shape[1]
            width = int(_METER_WINDOW_S * _METER_FRAME_RATE)
            step = int(_METER_HOP_S * _METER_FRAME_RATE)
            starts = range(0, n - width + 1, step) if n > width else []
            windows = [w for w in (self._window_meter(rhythm[:, s : s + width], chroma[:, s : s + width], onset[s : s + width], beat) for s in starts) if w]
            if len(windows) < _METER_MIN_WINDOWS:
                return None, _MIN_METER_CONFIDENCE

            votes: dict[str, int] = {}
            for w in windows:
                votes[w["family"]] = votes.get(w["family"], 0) + 1
            odd = [f for f in votes if f not in _COMMON_FAMILIES]
            odd_family = max(odd, key=votes.get) if odd else None
            family = "duple" if votes.get("duple", 0) >= votes.get("triple", 0) else "triple"
            if odd_family and votes[odd_family] / len(windows) >= _ODD_MIN_SHARE:
                family = odd_family
            confidence = float(np.clip(votes.get(family, 0) / len(windows), _MIN_METER_CONFIDENCE, 1.0))
            if (family == "duple" and confidence < _MIN_DUPLE_SHARE) or (family == "triple" and confidence < _MIN_TRIPLE_SHARE):
                return None, confidence

            agreeing = [w for w in windows if w["family"] == family]
            pulse_bpm = 60.0 * _METER_FRAME_RATE / float(np.median([w["pulse"] for w in agreeing]))
            if family == "duple":
                compound = np.median([w["triplet_lean"] for w in agreeing]) > _COMPOUND_MARGIN and pulse_bpm <= _COMPOUND_MAX_BPM
                label = "12/8" if compound else "4/4"
            elif family == "triple":
                label = "3/4"
            elif family == "7":
                label = "7/8" if pulse_bpm > _EIGHTH_PULSE_BPM else "7/4"
            else:
                label = {"5": "5/4", "9": "9/8", "11": "11/8", "13": "13/8"}[family]
            return label, confidence

        except (ValueError, ZeroDivisionError, IndexError) as e:
            logger.error(f"Time signature calculation failed: {e}")
            return None, 0.0

    # ------------------------------------------------------------------
    # Musical key  (chromagram + Krumhansl-Schmuckler key profiles)
    # ------------------------------------------------------------------

    def calculate_key(self) -> tuple[str, str, float]:
        """
        Detect musical key using a chromagram correlated against the
        Krumhansl-Schmuckler key profiles — the standard musicology approach.

        Uses the centre 30 s to avoid key changes at intros/outros.

        Returns (key_name, mode, confidence).
        """
        if not self._ensure_loaded():
            return "C", "major", 0.0

        # Conventional enharmonic spelling per mode (circle-of-fifths preference),
        # not a fixed sharps-only table — e.g. "Ab major" rather than "G# major".
        MAJOR_KEY_NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
        MINOR_KEY_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B"]

        # Krumhansl-Schmuckler profiles (normalised later)
        KS_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
        KS_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
        KS_MAJOR = KS_MAJOR / KS_MAJOR.mean()
        KS_MINOR = KS_MINOR / KS_MINOR.mean()

        try:
            mono = self._mono()
            seg = self._segment(mono, 30.0)

            # Use large FFT window for good frequency resolution
            f, mag = self._stft_magnitude(seg, nperseg=8192)

            A4 = 440.0
            chromagram = np.zeros(12)

            for i in range(12):
                # Centre frequency of this chroma bin across all octaves (C1-C8)
                bin_energy = 0.0
                for octave in range(1, 9):
                    centre = A4 * 2.0 ** ((i - 9) / 12.0 + (octave - 4))
                    lower = centre * 2 ** (-0.5 / 12.0)
                    upper = centre * 2 ** (0.5 / 12.0)
                    mask = (f >= lower) & (f < upper)
                    if np.any(mask):
                        bin_energy += np.mean(mag[mask, :])
                chromagram[i] = bin_energy

            # Normalise
            total = chromagram.sum()
            if total < 1e-8:
                return "C", "major", 0.0
            chromagram /= total

            # Correlate rotated chromagram against both profiles for all 12 keys
            best_corr = -np.inf
            best_key = 0
            best_mode = "major"

            for shift in range(12):
                rotated = np.roll(chromagram, shift)
                # Use Pearson correlation (mean-centred)
                r_maj = np.corrcoef(rotated, KS_MAJOR)[0, 1]
                r_min = np.corrcoef(rotated, KS_MINOR)[0, 1]

                # Note: shift=0 means the chromagram's root is at C
                # rolling by +shift means key = MAJOR_KEY_NAMES[shift] / MINOR_KEY_NAMES[shift]
                if not np.isnan(r_maj) and r_maj > best_corr:
                    best_corr = r_maj
                    best_key = shift
                    best_mode = "major"
                if not np.isnan(r_min) and r_min > best_corr:
                    best_corr = r_min
                    best_key = shift
                    best_mode = "minor"

            confidence = float(np.clip((best_corr + 1.0) / 2.0, 0.0, 1.0))
            names = MAJOR_KEY_NAMES if best_mode == "major" else MINOR_KEY_NAMES
            return names[best_key], best_mode, confidence

        except ValueError as e:
            logger.error(f"Key calculation failed: {e}")
            return "C", "major", 0.0

    # ------------------------------------------------------------------
    # Transient strength
    # ------------------------------------------------------------------

    def calculate_transient_strength(self) -> float:
        """
        Ratio of sharp onset events relative to the overall envelope.
        Range 0-1; percussive/electronic music → high, ambient → low.
        """
        if not self._ensure_loaded():
            return 0.1
        try:
            mono = self._mono()
            seg = self._segment(mono, 30.0)

            # High-pass to focus on attack transients, not sustained bass
            nyq = self.sr / 2.0
            b, a = signal.butter(2, 200.0 / nyq, btype="high")
            filtered = signal.filtfilt(b, a, seg)

            # Analytic envelope via Hilbert
            envelope = np.abs(signal.hilbert(filtered))

            # Downsample to a frame rate matched to attack timescales (~500 Hz),
            # keeping the peak of each hop so sharp attacks survive. A per-sample
            # derivative of the raw envelope structurally caps the normalised
            # rate of change at ~1/window_samples, drowning out genuine
            # transients regardless of source material.
            hop = max(1, int(self.sr / 500))
            n_frames = len(envelope) // hop
            if n_frames < 2:
                return 0.1
            frame_env = envelope[: n_frames * hop].reshape(n_frames, hop).max(axis=1)
            frame_sr = self.sr / hop

            # Light smoothing (~4 ms) to denoise without erasing attacks
            win = max(3, int(frame_sr * 0.004))
            smooth_env = np.convolve(frame_env, np.ones(win) / win, mode="same")

            if smooth_env.max() < 1e-9:
                return 0.0

            # First derivative of smoothed envelope → onset events
            diff = np.diff(smooth_env)
            diff = np.maximum(diff, 0.0)  # only rises

            # How much do the sharpest onsets stand out above the track's
            # *typical* rate of change? Dividing each rise by the envelope
            # level immediately preceding it (as before) rewards tracks with
            # near-silent gaps between hits and structurally deflates
            # anything with continuously loud backing — a live mix, a
            # compressed master, reverb tails — even when its actual attacks
            # are sharp (empirically: live/pop/acoustic tracks all collapsed
            # to ~0.12-0.14 regardless of real transient content, while an
            # isolated funk slap-bass groove with silent gaps scored
            # correctly). A crest-factor-style ratio of the extreme rises to
            # the RMS of all rises is scale-invariant and doesn't depend on
            # what else was playing right before the hit.
            rms_rise = float(np.sqrt(np.mean(diff**2)))
            if rms_rise < 1e-9:
                return 0.0
            peak_rise = float(np.percentile(diff, 99.9))
            crest = peak_rise / rms_rise

            # Calibrated against real library tracks: ambient/pad material
            # sits ~4-5, most percussive/rock/electronic material ~6-8,
            # isolated funk/slap-bass transients (e.g. Hancock's
            # "Chameleon") ~9.
            return float(np.clip((crest - 4.0) / 5.5, 0.0, 1.0))

        except ValueError as e:
            logger.error(f"Transient strength calculation failed: {e}")
            return 0.1
