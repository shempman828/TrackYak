"""Shared empty-state block: an icon tile, a title, a muted hint and an optional action, centered."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPainter, QPalette
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from src.foundation.asset_paths import icon


class EmptyState(QWidget):
    """Tell the user why a list is empty and what to do next. An empty part is hidden.

    Style: QSS #EmptyState, #EmptyStateIcon (tile; its `color` tints the icon), #EmptyStateTitle,
    #EmptyStateHint, #EmptyStateAction. Connect `action.clicked` for the action.
    `needs_content`: the host's controls that cannot act on an empty list; they are disabled while this shows.
    """

    def __init__(self, icon_name: str = "", title: str = "", hint: str = "", action: str = "", parent=None, needs_content=()):
        super().__init__(parent)
        self.needs_content = list(needs_content)
        self.setObjectName("EmptyState")
        self.icon = QLabel(objectName="EmptyStateIcon", alignment=Qt.AlignCenter)
        self.title = QLabel(objectName="EmptyStateTitle", alignment=Qt.AlignCenter, wordWrap=True)
        self.hint = QLabel(objectName="EmptyStateHint", alignment=Qt.AlignCenter, wordWrap=True)
        self.action = QPushButton(objectName="EmptyStateAction", cursor=Qt.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(0)
        layout.addStretch(2)
        for widget, gap in ((self.icon, 14), (self.title, 4), (self.hint, 16), (self.action, 0)):
            # A wrapped label needs the full width (it centers its own text) to get its height right.
            layout.addWidget(widget, 0, Qt.AlignHCenter if widget in (self.icon, self.action) else Qt.Alignment())
            layout.addSpacing(gap)
        layout.addStretch(3)
        self.set_content(icon_name, title, hint, action)

    def setVisible(self, visible: bool) -> None:
        super().setVisible(visible)
        for widget in self.needs_content:
            widget.setEnabled(not visible)

    def set_content(self, icon_name: str = "", title: str = "", hint: str = "", action: str = "") -> None:
        """Show these parts; a part with no value is hidden."""
        if icon_name:
            self.icon.ensurePolished()
            pixmap = icon(icon_name).pixmap(QSize(26, 26))
            painter = QPainter(pixmap)  # one tint for every icon: the tile's QSS color
            painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
            painter.fillRect(pixmap.rect(), self.icon.palette().color(QPalette.WindowText))
            painter.end()
            self.icon.setPixmap(pixmap)
        self.icon.setVisible(bool(icon_name))
        for widget, text in ((self.title, title), (self.hint, hint), (self.action, action)):
            widget.setText(text)
            widget.setVisible(bool(text))
