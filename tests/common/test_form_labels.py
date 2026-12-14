"""Tests for src/common/widgets/form_labels.py: form labels are vertically centered on taller fields."""

from pathlib import Path

from PySide6.QtWidgets import QApplication, QCheckBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextEdit, QWidget
import pytest

from src.common.widgets.form_labels import center_form_labels
from src.foundation.asset_paths import resolve_theme_assets

_QSS = (Path(__file__).resolve().parents[2] / "themes" / "dark_mode.qss").read_text(encoding="utf-8")


@pytest.fixture
def themed_app(qapp):
    previous = qapp.styleSheet()
    qapp.setStyleSheet(resolve_theme_assets(_QSS))
    yield qapp
    qapp.setStyleSheet(previous)


def _form():
    host = QWidget()
    form = QFormLayout(host)
    line = QLineEdit()
    form.addRow("Name:", line)
    text = QTextEdit()
    form.addRow("Description:", text)
    form.addRow("", QCheckBox("Flag"))
    row = QHBoxLayout()
    row.addWidget(QLineEdit())
    row.addWidget(QPushButton("Browse..."))
    form.addRow("Folder:", row)
    form.addRow(QLabel("A spanning note"))
    return host, form, line, text


def _label(form, row) -> QLabel:
    return form.itemAt(row, QFormLayout.LabelRole).widget()


def _center_y(widget) -> int:
    return widget.mapTo(widget.window(), widget.rect().center()).y()


def test_label_is_centered_on_its_taller_themed_field(themed_app):
    host, form, line, _text = _form()
    center_form_labels(form)
    host.resize(400, 300)
    host.show()
    QApplication.processEvents()

    label = _label(form, 0)
    assert line.height() > label.fontMetrics().height()  # the themed field is taller than a bare label
    assert label.height() == line.height()
    assert abs(_center_y(label) - _center_y(line)) <= 1


def test_multiline_field_label_stays_at_top_and_nested_layout_row_is_centered(themed_app):
    host, form, _line, _text = _form()
    center_form_labels(form)

    assert _label(form, 1).minimumHeight() == 0  # QTextEdit: label keeps its own height (top of the field)
    assert _label(form, 3).minimumHeight() == form.itemAt(3, QFormLayout.FieldRole).sizeHint().height()
    host.deleteLater()


def test_label_follows_its_field_when_the_field_height_changes(themed_app):
    host, form, line, _text = _form()
    center_form_labels(form)
    host.show()
    QApplication.processEvents()

    line.setFixedHeight(60)  # e.g. a larger UI scale
    QApplication.processEvents()

    assert _label(form, 0).minimumHeight() == 60
    host.deleteLater()
