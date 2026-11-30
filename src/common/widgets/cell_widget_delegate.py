"""Item delegate that gives table cell widgets the full cell, not the padded text area."""

from PySide6.QtWidgets import QAbstractItemView, QStyledItemDelegate


class CellWidgetDelegate(QStyledItemDelegate):
    """Lets widgets set with setCellWidget/setIndexWidget fill their whole cell.

    dark_mode.qss pads every ``QTableView::item`` (4px 8px). The default delegate
    places index widgets in that padded area, so a widget is 16px narrower than
    its column, but ResizeToContents sizes the column to the widget's size hint
    without the padding, so buttons get clipped. Real editors keep the padding,
    so typed text stays aligned with the displayed text.
    """

    def updateEditorGeometry(self, editor, option, index):
        view = self.parent()
        if isinstance(view, QAbstractItemView) and view.indexWidget(index) is editor:
            editor.setGeometry(option.rect)
            return
        super().updateEditorGeometry(editor, option, index)


def use_full_cell_widgets(view: QAbstractItemView) -> None:
    """Install CellWidgetDelegate on ``view`` so its cell widgets fill their cells."""
    view.setItemDelegate(CellWidgetDelegate(view))
