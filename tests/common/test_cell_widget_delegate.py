"""CellWidgetDelegate: cell widgets fill their column despite the QSS item padding."""

from PySide6.QtWidgets import QHeaderView, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem
import pytest

from src.common.widgets.cell_widget_delegate import use_full_cell_widgets

pytestmark = pytest.mark.usefixtures("qapp")

# The same item padding as themes/dark_mode.qss, set on the table only.
_ITEM_PADDING_QSS = "QTableView::item { padding: 4px 8px; }"


def _table_with_button(qapp, *, full_cell: bool) -> tuple[QTableWidget, QPushButton]:
    table = QTableWidget(1, 2)
    table.setStyleSheet(_ITEM_PADDING_QSS)
    if full_cell:
        use_full_cell_widgets(table)
    table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
    button = QPushButton("Dismiss")
    table.setCellWidget(0, 1, button)
    table.resize(500, 200)
    table.show()
    qapp.processEvents()
    return table, button


def test_default_delegate_clips_cell_widget(qapp):
    """Shows the bug: without the delegate, the padding makes the button narrower than its column."""
    table, button = _table_with_button(qapp, full_cell=False)
    assert button.width() < table.columnWidth(1)


def test_cell_widget_fills_resize_to_contents_column(qapp):
    table, button = _table_with_button(qapp, full_cell=True)
    assert button.width() >= button.sizeHint().width()  # not clipped
    assert table.columnWidth(1) - button.width() <= 1  # only the grid line is left


def test_real_editor_keeps_item_padding(qapp):
    """Only index widgets get the full cell; an inline editor stays aligned with the item text."""
    table, _button = _table_with_button(qapp, full_cell=True)
    table.setItem(0, 0, QTableWidgetItem("text"))
    table.editItem(table.item(0, 0))
    qapp.processEvents()
    editor = table.findChild(QLineEdit)
    assert editor is not None
    assert editor.width() < table.columnWidth(0)
