from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QCompleter, QDialog, QFormLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout
from sqlalchemy.exc import SQLAlchemyError

from src.common.widgets.form_labels import center_form_labels
from src.foundation.logger_config import logger
from src.place.place_association_types import fetch_association_types


# -------------------------
# Place Selection Dialog
# -------------------------
class PlaceSelectionDialog(QDialog):
    """Dialog for selecting a place to associate with an artist."""

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.selected_place_id = None
        self.selected_association_type = "Associated"
        self._init_ui()

    def _init_ui(self):
        self.setWindowTitle("Add Place Association")
        self.setMinimumWidth(400)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Select a place:"))

        self.place_list = QListWidget()
        try:
            places = self.controller.get.get_all_entities("Place")
            for place in sorted(places, key=lambda p: p.place_name.lower()):
                item = QListWidgetItem(place.place_name)
                item.setData(Qt.UserRole, place.place_id)
                self.place_list.addItem(item)
        except SQLAlchemyError as e:
            logger.error(f"Error loading places: {e}")

        layout.addWidget(self.place_list)

        self.type_combo = QComboBox()
        self.type_combo.setEditable(True)
        known_types = fetch_association_types(self.controller)
        self.type_combo.addItems([t.type_name for t in known_types])
        self.type_combo.setCurrentText("Associated")
        completer = QCompleter([t.type_name for t in known_types], self.type_combo)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        self.type_combo.setCompleter(completer)
        form = QFormLayout()
        form.setContentsMargins(0, 8, 0, 0)
        form.addRow("Association type", self.type_combo)
        center_form_labels(form)
        layout.addLayout(form)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 8, 0, 0)
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        add = QPushButton("Add Place")
        add.setObjectName("PrimaryButton")
        add.setDefault(True)
        add.clicked.connect(self._on_accept)
        buttons.addWidget(add)
        layout.addLayout(buttons)

    def _on_accept(self):
        item = self.place_list.currentItem()
        if not item:
            QMessageBox.warning(self, "No Selection", "Please select a place.")
            return
        self.selected_place_id = item.data(Qt.UserRole)
        self.selected_association_type = self.type_combo.currentText()
        self.accept()
