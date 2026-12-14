"""Vertically center QFormLayout labels on their (taller) fields."""

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QAbstractScrollArea, QFormLayout, QLabel


class _LabelHeightFollower(QObject):
    """Keeps a label's minimum height equal to its field's height (e.g. after a UI-scale change)."""

    def __init__(self, label: QLabel, field):
        super().__init__(label)
        self._label = label
        field.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Resize:
            self._label.setMinimumHeight(event.size().height())
        return False


def center_form_labels(form: QFormLayout) -> None:
    """Center each text label of `form` vertically on its field.

    QFormLayout gives a label only its own height, and setLabelAlignment(AlignVCenter)
    has no effect on that, so a label sits at the top of a taller themed field. A
    label as tall as its field centers its text (QLabel's default AlignVCenter).

    Call it after the rows are added. Multi-line fields (text edits, lists) are left
    alone, so their labels stay at the top; empty labels and spanning rows are skipped.
    """
    for row in range(form.rowCount()):
        label_item = form.itemAt(row, QFormLayout.LabelRole)
        field_item = form.itemAt(row, QFormLayout.FieldRole)
        if label_item is None or field_item is None:
            continue
        label = label_item.widget()
        if not isinstance(label, QLabel) or not label.text():
            continue
        field = field_item.widget()
        if isinstance(field, QAbstractScrollArea):
            continue
        if field is not None:
            label.setMinimumHeight(field.sizeHint().height())
            _LabelHeightFollower(label, field)
        else:  # a nested layout (e.g. an edit plus a button)
            label.setMinimumHeight(field_item.sizeHint().height())
