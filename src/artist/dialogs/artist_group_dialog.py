from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy.exc import SQLAlchemyError

from src.artist.artist_sort import artist_sort_key
from src.common.widgets.optional_int_edit import OptionalIntEdit
from src.foundation.logger_config import logger


def _populate_individual_artist_combo(combo: QComboBox, controller: Any) -> None:
    """Populate `combo` with all individual (non-group) artists, sorted
    alphabetically, behind a leading "-- Select Artist --" placeholder item.
    """
    try:
        combo.clear()

        # Get all artists that are not groups - handle both isgroup=0 and isgroup=None
        artists = controller.get.get_all_entities("Artist")
        individual_artists = [a for a in artists if not getattr(a, "isgroup", 0)]

        # Sort by filing name (Artist.sort_name), falling back to display name
        sorted_artists = sorted(individual_artists, key=artist_sort_key)

        combo.addItem("-- Select Artist --", None)
        for artist in sorted_artists:
            combo.addItem(artist.artist_name, artist.artist_id)

    except SQLAlchemyError as e:
        logger.error(f"Error loading artists: {e}")
        combo.addItem("Error loading artists", None)


class AddMemberDialog(QDialog):
    """Dialog for adding a member to a group"""

    def __init__(self, controller: Any, group: Any, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.group = group
        self.setWindowTitle(f"Add Member to {group.artist_name}")
        self.setMinimumWidth(400)
        self.init_ui()

    def init_ui(self):
        layout = QFormLayout(self)

        self.artist_combo = QComboBox()
        self._load_artists()
        self.role_edit = QLineEdit()
        self.role_edit.setPlaceholderText("e.g. Guitarist")
        self.start_year = OptionalIntEdit("YYYY", width=70)
        self.end_year = OptionalIntEdit("YYYY", width=70)
        self.current_checkbox = QCheckBox("Currently active")
        self.current_checkbox.toggled.connect(self._toggle_current)

        layout.addRow("Artist", self.artist_combo)
        layout.addRow("Role (optional)", self.role_edit)
        layout.addRow("Start Year", self.start_year)
        layout.addRow("End Year", self.end_year)
        layout.addRow("", self.current_checkbox)

        # Buttons
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 8, 0, 0)
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        add = QPushButton("Add Member")
        add.setObjectName("PrimaryButton")
        add.setDefault(True)
        add.clicked.connect(self._add_member)
        buttons.addWidget(add)
        layout.addRow(buttons)

    def _load_artists(self):
        """Load all individual artists (non-groups)"""
        _populate_individual_artist_combo(self.artist_combo, self.controller)

    def _toggle_current(self, checked):
        """End Year does not apply to a current membership."""
        self.end_year.setEnabled(not checked)
        self.end_year.setPlaceholderText("Present" if checked else "YYYY")
        if checked:
            self.end_year.clear()

    def _add_member(self):
        """Add the selected member to the group"""
        artist_id = self.artist_combo.currentData()
        if not artist_id:
            return

        try:
            membership_data = {
                "group_id": self.group.artist_id,
                "member_id": artist_id,
                "role": self.role_edit.text() or None,
                "active_start_year": self.start_year.get_value_or_none(),
                "active_end_year": self.end_year.get_value_or_none(),
                "is_current": self.current_checkbox.isChecked(),
            }

            new_membership = self.controller.add.add_entity("GroupMembership", **membership_data)
            if new_membership is None:
                logger.warning(
                    f"Could not add member {artist_id} to group "
                    f"{self.group.artist_name}: already a member, or the add failed"
                )
                QMessageBox.warning(
                    self,
                    "Could Not Add Member",
                    "This artist is already a member of the group, or the "
                    "membership could not be saved.",
                )
                return

            self.accept()
            logger.info(f"Added member {artist_id} to group {self.group.artist_name}")

        except SQLAlchemyError as e:
            logger.error(f"Error adding member: {e}")
            QMessageBox.critical(self, "Error", f"Failed to add member:\n{e}")


class AddGroupDialog(QDialog):
    """Dialog for adding a new group or converting existing artist"""

    def __init__(self, controller: Any, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle("Add New Group")
        self.setMinimumWidth(400)
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)

        # Tab widget for different creation methods
        self.tab_widget = QTabWidget()
        self.tab_widget.setObjectName("AddGroupTabs")

        # Tab 1: New Group
        new_group_tab = QWidget()
        new_layout = QFormLayout(new_group_tab)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("e.g. Sonic Youth")
        new_layout.addRow("Group Name", self.name_edit)
        self.tab_widget.addTab(new_group_tab, "Create New Group")

        # Tab 2: Convert Existing Artist
        convert_tab = QWidget()
        convert_layout = QFormLayout(convert_tab)
        self.artist_combo = QComboBox()
        self._load_artists()
        convert_layout.addRow("Artist", self.artist_combo)
        self.tab_widget.addTab(convert_tab, "Convert Existing Artist")

        # Same label width on both tabs, so the field does not move when the tab changes.
        labels = [new_layout.labelForField(self.name_edit), convert_layout.labelForField(self.artist_combo)]
        width = max(label.sizeHint().width() for label in labels)
        for label in labels:
            label.setMinimumWidth(width)

        layout.addWidget(self.tab_widget)

        # Buttons
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 8, 0, 0)
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        create = QPushButton("Create Group")
        create.setObjectName("PrimaryButton")
        create.setDefault(True)
        create.clicked.connect(self._create_group)
        buttons.addWidget(create)
        layout.addLayout(buttons)

    def _load_artists(self):
        """Load all individual artists (non-groups)"""
        _populate_individual_artist_combo(self.artist_combo, self.controller)

    def _create_group(self):
        """Create the new group or convert existing artist"""
        try:
            current_tab = self.tab_widget.currentIndex()

            if current_tab == 0:  # New Group tab
                name = self.name_edit.text().strip()
                if not name:
                    QMessageBox.warning(self, "Input Error", "Please enter a group name")
                    return

                self.controller.add.add_entity("Artist", artist_name=name, isgroup=1)
                logger.info(f"Created new group: {name}")

            else:  # Convert Artist tab
                artist_id = self.artist_combo.currentData()
                if not artist_id:
                    QMessageBox.warning(self, "Input Error", "Please select an artist to convert")
                    return

                self.controller.update.update_entity("Artist", artist_id, isgroup=1)
                artist = self.controller.get.get_entity_object("Artist", artist_id=artist_id)
                logger.info(f"Converted artist to group: {artist.artist_name}")

            self.accept()

        except SQLAlchemyError as e:
            logger.error(f"Error creating group: {e}")
            QMessageBox.critical(self, "Error", f"Failed to create group: {e!s}")
