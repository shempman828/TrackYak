"""dark_mode.qss: dialog button labels fit their buttons (no cut-off text)."""

from pathlib import Path
import re

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton
import pytest

from src.common.dialogs import delete_confirmation
from src.foundation.asset_paths import resolve_theme_assets

_QSS = (Path(__file__).resolve().parents[2] / "themes" / "dark_mode.qss").read_text(encoding="utf-8")


def _rules():
    for match in re.finditer(r"([^{}]*)\{([^}]*)\}", _QSS):
        selector = re.sub(r"/\*.*?\*/", "", match.group(1), flags=re.S).strip()
        yield selector, match.group(2)


def test_no_pseudo_state_button_rule_changes_text_width():
    # Qt sizes a button from its plain state; a wider font on :default/:checked/:hover overflows it.
    offenders = [s for s, body in _rules() if "QPushButton" in s and re.search(r":(default|checked|hover|pressed|focus)", s) and re.search(r"font-weight:(?!\s*normal)|letter-spacing|font-size", body)]
    assert offenders == []


def test_message_box_buttons_have_no_qss_min_width():
    for selector, body in _rules():
        if "QMessageBox" in selector and "QPushButton" in selector:
            assert "min-width" not in body, selector


@pytest.fixture
def themed_app(qapp):
    previous = qapp.styleSheet()
    qapp.setStyleSheet(resolve_theme_assets(_QSS))
    yield qapp
    qapp.setStyleSheet(previous)


def test_delete_tracks_dialog_buttons_fit_their_labels(themed_app):
    widths = {}

    def inspect():
        box = next(w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible())
        for button in box.findChildren(QPushButton):
            widths[button.text()] = (button.width(), button.sizeHint().width(), QFontMetrics(button.font()).horizontalAdvance(button.text()))
        box.reject()

    QTimer.singleShot(0, inspect)
    delete_confirmation.confirm_delete_with_file_option(None, "Delete Tracks", "Delete 1 track(s)?")

    assert set(widths) == {"Remove from Library", "Delete File(s) Too", "Cancel"}
    for label, (width, hint, text_width) in widths.items():
        assert width >= hint, label
        assert width > text_width, label
