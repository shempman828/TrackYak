"""Shared color/label convention for 0.0-1.0 fuzzy-match confidence scores."""

from __future__ import annotations

from PySide6.QtGui import QColor

HIGH_CONFIDENCE = 0.8
MEDIUM_CONFIDENCE = 0.6

# dark_mode.qss palette (green, accent, pink): each is AA (4.5:1) on the base and
# surface colors. Qt.darkGreen/darkBlue/darkRed were near-invisible on the dark theme.
STRONG_COLOR = "#99EA85"
POSSIBLE_COLOR = "#8599ea"
WEAK_COLOR = "#EA8599"


def confidence_color(score: float) -> QColor:
    """Color for a match score: green (strong), blue (possible), red (weak)."""
    if score > HIGH_CONFIDENCE:
        return QColor(STRONG_COLOR)
    if score > MEDIUM_CONFIDENCE:
        return QColor(POSSIBLE_COLOR)
    return QColor(WEAK_COLOR)


def confidence_label(score: float) -> str:
    """Short human-readable label for a match score."""
    if score > HIGH_CONFIDENCE:
        return "Strong match"
    if score > MEDIUM_CONFIDENCE:
        return "Possible match"
    return "Weak match — verify"
