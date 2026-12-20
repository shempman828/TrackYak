"""Interactive 0-10 rating shown as five stars (one star = 2 points), in 0.5 steps."""

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import QWidget

_MAX_RATING = 10.0
_STEP = 0.5
_STARS = 5  # as the track list draws user_rating
_PER_STAR = _MAX_RATING / _STARS
_OFF_COLOR = QColor(122, 130, 168, 90)  # track list: muted text at 35%
_ON_COLOR = QColor("#EAD685")  # track list ratingColor (gold)


class RatingStarsWidget(QWidget):
    """Interactive 0-10 rating as five stars, in 0.5 steps (mouse or keyboard)."""

    rating_changed = Signal(float)  # Emits new rating

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(100)
        self.setMinimumHeight(30)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)  # hover preview without a pressed button
        self.setAccessibleName("Rating")

        self.rating = 0.0
        self.hover_rating = 0.0
        self.is_hovering = False
        self.is_dragging = False
        self._refresh_accessible_text()

    def set_current_file(self, file_path):
        """No-op kept for the player dock; the dock tracks the playing file itself."""

    def set_rating(self, rating):
        """Set rating, clamped between 0 and 10, without emitting rating_changed."""
        self.rating = self._clamp(float(rating or 0.0))
        self._refresh_accessible_text()
        self.update()

    def mousePressEvent(self, event):
        """Start rating on mouse press."""
        if event.button() == Qt.LeftButton:
            self._update_rating(self._calculate_rating_from_pos(event.position()))
            self.is_dragging = True

    def mouseMoveEvent(self, event):
        """Preview the rating under the cursor; apply it while dragging."""
        rating = self._calculate_rating_from_pos(event.position())
        if self.is_dragging and event.buttons() & Qt.LeftButton and rating != self.rating:
            self._update_rating(rating)
        self.hover_rating = rating
        self.is_hovering = True
        self.update()

    def mouseReleaseEvent(self, event):
        """Finalize rating on mouse release."""
        if event.button() == Qt.LeftButton:
            self.is_dragging = False

    def leaveEvent(self, event):
        """Reset hover when cursor leaves widget."""
        self.is_hovering = False
        self.hover_rating = 0.0
        self.update()

    def keyPressEvent(self, event):
        """Left/Right (or Down/Up) step by 0.5; Home/End go to 0/10."""
        key = event.key()
        if key in (Qt.Key_Right, Qt.Key_Up):
            new_rating = self.rating + _STEP
        elif key in (Qt.Key_Left, Qt.Key_Down):
            new_rating = self.rating - _STEP
        elif key == Qt.Key_Home:
            new_rating = 0.0
        elif key == Qt.Key_End:
            new_rating = _MAX_RATING
        else:
            super().keyPressEvent(event)
            return
        new_rating = self._clamp(new_rating)
        if new_rating != self.rating:
            self._update_rating(new_rating)
        event.accept()

    def _update_rating(self, rating: float):
        """Set rating and notify listeners immediately."""
        self.rating = rating
        self._refresh_accessible_text()
        self.rating_changed.emit(rating)
        self.update()

    def _refresh_accessible_text(self) -> None:
        # No tooltip: it opens under the cursor and covers the stars while
        # the user picks a value. Screen readers get the value from here.
        self.setAccessibleDescription(f"{self.rating:g} of {_MAX_RATING:g}")

    @staticmethod
    def _clamp(rating: float) -> float:
        return max(0.0, min(_MAX_RATING, rating))

    def _star_geometry(self):
        """Return (star_size, spacing, start_x, start_y) shared by painting and hit-testing."""
        star_size = max(1, min(self.height() - 4, 16))
        spacing = star_size * 0.25
        total_width = _STARS * star_size + (_STARS - 1) * spacing
        start_x = max(0, (self.width() - total_width) / 2)
        start_y = (self.height() - star_size) / 2
        return star_size, spacing, start_x, start_y

    def paintEvent(self, event):
        """Render the stars with hover and current rating."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        star_size, spacing, start_x, start_y = self._star_geometry()
        display_rating = self.hover_rating if self.is_hovering else self.rating

        for i in range(_STARS):
            star_x = start_x + i * (star_size + spacing)
            star_fill = max(0.0, min(1.0, (display_rating - i * _PER_STAR) / _PER_STAR))
            self._draw_star(painter, star_x, start_y, star_size, star_fill)

        painter.end()

    def _draw_star(self, painter, x, y, size, fill):
        """Draw a single 5-pointed star with partial fill."""
        cx, cy = x + size / 2, y + size / 2
        outer_r, inner_r = size / 2, size / 2 * 0.5

        path = QPainterPath()
        for i in range(10):
            r = outer_r if i % 2 == 0 else inner_r
            angle = -math.pi / 2 + i * (math.pi / 5)
            point = QPointF(cx + r * math.cos(angle), cy + r * math.sin(angle))
            if i == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
        path.closeSubpath()

        painter.save()
        painter.setPen(Qt.NoPen)
        painter.fillPath(path, _OFF_COLOR)
        if fill > 0.0:
            painter.setClipRect(QRectF(x, y, size * min(1.0, fill), size))
            painter.fillPath(path, _ON_COLOR)
        painter.restore()

    def _calculate_rating_from_pos(self, pos) -> float:
        """Return rating based on mouse position, snapped to 0.5 steps (quarter stars)."""
        star_size, spacing, start_x, _ = self._star_geometry()
        cell = star_size + spacing
        rel_x = pos.x() - start_x

        if rel_x < 0:
            return 0.0

        star_index = int(rel_x / cell)
        if star_index >= _STARS:
            return _MAX_RATING

        # The zones use the star's drawn width, not the wider cell, so the
        # click zone matches how _draw_star fills it.
        pos_in_star = min(1.0, (rel_x - star_index * cell) / star_size)
        quarters = max(1, math.ceil(pos_in_star * 4))
        return self._clamp(star_index * _PER_STAR + quarters * _STEP)

    def sizeHint(self):
        """Provide sensible default size."""
        return self.minimumSize()
