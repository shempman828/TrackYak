from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout
from sqlalchemy.exc import SQLAlchemyError

from src.album.edit.base_album_edit import AlbumEditor
from src.album.view.album_widget import ScrollableAlbumFlow
from src.foundation.logger_config import logger
from src.publisher.publisher_hierarchy import get_publisher_albums


class PublisherAlbumsWindow(QDialog):
    """Popup dialog that loads and displays a publisher's albums on demand."""

    # Emitted after an album is edited from this window, so the owning
    # publisher detail panel and tree (whose album counts are otherwise
    # left stale) can refresh themselves.
    albums_changed = Signal()

    def __init__(self, controller, publisher, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.publisher = publisher
        self.setWindowTitle(f"Albums — {publisher.publisher_name}")
        self.resize(1000, 700)
        self._init_ui()
        self._load_albums()

    def _init_ui(self):
        """Build the status label and the album grid."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        self.title_label = QLabel(objectName="PublisherAlbumsTitle")
        layout.addWidget(self.title_label)
        self.status_label = QLabel("Loading albums...")
        self.status_label.setProperty("textRole", "muted")
        layout.addWidget(self.status_label)

        # ScrollableAlbumFlow handles the scroll area + grid layout correctly
        self.flow = ScrollableAlbumFlow(albums=[], album_size=160)
        self.flow.albumDoubleClicked.connect(self._open_album_editor)
        layout.addWidget(self.flow, 1)
        self.empty_label = QLabel("This publisher and its sub-publishers have no albums.")
        self.empty_label.setProperty("textRole", "placeholder")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.hide()
        layout.addWidget(self.empty_label, 1)

    def _open_album_editor(self, album):
        """Open the album editor for a double-clicked album, then reload the grid."""
        try:
            fresh = self.controller.get.get_entity_object("Album", album_id=album.album_id)
            if fresh:
                album = fresh
        except SQLAlchemyError as e:
            logger.error(f"Error refreshing album {album.album_id} before editing: {e!s}")
            return

        dialog = AlbumEditor(self.controller, album, self)
        dialog.exec()
        self._load_albums()
        self.albums_changed.emit()

    def _load_albums(self):
        """Load the publisher's albums into the grid and update the status label."""
        self.title_label.setText(self.publisher.publisher_name)
        try:
            albums = get_publisher_albums(self.controller, self.publisher.publisher_id)

            self.flow.set_albums(albums)
            count = len(albums)
            self.empty_label.setVisible(count == 0)
            self.flow.setVisible(count > 0)
            self.status_label.setText(f"{count} album{'s' if count != 1 else ''}")
        except SQLAlchemyError as e:
            logger.error(f"Error loading albums window: {e!s}")
            self.status_label.setText("Error loading albums.")
