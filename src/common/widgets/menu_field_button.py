"""A QPushButton with a popup menu that looks like a combo-box field: left-aligned, padded text."""

from PySide6.QtWidgets import QPushButton, QStyle, QStyleOptionButton, QStylePainter


class MenuFieldButton(QPushButton):
    """QPushButton with a menu whose QSS `text-align: left` keeps the QSS left padding.

    QToolButton ignores `text-align`, so a combo-like picker must be a QPushButton.
    But for a QPushButton with a menu, the style sheet style draws a left-aligned
    label from the whole button rect, so the text touches the left border. This
    draws the frame and menu indicator as usual, then draws the label in the
    padded contents rect that the button would have without a menu.
    """

    def paintEvent(self, event):
        painter = QStylePainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)

        frame = QStyleOptionButton(option)
        frame.text = ""
        painter.drawControl(QStyle.CE_PushButton, frame)

        label = QStyleOptionButton(option)
        label.features &= ~QStyleOptionButton.HasMenu
        label.rect = self.style().subElementRect(QStyle.SE_PushButtonContents, label, self)
        painter.drawControl(QStyle.CE_PushButtonLabel, label)
