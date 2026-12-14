"""dark_mode.qss: secondary text colors meet WCAG AA contrast (4.5:1) on the surfaces they are drawn on."""

from pathlib import Path
import re

import pytest

_QSS = (Path(__file__).resolve().parents[2] / "themes" / "dark_mode.qss").read_text(encoding="utf-8")

_BASE = "#0b0c10"
_DIALOG = "#11121a"
_DETAIL_CARD = "#1a1b26"
_SELECTED_ALBUM_TILE = "#1d2131"  # rgba(133, 153, 234, 0.15) over the base
_AA = 4.5


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color.lstrip("#")[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(fg: str, bg: str) -> float:
    high, low = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _rule_color(selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{[^}]*?(?<![-\w])color:\s*(#[0-9a-fA-F]{6})", _QSS)
    assert match, f"no color in rule {selector}"
    return match.group(1)


def test_old_dim_color_is_not_used_for_text():
    # #555e7a is about 3:1 on the base, so it may stay only on non-text parts (handles, graphics).
    text_colors = re.findall(r"(?<![-\w])color:\s*(#[0-9a-fA-F]{6})", _QSS)
    assert "#555e7a" not in [c.lower() for c in text_colors]


@pytest.mark.parametrize(
    ("selector", "backgrounds"),
    [
        ('QLabel[textRole="muted"]', (_BASE, _DIALOG, _DETAIL_CARD)),
        ('QLabel[textRole="note"]', (_BASE, _DIALOG, _DETAIL_CARD, _SELECTED_ALBUM_TILE)),
        ('QLabel[textRole="placeholder"]', (_BASE, _DIALOG, _DETAIL_CARD)),
        ("QToolButton#SelectionBarClose", (_DETAIL_CARD,)),
        ('QLabel#AlbumTabTitle[mixed="true"]', (_DETAIL_CARD,)),
        ("QLabel#VirtualAppearanceEmpty", (_DETAIL_CARD,)),
        ("QStatusBar", (_BASE,)),
    ],
)
def test_secondary_text_meets_aa_on_its_surfaces(selector, backgrounds):
    color = _rule_color(selector)
    for bg in backgrounds:
        assert _contrast(color, bg) >= _AA, f"{selector} {color} on {bg}: {_contrast(color, bg):.2f}:1"


_SELECTED_TABLE_ROW = "#2e344e"  # rgba(133, 153, 234, 0.25) over the dialog surface


@pytest.mark.parametrize("score", [0.95, 0.7, 0.3])
def test_match_confidence_colors_meet_aa_on_table_surfaces(score):
    from src.common.match_confidence import confidence_color

    color = confidence_color(score).name()
    for bg in (_BASE, _DIALOG, _DETAIL_CARD, _SELECTED_TABLE_ROW):
        assert _contrast(color, bg) >= _AA, f"score {score} {color} on {bg}: {_contrast(color, bg):.2f}:1"
