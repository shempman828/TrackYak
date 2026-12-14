"""Dialog for entering a new normal playlist's name and description."""

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QMessageBox, QTextEdit

from src.common.widgets.form_labels import center_form_labels


class PlaylistCreateDialog(QDialog):
    """Dialog for entering new playlist details."""

    def __init__(self, parent=None):
        """Build the name/description form."""
        super().__init__(parent)
        self.setWindowTitle("Create New Playlist")
        self.setMinimumWidth(300)

        layout = QFormLayout(self)
        self.name_input = QLineEdit()
        self.desc_input = QTextEdit()
        self.desc_input.setMaximumHeight(100)

        layout.addRow("Playlist Name:", self.name_input)
        layout.addRow("Description:", self.desc_input)
        center_form_labels(layout)

        # Create and Cancel buttons
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Create")
        create_btn = self.buttons.button(QDialogButtonBox.Ok)
        create_btn.setObjectName("PrimaryButton")
        create_btn.setEnabled(False)  # enabled once a name is typed
        self.name_input.textChanged.connect(lambda text: create_btn.setEnabled(bool(text.strip())))
        self.buttons.accepted.connect(self._validate_and_accept)
        self.buttons.rejected.connect(self.reject)
        layout.addRow(self.buttons)

    def _validate_and_accept(self):
        """Block accept on a blank name so typed text is never silently lost."""
        if not self.name_input.text().strip():
            QMessageBox.warning(self, "Input Error", "Playlist name cannot be empty.")
            self.name_input.setFocus()
            return
        self.accept()

    def get_data(self):
        """Return the stripped (name, description) the user entered."""
        return self.name_input.text().strip(), self.desc_input.toPlainText().strip()
