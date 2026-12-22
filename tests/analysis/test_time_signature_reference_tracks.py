"""
calculate_time_signature on real recordings with a known meter (the list in
scripts/time_signature_reference.py). It needs the local music library and
takes about a minute on 8 cores, so it only runs when asked:

    YAKTRACK_REFERENCE_AUDIO=1 .venv/bin/python -m pytest tests/analysis/test_time_signature_reference_tracks.py

The minimums below are the results of the calibration run less a small
margin. A change that makes them fail must be checked against the full
script output, not "fixed" by lowering them.
"""

from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path
import sys

import pytest

# Imported by name (not from a file location) so that the worker processes
# can import it too when they unpickle reference.analyse.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import time_signature_reference as reference

pytestmark = pytest.mark.skipif(os.environ.get("YAKTRACK_REFERENCE_AUDIO") != "1" or not reference.LIBRARY_ROOT.is_dir(), reason="set YAKTRACK_REFERENCE_AUDIO=1; needs the local music library")

# Odd labels on plain 4/4 or 3/4 songs that are known and accepted: Hey Ya!
# has one 2/4 bar in each 22-beat phrase, so its loop really is 11 beats long.
_KNOWN_ODD_FALSE_POSITIVES = {"OutKast/Speakerboxxx_The Love Below/09 - Hey Ya!.flac"}

_ODD_LABELS = {"5/4", "7/4", "7/8", "9/8", "11/8", "13/8"}


@pytest.fixture(scope="module")
def results():
    tracks = [t for t in reference.REFERENCE_TRACKS if (reference.LIBRARY_ROOT / t[0]).exists()]
    workers = max(1, (os.cpu_count() or 2) - 1)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        labels = {r[0]: r[3] for r in pool.map(reference.analyse, [t[0] for t in tracks])}
    return [(path, expected, acceptable, group, labels[path]) for path, expected, acceptable, group in tracks]


def _outcomes(results, group):
    return [reference.classify(label, expected, acceptable) for _, expected, acceptable, g, label in results if g == group]


@pytest.mark.parametrize(
    "path, expected",
    [
        ("Pink Floyd/The Dark Side of the Moon/06 - Money.flac", "7/4"),
        ("Dave Brubeck/Time Out/03 - Take Five.flac", "5/4"),
        ("Dave Brubeck/At Carnegie Hall/06 - Take Five (Live).flac", "5/4"),
        ("Peter Gabriel/Peter Gabriel/02 - Solsbury Hill.flac", "7/4"),
        ("The Dave Brubeck Quartet/Time Further Out/03 - Unsquare Dance.flac", "7/4"),
        ("Radiohead/In Rainbows/01 - 15 Step.flac", "5/4"),
        ("R.E.M./Automatic For The People/04 - Everybody Hurts.flac", "12/8"),
    ],
)
def test_famous_meters_are_exact(results, path, expected):
    found = {p: label for p, *_, label in results}
    if path not in found:
        pytest.skip(f"not in the library: {path}")
    assert found[path] == expected


def test_plain_four_four_and_three_four_songs_get_no_odd_label(results):
    wrong = [(path, label) for path, _, _, group, label in results if group != "odd" and label in _ODD_LABELS and path not in _KNOWN_ODD_FALSE_POSITIVES]
    assert wrong == []


def test_twelve_eight_only_on_triple_feel_songs(results):
    wrong = [(path, label) for path, _, _, group, label in results if group in ("anchor44", "swing44", "triple") and label == "12/8"]
    assert wrong == []


@pytest.mark.parametrize("group, minimum_right", [("odd", 14), ("compound", 6), ("triple", 17), ("anchor44", 37), ("swing44", 16)])
def test_group_minimums(results, group, minimum_right):
    # "right" = exact or an acceptable label. Calibration run: odd 15/24,
    # compound 7/16, triple 18/19, anchor44 38/39, swing44 17/18.
    outcomes = _outcomes(results, group)
    assert sum(o in ("exact", "ok") for o in outcomes) >= minimum_right, outcomes
