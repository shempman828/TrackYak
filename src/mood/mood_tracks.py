from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from src.common.hierarchy_ops import hierarchy_descendant_ids
from src.db.db_tables import MoodTrackAssociation, Track
from src.foundation.logger_config import logger
from src.track.view.base_track_view import BaseTrackView


class MoodTracksWindow(QDialog):
    """Window to display tracks for a mood with recursive toggle."""

    def __init__(self, controller, mood, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.mood = mood
        self.show_recursive_tracks = False
        self.tracks = []
        self.setup_ui()
        self.load_tracks()

    def setup_ui(self):
        """Initialize the tracks view UI."""
        self.setWindowTitle(f"Tracks for: {self.mood.mood_name}")
        # The layout sets the minimum width, so the toolbar is never clipped.
        self.setMinimumHeight(600)

        layout = QVBoxLayout(self)

        # Header row: mood heading on the left, controls on the right
        controls_layout = QHBoxLayout()
        self.track_count_label = QLabel()
        font = self.track_count_label.font()
        font.setBold(True)
        self.track_count_label.setFont(font)
        controls_layout.addWidget(self.track_count_label)
        controls_layout.addStretch()

        self.recursive_toggle = QCheckBox("Include sub-moods")
        self.recursive_toggle.clicked.connect(self.toggle_recursive)
        controls_layout.addWidget(self.recursive_toggle)

        # Refresh button
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.load_tracks)
        controls_layout.addWidget(self.refresh_button)

        layout.addLayout(controls_layout)

        # Create BaseTrackView
        self.base_track_view = BaseTrackView(controller=self.controller, tracks=self.tracks, title="")
        self.base_track_view.setObjectName("EmbeddedTrackView")
        self.base_track_view.layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.base_track_view)

    def toggle_recursive(self):
        """Toggle recursive track display."""
        self.show_recursive_tracks = not self.show_recursive_tracks
        self.load_tracks()

    def load_tracks(self):
        """Load and display tracks for the mood."""
        try:
            mood_ids = {self.mood.mood_id}
            mode_text = ""
            if self.show_recursive_tracks:
                # One Mood query + an in-memory BFS, not one query per child mood.
                all_moods = self.controller.get.get_all_entities("Mood")
                mood_ids |= hierarchy_descendant_ids(mood_ids, all_moods, id_attr="mood_id")
                mode_text = " and all sub-moods"

            # Filter in SQL with a subquery: one Track query instead of loading
            # every association plus one query per track, and no per-track
            # bound parameters to hit SQLite's variable limit on huge moods.
            tracks = self.controller.get.get_all_entities("Track", filter_expression=Track.track_id.in_(select(MoodTrackAssociation.track_id).where(MoodTrackAssociation.mood_id.in_(mood_ids))))

            self.tracks = tracks
            if self.show_recursive_tracks:
                empty_text = "No tracks have this mood or its sub-moods."
            elif not tracks and any(m.parent_id == self.mood.mood_id for m in self.controller.get.get_all_entities("Mood")):
                empty_text = "No tracks have this mood.\nSelect Include sub-moods to also show the tracks of its sub-moods."
            else:
                empty_text = "No tracks have this mood."
            self.base_track_view._empty_library_text = empty_text
            self.base_track_view.load_data(tracks)

            # The view summary shows the count; the heading names the scope
            self.track_count_label.setText(f"{self.mood.mood_name}{mode_text}")

        except (SQLAlchemyError, RuntimeError) as e:
            logger.error(f"Error loading tracks for mood: {e!s}")
            self.track_count_label.setText("Error loading tracks")

    def closeEvent(self, event):
        """Handle window close event."""
        if hasattr(self, "base_track_view"):
            self.base_track_view.close()
        super().closeEvent(event)
