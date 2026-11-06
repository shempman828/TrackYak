from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from src.foundation.logger_config import logger


class OrganizationPreviewDialog(QDialog):
    """Dialog to preview and confirm file organization operations"""

    def __init__(self, parent, operations: list[dict]):
        super().__init__(parent)
        self.operations = operations
        logger.debug(f"Previewing file organization: {len(operations)} operations")
        self._init_ui()
        self.setWindowTitle("Review File Organization")
        self.setMinimumSize(900, 600)

    def _init_ui(self):
        layout = QVBoxLayout()

        # Summary
        summary = QLabel(f"Found {len(self.operations)} files to move")
        layout.addWidget(summary)

        # Operations: one row per file, old and new path in their own columns
        self.ops_list = QTreeWidget()
        self.ops_list.setHeaderLabels(["Current location", "New location"])
        self.ops_list.setRootIsDecorated(False)
        self.ops_list.setTextElideMode(Qt.ElideMiddle)
        self.ops_list.header().setSectionResizeMode(QHeaderView.Stretch)
        self._populate_operations_list()
        layout.addWidget(self.ops_list)

        # Buttons
        btn_layout = QHBoxLayout()
        btn_confirm_all = QPushButton("✓ Confirm All")
        btn_confirm_all.clicked.connect(self._confirm_all)
        btn_deselect_all = QPushButton("✗ Deselect All")
        btn_deselect_all.clicked.connect(self._deselect_all)

        btn_layout.addWidget(btn_confirm_all)
        btn_layout.addWidget(btn_deselect_all)
        btn_layout.addStretch()

        # Dialog buttons
        btn_ok = QPushButton("Execute Organization")
        btn_ok.setObjectName("PrimaryButton")
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self.accept)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)

        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(btn_ok)

        layout.addLayout(btn_layout)
        self.setLayout(layout)

    def _populate_operations_list(self):
        """Populate list with organization operations"""
        self.ops_list.clear()

        for op in self.operations:
            paths = [str(op["current_path"]), str(op["expected_path"])]
            item = QTreeWidgetItem(paths)
            for col, path in enumerate(paths):
                item.setToolTip(col, path)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(0, Qt.Checked)  # Default to checked
            item.setData(0, Qt.UserRole, op)
            self.ops_list.addTopLevelItem(item)

    def _confirm_all(self):
        """Select all operations"""
        for i in range(self.ops_list.topLevelItemCount()):
            item = self.ops_list.topLevelItem(i)
            item.setCheckState(0, Qt.Checked)

    def _deselect_all(self):
        """Deselect all operations"""
        for i in range(self.ops_list.topLevelItemCount()):
            item = self.ops_list.topLevelItem(i)
            item.setCheckState(0, Qt.Unchecked)

    def get_approved_operations(self) -> list[dict]:
        """Get list of approved operations to execute"""
        approved = []

        for i in range(self.ops_list.topLevelItemCount()):
            item = self.ops_list.topLevelItem(i)
            if item.checkState(0) == Qt.Checked:
                approved.append(item.data(0, Qt.UserRole))

        logger.info(f"File organization approved: {len(approved)} operations")
        return approved
