from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
from sqlalchemy.exc import SQLAlchemyError

from src.foundation.censor import censor_text
from src.foundation.logger_config import logger


class ScrollingLabel(QLabel):
    """
    A QLabel that smoothly scrolls its text from right to left when the text
    is too wide to fit inside the widget.  When the text fits, it just sits
    centred like a normal label.

    How it works:
    - A QTimer fires every ~40 ms (≈25 fps).
    - Each tick we nudge an internal pixel offset forward by `scroll_speed`.
    - paintEvent draws the text at that offset so it glides across.
    - Once the text has fully scrolled off the left edge we reset the offset
      back to the start and pause briefly before repeating.
    """

    def __init__(self, text="", scroll_speed=1, pause_ms=1500, parent=None):
        super().__init__(text, parent)
        self.scroll_speed = scroll_speed  # pixels per tick
        self._pause_ms = pause_ms  # gap before/after a scroll cycle
        self._offset = 0  # current horizontal scroll position
        self._paused = False  # True while we're in the pause gap

        # The timer drives the animation
        self._timer = QTimer(self)
        self._timer.setInterval(40)  # ~25 fps, smooth enough
        self._timer.timeout.connect(self._tick)

        self.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)

    # ── Public helpers ────────────────────────────────────────────────────────

    def setText(self, text):
        """Override so we restart the scroll whenever the text changes."""
        super().setText(text)
        self._reset()

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _reset(self):
        self._offset = 0
        self._paused = False
        self._timer.stop()
        self.update()  # force a repaint with the new text
        self._maybe_start()  # only start the timer if scrolling is needed

    def _maybe_start(self):
        """Start the timer only when the text is actually wider than the widget."""
        fm = self.fontMetrics()
        text_w = fm.horizontalAdvance(self.text())
        if text_w > self.width():
            # Short pause before the text starts moving so the user can read
            # the beginning first.
            QTimer.singleShot(self._pause_ms, self._start_scroll)

    def _start_scroll(self):
        if not self._timer.isActive():
            self._timer.start()

    def _tick(self):
        if self._paused:
            return
        self._offset += self.scroll_speed
        fm = self.fontMetrics()
        text_w = fm.horizontalAdvance(self.text())
        # Once the text has scrolled fully off the left edge, reset with a pause
        if self._offset > text_w + self.width() // 2:
            self._offset = 0
            self._paused = True
            QTimer.singleShot(self._pause_ms, self._unpause)
        self.update()

    def _unpause(self):
        self._paused = False

    # ── Drawing ───────────────────────────────────────────────────────────────

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Re-check whether scrolling is needed after the widget is resized
        self._reset()

    def minimumSizeHint(self):
        """Never demand the full text width from the layout.

        A plain QLabel reports its whole (unwrapped) text width as the
        minimum it can occupy. Inside the player dock that flows straight up
        into QMainWindow's minimum size, so a long track title forces the
        whole window wider than the screen and shoves the dock off-screen
        (even in fullscreen). This label scrolls text that doesn't fit, so a
        narrow minimum is safe.
        """
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, event):
        fm = self.fontMetrics()
        text_w = fm.horizontalAdvance(self.text())

        if text_w <= self.width():
            # Text fits — just draw it normally (centred)
            super().paintEvent(event)
            return

        # Text is too long — draw it at the current scroll offset
        from PySide6.QtGui import QPainter

        painter = QPainter(self)
        painter.setClipRect(self.rect())
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.setFont(self.font())
        y = (self.height() + fm.ascent() - fm.descent()) // 2
        painter.drawText(-self._offset, y, self.text())
        painter.end()


class _ElidingLabel(QLabel):
    """QLabel that elides overflowing text with an ellipsis instead of
    demanding its full text width from the layout.

    Same rationale as ScrollingLabel.minimumSizeHint: a plain QLabel's
    minimum width is its entire text width, which propagates into the player
    dock and then QMainWindow's minimum size, pushing the window past the
    screen edge on long artist/album strings.
    """

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._full_text = text or ""

    def setText(self, text):
        self._full_text = text or ""
        self._apply_elision()
        self.updateGeometry()  # the size hint follows the full text

    def text(self):
        return self._full_text

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_elision()

    def _apply_elision(self):
        elided = self.fontMetrics().elidedText(self._full_text, Qt.ElideRight, self.width())
        super().setText(elided)

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())

    def sizeHint(self):
        """Ask for the full text width; the layout gives less and the text elides."""
        self.ensurePolished()  # the QSS font sets the width
        return QSize(self.fontMetrics().horizontalAdvance(self._full_text) + 2, super().sizeHint().height())


class TrackInfoWidget(QWidget):
    """
    A two-line display: track name, then "artist · album (year)".

    - Track name  → text-primary color (#b8c0f0), scrolls if too long
    - Artist name → accent blue-purple (#8599ea), clickable → opens ArtistEditor
    - Album name  → muted text (#7a82a8), clickable → opens AlbumEditor
    """

    shuffle_library_requested = Signal()

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self._current_track = None

        self.setObjectName("PlayerTrackInfo")
        layout = QVBoxLayout(self)
        layout.setSpacing(1)
        layout.setContentsMargins(0, 0, 0, 0)

        # Track title row — scrolling label
        self.title_label = ScrollingLabel("")
        self.title_label.setAlignment(Qt.AlignCenter)
        self.title_label.setObjectName("PlayerTrackLabel")
        self.title_label.setMinimumWidth(180)

        # Artist label — display only (editing via context menu on PlayerUI)
        self.artist_label = _ElidingLabel("")
        self.artist_label.setAlignment(Qt.AlignCenter)
        self.artist_label.setObjectName("PlayerArtistLabel")

        # Album label — display only (editing via context menu on PlayerUI)
        self.album_label = _ElidingLabel("")
        self.album_label.setAlignment(Qt.AlignCenter)
        self.album_label.setObjectName("PlayerAlbumLabel")

        # Idle row: a hint and the one action, as the shared EmptyState has
        self.idle_row = QWidget()
        idle_layout = QHBoxLayout(self.idle_row)
        idle_layout.setContentsMargins(0, 0, 0, 0)
        idle_layout.setSpacing(8)
        hint = QLabel("Double-click a track, or")
        hint.setProperty("textRole", "muted")
        shuffle = QPushButton("Shuffle library", objectName="EmptyStateAction", cursor=Qt.PointingHandCursor)
        shuffle.clicked.connect(self.shuffle_library_requested)
        idle_layout.addStretch()
        idle_layout.addWidget(hint)
        idle_layout.addWidget(shuffle)
        idle_layout.addStretch()
        self.idle_row.hide()

        # Artist and album share one line under the title: "Artist · Album (Year)"
        self.album_separator = QLabel("·")
        self.album_separator.setProperty("textRole", "muted")
        byline = QHBoxLayout()
        byline.setSpacing(6)
        byline.addStretch()
        for widget in (self.artist_label, self.album_separator, self.album_label):
            byline.addWidget(widget)
        byline.addStretch()

        layout.addWidget(self.title_label)
        layout.addLayout(byline)
        layout.addWidget(self.idle_row)

    # ── Public API ────────────────────────────────────────────────────────────

    def update_track(self, track):
        """Populate the labels from a track ORM object."""
        self._current_track = track
        if track is None:
            self.clear()
            return
        self._set_idle(False)

        title = getattr(track, "track_name", "") or "Unknown Title"
        self.title_label.setText(censor_text(title))

        # Artist
        artist_name = ""
        try:
            artist_name = getattr(track, "primary_artist_names", "") or ""
            if not artist_name:
                artists = getattr(track, "artists", []) or []
                if artists:
                    artist_name = getattr(artists[0], "artist_name", "") or ""
        except SQLAlchemyError as e:
            logger.warning(f"Could not load artist name for track: {e}")
        self.artist_label.setText(artist_name)
        # Hide the row entirely when there's nothing to show
        self.artist_label.setVisible(bool(artist_name))

        # Album (with release year in parentheses if available)
        album_name = getattr(track, "album_name", "") or ""
        release_year = getattr(track, "release_year", None)
        censored_album_name = censor_text(album_name)
        if album_name and release_year:
            album_display = f"{censored_album_name} ({release_year})"
        else:
            album_display = censored_album_name
        self.album_label.setText(album_display)
        self.album_label.setVisible(bool(album_name))
        self.album_separator.setVisible(bool(artist_name and album_name))

    def clear(self):
        """Show the idle message: what plays here, and how to start."""
        self._current_track = None
        self._set_idle(True)
        self.title_label.setText("Nothing playing")
        for label in (self.artist_label, self.album_label):
            label.setText("")
            label.hide()
        self.album_separator.hide()

    def _set_idle(self, idle: bool):
        """Switch between the track labels and the idle row; QSS [idle] mutes the title."""
        self.setProperty("idle", idle)
        self.idle_row.setVisible(idle)
        self.title_label.style().unpolish(self.title_label)
        self.title_label.style().polish(self.title_label)
