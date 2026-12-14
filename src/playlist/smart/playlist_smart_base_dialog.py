"""Shared UI scaffold for the smart-playlist create/edit dialogs."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QTextEdit, QVBoxLayout, QWidget

from src.common.widgets.form_labels import center_form_labels
from src.foundation.logger_config import logger
from src.playlist.smart.playlist_smart_criteria_widget import NO_VALUE_OPERATORS, CriteriaWidget


class BaseSmartPlaylistDialog(QDialog):
    """Shared name/description/logic/criteria scaffold for smart playlist dialogs."""

    def __init__(self, title: str, ok_button_text: str, parent=None):
        super().__init__(parent)
        self.criteria_widgets = []
        self.setWindowTitle(title)
        self.setMinimumWidth(750)
        self.setMinimumHeight(400)
        self._ok_button_text = ok_button_text
        self.init_ui()

    # ------------------------------------------------------------------
    # UI setup
    # ------------------------------------------------------------------

    def name_placeholder(self) -> str:
        """Subclasses override for a dialog-specific placeholder."""
        return "Playlist name"

    def init_ui(self):
        """Build the name, logic, auto-refresh, criteria and button sections."""
        layout = QVBoxLayout(self)

        # --- Name and description ---
        form_layout = QFormLayout()

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(self.name_placeholder())
        form_layout.addRow("Playlist Name:", self.name_edit)

        self.desc_edit = QTextEdit()
        self.desc_edit.setMaximumHeight(60)
        self.desc_edit.setPlaceholderText("Optional description...")
        form_layout.addRow("Description:", self.desc_edit)

        # --- AND / OR logic toggle ---
        self.logic_combo = QComboBox()
        self.logic_combo.addItem("ALL of the following conditions (AND)", "AND")
        self.logic_combo.addItem("ANY of the following conditions (OR)", "OR")
        form_layout.addRow("Match:", self.logic_combo)

        # --- Auto-refresh toggle ---
        self.auto_refresh_check = QCheckBox("Refresh automatically when the app starts")
        form_layout.addRow("", self.auto_refresh_check)
        center_form_labels(form_layout)
        layout.addLayout(form_layout)

        # --- Criteria section ---
        layout.addSpacing(8)
        layout.addWidget(QLabel("<b>Criteria:</b>"))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMaximumHeight(300)
        scroll.setFrameShape(QScrollArea.NoFrame)

        self.criteria_container_widget = QWidget()
        self.criteria_container = QVBoxLayout(self.criteria_container_widget)
        self.criteria_container.setContentsMargins(0, 0, 0, 0)
        self.criteria_container.setSpacing(4)

        # Add Criteria button, directly below the last row
        self.add_btn = QPushButton("+ Add Another Criteria")
        self.add_btn.clicked.connect(self.add_criteria_widget)
        self.criteria_container.addWidget(self.add_btn, 0, Qt.AlignLeft)
        self.criteria_container.addStretch()  # keeps rows pinned to the top

        scroll.setWidget(self.criteria_container_widget)
        layout.addWidget(scroll)

        # --- Dialog buttons ---
        button_layout = QHBoxLayout()
        button_layout.addStretch()

        self.ok_btn = QPushButton(self._ok_button_text)
        self.ok_btn.setDefault(True)
        self.ok_btn.setObjectName("PrimaryButton")
        self.ok_btn.clicked.connect(self._on_ok_clicked)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)

        button_layout.addWidget(self.ok_btn)
        button_layout.addWidget(self.cancel_btn)
        layout.addLayout(button_layout)

    # ------------------------------------------------------------------
    # Criteria row management
    # ------------------------------------------------------------------

    def add_criteria_widget(self, criteria_dict: dict | None = None):
        """Add a criteria row, pre-filled from `criteria_dict` when given."""
        widget = CriteriaWidget()
        widget.delete_requested.connect(self.remove_criteria_widget)

        # Insert before the Add button and the stretch (last two items in the layout)
        count = self.criteria_container.count()
        self.criteria_container.insertWidget(count - 2, widget)
        self.criteria_widgets.append(widget)

        if criteria_dict:
            widget.set_criteria(criteria_dict)
        self._update_delete_buttons()

        logger.debug(f"Added smart playlist criteria row (total={len(self.criteria_widgets)})")

    def remove_criteria_widget(self, widget):
        """Remove a criteria row, but always keep at least one."""
        if len(self.criteria_widgets) <= 1:
            return
        if widget in self.criteria_widgets:
            self.criteria_widgets.remove(widget)
            widget.setParent(None)
            widget.deleteLater()
            self._update_delete_buttons()
            logger.debug(f"Removed smart playlist criteria row (total={len(self.criteria_widgets)})")

    def _update_delete_buttons(self) -> None:
        """Disable the delete button when only one criteria row is left."""
        can_delete = len(self.criteria_widgets) > 1
        for widget in self.criteria_widgets:
            widget.set_delete_enabled(can_delete)

    # ------------------------------------------------------------------
    # Form data
    # ------------------------------------------------------------------

    def _collect_form_data(self):
        """Return (name, description, logic, criteria_list, auto_refresh) from the current form."""
        name = self.name_edit.text().strip()
        description = self.desc_edit.toPlainText().strip()
        logic = self.logic_combo.currentData()  # "AND" or "OR"
        criteria_list = [w.get_criteria() for w in self.criteria_widgets]
        auto_refresh = self.auto_refresh_check.isChecked()
        return name, description, logic, criteria_list, auto_refresh

    def _validate_criteria(self) -> bool:
        """Reject rows whose operator needs a value but has none."""
        for row, widget in enumerate(self.criteria_widgets, start=1):
            criteria = widget.get_criteria()
            if criteria["comparison"] in NO_VALUE_OPERATORS:
                continue
            value = criteria["value"]
            if value is None or value == "" or value == []:
                QMessageBox.warning(self, "Input Error", f"Criteria row {row} needs a value.")
                return False
        return True

    def _on_ok_clicked(self):
        """Validate and accept the form; each subclass implements this."""
        # Create returns raw form data for the caller to save; edit saves
        # directly to the database -- each subclass overrides this instead.
        raise NotImplementedError
