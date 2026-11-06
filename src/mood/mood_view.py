from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget
from sqlalchemy.exc import SQLAlchemyError

from src.common.hierarchy_ops import is_hierarchy_descendant
from src.common.widgets.hierarchy_tree_style import collect_expanded_ids, configure_hierarchy_tree, filter_tree_widget, icon_for_depth, restore_expanded_ids_or_expand_all
from src.core.status_widget import show_status_message
from src.foundation.logger_config import logger
from src.mood.mood_view_actions import MoodActionsMixin


class MoodView(MoodActionsMixin, QWidget):
    """Class to show and manage moods hierarchy"""

    # Signals
    mood_selected = Signal(int)  # mood_id
    mood_created = Signal(object)  # mood_object
    mood_updated = Signal(int, dict)  # mood_id, mood_data
    mood_deleted = Signal(int)  # mood_id

    def __init__(self, controller: any):
        super().__init__()
        self.controller = controller
        self.current_mood_id = None
        self.moods_data = []
        self.flat_view = False
        self.setWindowTitle("Moods|Folksonomy")
        self.setGeometry(100, 100, 1000, 700)
        self.init_ui()
        self.load_moods()

    def init_ui(self):
        """Initialize the user interface"""
        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(10, 10, 10, 10)

        # Header with title and controls
        header_layout = QHBoxLayout()

        title = QLabel("Moods|Folksonomy")
        title.setFont(QFont("Arial", 16, QFont.Bold))
        header_layout.addWidget(title)

        header_layout.addStretch()

        # Expand/Collapse all buttons
        self.btn_expand_all = QPushButton("Expand All")
        self.btn_expand_all.setToolTip("Expand all items in the tree")
        self.btn_expand_all.clicked.connect(lambda: self.mood_tree.expandAll())
        header_layout.addWidget(self.btn_expand_all)

        self.btn_collapse_all = QPushButton("Collapse All")
        self.btn_collapse_all.setToolTip("Collapse all items in the tree")
        self.btn_collapse_all.clicked.connect(lambda: self.mood_tree.collapseAll())
        header_layout.addWidget(self.btn_collapse_all)

        self.flat_view_button = QPushButton("Flat View")
        self.flat_view_button.setCheckable(True)
        self.flat_view_button.setChecked(False)
        self.flat_view_button.setToolTip("Toggle between the hierarchical tree and a flat alphabetical list")
        self.flat_view_button.clicked.connect(self.toggle_flat_view)
        header_layout.addWidget(self.flat_view_button)

        main_layout.addLayout(header_layout)

        # Search box
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Search moods...")
        self.search_box.textChanged.connect(self.filter_moods)
        main_layout.addWidget(self.search_box)

        # Moods tree
        self.mood_tree = QTreeWidget()
        configure_hierarchy_tree(self.mood_tree)

        # Second column keeps track counts out of the name text, mirroring
        # PlaylistView/GenreView, so the tree reads as "name ... count"
        # instead of a single run-on string.
        self.mood_tree.setColumnCount(2)
        header = self.mood_tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)

        self.mood_tree.itemSelectionChanged.connect(self.on_mood_selected)
        self.mood_tree.customContextMenuRequested.connect(self.show_context_menu)

        # Override drop event to handle parent updates
        self.mood_tree.dropEvent = self.handle_drop_event

        main_layout.addWidget(self.mood_tree, 1)

        # Shown in place of the tree when there are no moods or no mood matches the search.
        self.empty_label = QLabel()
        self.empty_label.setProperty("textRole", "placeholder")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_label.setContextMenuPolicy(Qt.CustomContextMenu)
        self.empty_label.customContextMenuRequested.connect(lambda pos: self.show_context_menu(self.mood_tree.viewport().mapFromGlobal(self.empty_label.mapToGlobal(pos))))
        self.empty_label.hide()
        main_layout.addWidget(self.empty_label, 1)

        # Statistics
        stats_group = QGroupBox("Statistics")
        stats_layout = QHBoxLayout()

        self.stats_label = QLabel("Total moods: 0")
        stats_layout.addWidget(self.stats_label)

        self.tracks_count_label = QLabel("Tracks with moods: 0")
        stats_layout.addWidget(self.tracks_count_label)

        stats_layout.addStretch()
        stats_group.setLayout(stats_layout)
        main_layout.addWidget(stats_group)

        self.setLayout(main_layout)

    def load_moods(self):
        """Load moods from database and build hierarchy"""
        try:
            self.moods_data = self.controller.get.get_all_entities("Mood")
            self.build_mood_tree()
            self.update_statistics()
        except (SQLAlchemyError, AttributeError) as e:
            logger.error(f"Error loading moods: {e}")
            QMessageBox.warning(self, "Error", f"Failed to load moods: {e!s}")

    def handle_drop_event(self, event):
        """Handle drop event to update parent relationship in database"""
        try:
            # Get the dragged item
            dragged_item = self.mood_tree.currentItem()
            if not dragged_item:
                event.ignore()
                return

            dragged_mood_id = dragged_item.data(0, Qt.UserRole)
            if not dragged_mood_id:
                event.ignore()
                return

            # Get drop position
            drop_pos = event.pos()
            target_item = self.mood_tree.itemAt(drop_pos)

            # Determine new parent based on drop position
            new_parent_id = target_item.data(0, Qt.UserRole) if target_item else None

            # Prevent circular reference
            if new_parent_id and (dragged_mood_id == new_parent_id or is_hierarchy_descendant(dragged_mood_id, new_parent_id, self.moods_data, id_attr="mood_id")):
                show_status_message(self, "Cannot make a mood a child of itself or its descendants.")
                event.ignore()
                return

            # Get current parent from database
            current_mood = next((m for m in self.moods_data if m.mood_id == dragged_mood_id), None)
            if current_mood and current_mood.parent_id == new_parent_id:
                event.ignore()  # No change needed
                return

            # Update the database
            self.controller.update.update_entity("Mood", dragged_mood_id, parent_id=new_parent_id)
            self.mood_updated.emit(dragged_mood_id, {"parent_id": new_parent_id})

            # Allow the default drop to handle visual update
            super(QTreeWidget, self.mood_tree).dropEvent(event)

            # Reload to ensure consistency
            self.load_moods()

        except (SQLAlchemyError, RuntimeError) as e:
            logger.error(f"Error handling drop event: {e}")
            event.ignore()
            # Revert UI on error
            self.load_moods()

    def build_mood_tree(self):
        """Build hierarchical tree from flat moods list with color coding"""
        root = self.mood_tree.invisibleRootItem()
        had_items = root.childCount() > 0
        expanded_ids = collect_expanded_ids(self.mood_tree)
        self.mood_tree.clear()

        # Get own and recursive track counts for all moods
        own_counts, recursive_counts = self.get_track_counts_for_all_moods()

        # If no moods exist, the empty label replaces the tree (see _update_empty_state)
        if not self.moods_data:
            self._update_empty_state()
            return

        if self.flat_view:
            for mood in sorted(self.moods_data, key=lambda m: (m.mood_name or "").lower()):
                item = self._make_mood_item(mood, own_counts, recursive_counts)
                self.mood_tree.addTopLevelItem(item)
                self._set_mood_item_style(item, 0, own_counts, recursive_counts)
        else:
            # Create a dictionary for quick lookup
            mood_dict = {mood.mood_id: mood for mood in self.moods_data}

            # Find root moods (no parent or parent not in current list)
            root_moods = sorted([mood for mood in self.moods_data if not mood.parent_id or mood.parent_id not in mood_dict], key=lambda m: (m.mood_name or "").lower())

            # Recursively build tree with depth tracking
            def add_children(parent_item, parent_mood, depth):
                children = sorted([m for m in self.moods_data if m.parent_id == parent_mood.mood_id], key=lambda m: (m.mood_name or "").lower())
                for child in children:
                    child_item = self._make_mood_item(child, own_counts, recursive_counts, parent_item)

                    # Set color based on depth
                    self._set_mood_item_style(child_item, depth, own_counts, recursive_counts)

                    add_children(child_item, child, depth + 1)

            # Add root moods to tree
            for mood in root_moods:
                item = self._make_mood_item(mood, own_counts, recursive_counts, self.mood_tree)

                # Set color for root items (depth 0)
                self._set_mood_item_style(item, 0, own_counts, recursive_counts)

                add_children(item, mood, 1)

        # Restore expansion state, or expand everything on first build
        restore_expanded_ids_or_expand_all(self.mood_tree, expanded_ids, not had_items)
        self._update_empty_state()

    def _update_empty_state(self):
        """Show a centered message in place of the tree when no mood is visible."""
        root = self.mood_tree.invisibleRootItem()
        any_visible = any(not root.child(i).isHidden() for i in range(root.childCount()))
        if not self.moods_data:
            self.empty_label.setText("No moods yet.\n\nRight-click here to create your first mood.\nMoods can be organized in a hierarchy: drag a mood onto another mood to make it a sub-mood.")
        else:
            self.empty_label.setText(f'No moods match "{self.search_box.text()}".')
        if not any_visible and self.mood_tree.hasFocus():
            self.search_box.setFocus()  # keep focus off the buttons when the tree hides
        self.empty_label.setVisible(not any_visible)
        self.mood_tree.setVisible(any_visible)
        self.btn_expand_all.setEnabled(any_visible and not self.flat_view)
        self.btn_collapse_all.setEnabled(any_visible and not self.flat_view)

    def toggle_flat_view(self):
        """Toggle between the nested hierarchy and a flat alphabetical list."""
        self.flat_view = self.flat_view_button.isChecked()
        self.flat_view_button.setText("Tree View" if self.flat_view else "Flat View")
        self.btn_expand_all.setEnabled(not self.flat_view)
        self.btn_collapse_all.setEnabled(not self.flat_view)
        # Drag-and-drop reparenting doesn't make sense against a flat,
        # always-sorted list.
        self.mood_tree.setDragEnabled(not self.flat_view)
        self.build_mood_tree()
        # Reapply any active search filter, since the tree was just rebuilt
        # from scratch.
        self.filter_moods()

    @staticmethod
    def _format_track_count(own_count: int, recursive_count: int) -> str:
        """Build the compact track-count text for the Tracks column, mirroring
        GenreLoaderWorker's format (src/genre/genre_view.py) and
        PlaylistView._format_track_count."""
        if recursive_count != own_count:
            # Has sub-moods contributing additional tracks, e.g. "12 · 42"
            return f"{own_count} · {recursive_count}"
        # Counts match -- just the one number, e.g. "5"
        return str(own_count)

    @staticmethod
    def _style_count_cell(item: QTreeWidgetItem) -> None:
        """Right-align and de-emphasize the Tracks column so it reads as a
        secondary detail rather than competing with the mood name."""
        item.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
        font = item.font(1)
        font.setItalic(True)
        item.setFont(1, font)
        if "·" in item.text(1):
            item.setToolTip(1, "Own tracks · total including sub-moods")

    def _make_mood_item(self, mood, own_counts, recursive_counts, parent=None):
        """Build a single mood's tree item, shared by the tree and flat builders."""
        own_count = own_counts.get(mood.mood_id, 0)
        recursive_count = recursive_counts.get(mood.mood_id, own_count)
        count_text = self._format_track_count(own_count, recursive_count)

        item = QTreeWidgetItem(parent, [mood.mood_name, count_text]) if parent else QTreeWidgetItem([mood.mood_name, count_text])
        item.setData(0, Qt.UserRole, mood.mood_id)
        item.setData(0, Qt.UserRole + 1, mood)  # Store full mood object
        self._style_count_cell(item)
        return item

    def get_track_counts_for_all_moods(self):
        """Get own and recursive track counts for all moods."""
        # Mirrors GenreLoaderWorker (src/genre/genre_view.py): one bulk
        # association query, then a memoized bottom-up union of per-mood
        # track-ID sets over the parent/child hierarchy, so a track tagged
        # with both a mood and one of its descendants counts once toward the
        # ancestor's recursive total instead of being double-counted by a
        # naive integer sum.
        try:
            # Get all mood track associations
            all_associations = self.controller.get.get_all_entities("MoodTrackAssociation")

            direct_track_ids = {}
            for association in all_associations:
                mood_id = None
                if hasattr(association, "mood_id"):
                    mood_id = association.mood_id
                elif hasattr(association, "mood") and association.mood:
                    mood_id = association.mood.mood_id

                if mood_id:
                    direct_track_ids.setdefault(mood_id, set()).add(association.track_id)

            own_counts = {mood_id: len(track_ids) for mood_id, track_ids in direct_track_ids.items()}

            children_map = {}
            for mood in self.moods_data:
                children_map.setdefault(mood.parent_id, []).append(mood.mood_id)

            recursive_track_ids: dict = {}

            def track_ids_for(mood_id):
                if mood_id not in recursive_track_ids:
                    ids = set(direct_track_ids.get(mood_id, ()))
                    for child_id in children_map.get(mood_id, []):
                        ids |= track_ids_for(child_id)
                    recursive_track_ids[mood_id] = ids
                return recursive_track_ids[mood_id]

            for mood in self.moods_data:
                track_ids_for(mood.mood_id)

            recursive_counts = {mood_id: len(track_ids) for mood_id, track_ids in recursive_track_ids.items()}

            return own_counts, recursive_counts
        except SQLAlchemyError as e:
            logger.error(f"Error getting track counts: {e}")
            return {}, {}

    def _set_mood_item_style(self, item, depth, own_counts, recursive_counts):
        """Set icon and tooltip for mood tree items based on depth"""
        mood_obj = item.data(0, Qt.UserRole + 1)
        if not mood_obj:
            return

        item.setIcon(0, icon_for_depth(depth))

        own_count = own_counts.get(mood_obj.mood_id, 0)
        recursive_count = recursive_counts.get(mood_obj.mood_id, own_count)

        # Add tooltip with mood information including track counts
        tooltip = f"ID: {mood_obj.mood_id}"
        if hasattr(mood_obj, "description") and mood_obj.description:
            tooltip += f"\nDescription: {mood_obj.description}"
        if hasattr(mood_obj, "parent_id") and mood_obj.parent_id:
            parent_mood = next((m for m in self.moods_data if m.mood_id == mood_obj.parent_id), None)
            if parent_mood:
                tooltip += f"\nParent: {parent_mood.mood_name}"

        tooltip += f"\nOwn tracks: {own_count}"
        if recursive_count != own_count:
            tooltip += f"\nIncluding sub-moods: {recursive_count}"

        item.setToolTip(0, tooltip)

    def get_child_mood_ids(self, parent_mood_id):
        """Get all child mood IDs recursively for a given parent mood"""
        child_ids = []

        def collect_children(mood_id):
            children = [m.mood_id for m in self.moods_data if m.parent_id == mood_id]
            for child_id in children:
                child_ids.append(child_id)
                collect_children(child_id)

        collect_children(parent_mood_id)
        return child_ids

    def on_mood_selected(self):
        """Handle mood selection from tree"""
        selected_items = self.mood_tree.selectedItems()
        if not selected_items:
            self.current_mood_id = None
            return

        mood_item = selected_items[0]
        mood_id = mood_item.data(0, Qt.UserRole)
        self.current_mood_id = mood_id
        self.mood_selected.emit(mood_id)

    def filter_moods(self):
        """Filter moods based on search text"""
        filter_tree_widget(self.mood_tree, self.search_box.text())
        self._update_empty_state()

    def update_statistics(self):
        """Update the statistics display with track count data"""
        total_moods = len(self.moods_data)

        # Calculate total unique tracks with mood associations
        try:
            # Get all mood track associations
            all_associations = self.controller.get.get_all_entities("MoodTrackAssociation")

            # Count unique tracks
            unique_track_ids = set()
            for association in all_associations:
                if hasattr(association, "track_id"):
                    unique_track_ids.add(association.track_id)
                elif hasattr(association, "track") and association.track:
                    unique_track_ids.add(association.track.track_id)

            total_unique_tracks = len(unique_track_ids)

            self.stats_label.setText(f"Total moods: {total_moods}")
            self.tracks_count_label.setText(f"Tracks with mood associations: {total_unique_tracks}")

        except SQLAlchemyError as e:
            logger.error(f"Error calculating statistics: {e}")
            self.stats_label.setText(f"Total moods: {total_moods}")
            self.tracks_count_label.setText("Tracks with moods: Unknown")

    def get_tracks_for_mood(self, mood_id, include_children):
        """Get tracks associated with a mood, with optional recursive mode"""
        try:
            if include_children:
                # Get all child mood IDs
                all_mood_ids = [mood_id, *self.get_child_mood_ids(mood_id)]

                # Get associations for all these moods, de-duplicating
                # tracks tagged at both a parent mood and one of its children.
                all_tracks = []
                seen_track_ids = set()
                for mid in all_mood_ids:
                    associations = self.controller.get.get_all_entities("MoodTrackAssociation", mood_id=mid)
                    for association in associations:
                        # Fallback: get track by ID
                        track = association.track if hasattr(association, "track") else self.controller.get.get_entity_object("Track", track_id=association.track_id)
                        if track is None or track.track_id in seen_track_ids:
                            continue
                        seen_track_ids.add(track.track_id)
                        all_tracks.append(track)

                return all_tracks
            # Just get tracks for this specific mood
            associations = self.controller.get.get_all_entities("MoodTrackAssociation", mood_id=mood_id)
            tracks = []
            for association in associations:
                if hasattr(association, "track"):
                    tracks.append(association.track)
                else:
                    # Fallback: get track by ID
                    track = self.controller.get.get_entity_object("Track", track_id=association.track_id)
                    if track:
                        tracks.append(track)
            return tracks

        except SQLAlchemyError as e:
            logger.error(f"Error getting tracks for mood: {e}")
            return []
