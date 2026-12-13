"""DeleteEmptyAlbumsDialog: the main action is a filled "Delete" danger button, and danger buttons show a border."""

from pathlib import Path
from types import SimpleNamespace

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QDialogButtonBox, QLabel, QPushButton, QWidget
import pytest

from src.album.album_delete_dialog import DeleteEmptyAlbumsDialog

pytestmark = pytest.mark.usefixtures("qapp")

_QSS = (Path(__file__).resolve().parents[2] / "themes" / "dark_mode.qss").read_text(encoding="utf-8")
_DANGER = QColor("#EA8599")


def _near(color: QColor, target: QColor, tolerance: int = 40) -> bool:
    return all(abs(a - b) <= tolerance for a, b in zip(color.getRgb()[:3], target.getRgb()[:3], strict=True))


def _dialog():
    albums = [SimpleNamespace(album_id=1, album_name="Empty One", album_artist_names="Someone", release_year=2000)]
    dialog = DeleteEmptyAlbumsDialog(albums)
    dialog.setStyleSheet(_QSS)
    dialog.show()
    return dialog


def test_main_action_is_a_default_delete_danger_button(qapp):
    dialog = _dialog()
    qapp.processEvents()
    button = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)

    assert button.text() == "Delete"
    assert button.property("danger") is True
    assert button.isDefault()

    image = button.grab().toImage()
    center = image.pixelColor(image.width() // 2, 2)  # above the text, inside the fill
    assert _near(center, _DANGER), center.name()
    dialog.close()


def test_plain_danger_button_has_a_visible_border(qapp):
    host = QWidget()
    host.setStyleSheet(_QSS)
    button = QPushButton("Remove", host)
    button.setProperty("danger", True)
    button.setAutoDefault(False)
    button.resize(120, 32)
    host.show()
    qapp.processEvents()

    image = button.grab().toImage()
    middle = image.height() // 2
    edge = image.pixelColor(0, middle)
    inside = image.pixelColor(4, middle)
    assert edge != inside, "the border must differ from the fill at rest"
    assert edge.red() > edge.blue(), f"the border should be danger pink, got {edge.name()}"
    host.close()


def test_warning_label_uses_the_theme_danger_style(qapp):
    dialog = _dialog()
    label = dialog.findChild(QLabel, "DeleteWarning")

    assert label.property("danger") is True
    assert "<font" not in label.text()  # no hard-coded HTML color
    assert label.text().startswith("Warning:")
    assert _near(label.palette().color(label.foregroundRole()), _DANGER)
    dialog.close()
