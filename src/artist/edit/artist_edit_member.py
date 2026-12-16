# ══════════════════════════════════════════════════════════════════════════════
# Tab: Members
# ══════════════════════════════════════════════════════════════════════════════
from typing import ClassVar

from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QCompleter,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy.exc import SQLAlchemyError

from src.common.widgets.optional_int_edit import OptionalIntEdit
from src.core.status_widget import show_status_message
from src.foundation.logger_config import logger

# ──────────────────────────────────────────────────────────────────────────────
# Shared helpers
# ──────────────────────────────────────────────────────────────────────────────


def _make_table(headers):
    """Create a read-only QTableWidget with consistent styling."""
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setStretchLastSection(True)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.horizontalHeader().setSectionResizeMode(len(headers) - 1, QHeaderView.Stretch)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.verticalHeader().setVisible(False)
    t.setAlternatingRowColors(True)
    return t


def _set_item(table, row, col, text, user_data=None):
    item = QTableWidgetItem(str(text) if text is not None else "")
    if user_data is not None:
        item.setData(Qt.UserRole, user_data)
    table.setItem(row, col, item)


def _append_row(table, values, user_data=None):
    row = table.rowCount()
    table.insertRow(row)
    for col, val in enumerate(values):
        _set_item(table, row, col, val, user_data if col == 0 else None)
    return row


def _get_selected_row(parent_widget, table):
    rows = table.selectionModel().selectedRows()
    if not rows:
        show_status_message(parent_widget, "Please select a row first.")
        return None
    return rows[0].row()


def _remove_selected_row(parent_widget, table, remove_fn):
    row = _get_selected_row(parent_widget, table)
    if row is not None:
        remove_fn(row)


def _edit_selected_row(parent_widget, table, edit_fn):
    row = _get_selected_row(parent_widget, table)
    if row is not None:
        edit_fn(row)


def _find_or_create_artist(controller, name, **create_kwargs):
    """
    Look up an artist by name; create one if none is found.
    Raises on error — let the caller catch and show a dialog.
    """
    result = controller.get.get_entity_object("Artist", artist_name=name)
    if result:
        return result[0] if isinstance(result, list) else result
    return controller.add.add_entity("Artist", artist_name=name, **create_kwargs)


def _fetch_artist_names(controller):
    """Fetch all artist names for completer indexing."""
    try:
        artists = controller.get.get_all_entities("Artist") or []
        return sorted({a.artist_name for a in artists if getattr(a, "artist_name", None)})
    except SQLAlchemyError as e:
        logger.warning(f"Could not fetch artists for completer: {e}")
        return []


def _attach_name_completer(line_edit):
    """Attach an empty QCompleter to a name field; populate via completer.setModel()."""
    completer = QCompleter([], line_edit)
    completer.setCaseSensitivity(Qt.CaseInsensitive)
    completer.setFilterMode(Qt.MatchContains)
    line_edit.setCompleter(completer)
    return completer


def _muted_label(text):
    label = QLabel(text)
    label.setProperty("textRole", "muted")
    return label


class _EditMembershipDialog(QDialog):
    """Small modal for editing an existing membership's role/years/current flag."""

    def __init__(self, role, start_year, end_year, is_current, parent=None, member=None, group=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Membership")

        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        title = QLabel(member or "Edit Membership")
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.2)
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)
        if group:
            layout.addWidget(_muted_label(f"Member of {group}"))
        layout.addSpacing(10)

        self.role_edit = QLineEdit(role or "")
        self.role_edit.setPlaceholderText("e.g. Guitarist")
        self.role_edit.setCursorPosition(0)
        self.start_edit = OptionalIntEdit("YYYY", width=70)
        self.start_edit.set_from_db(start_year)
        self.end_edit = OptionalIntEdit("YYYY", width=70)
        self.end_edit.set_from_db(end_year)
        self._end_text = self.end_edit.text()
        self.current_check = QCheckBox("Current member")
        self.current_check.toggled.connect(self._sync_end)
        self.current_check.setChecked(bool(is_current))
        self._sync_end(bool(is_current))

        years = QHBoxLayout()
        years.addWidget(self.start_edit)
        years.addWidget(QLabel("\u2013"))
        years.addWidget(self.end_edit)
        years.addSpacing(12)
        years.addWidget(self.current_check)
        years.addStretch()
        layout.addWidget(_muted_label("Role"))
        layout.addWidget(self.role_edit)
        layout.addSpacing(8)
        layout.addWidget(_muted_label("Active years"))
        layout.addLayout(years)
        self.year_error = QLabel("End year is before start year")
        self.year_error.setProperty("textRole", "error")
        self.year_error.hide()
        layout.addWidget(self.year_error)
        layout.addSpacing(8)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.save = QPushButton("Save")
        self.save.setObjectName("PrimaryButton")
        self.save.setDefault(True)
        self.save.clicked.connect(self.accept)
        buttons.addWidget(self.save)
        layout.addSpacing(4)
        layout.addLayout(buttons)
        for signal in (self.start_edit.textChanged, self.end_edit.textChanged, self.current_check.toggled):
            signal.connect(self._check_years)
        self.resize(self.fontMetrics().averageCharWidth() * 48, self.minimumSizeHint().height())

    def _sync_end(self, current):
        """End Year does not apply to a current membership: show "Present", and give back the year on untick."""
        if current:
            self._end_text = self.end_edit.text() or getattr(self, "_end_text", "")
            self.end_edit.clear()
        else:
            self.end_edit.setText(getattr(self, "_end_text", ""))
        self.end_edit.setEnabled(not current)
        self.end_edit.setPlaceholderText("Present" if current else "YYYY")

    def _check_years(self):
        """Mark End Year and block Save while the end year is before the start year."""
        start, end = self.start_edit.get_value_or_none(), self.end_edit.get_value_or_none()
        bad = start is not None and end is not None and end < start
        self.end_edit.setProperty("invalid", bad)
        self.end_edit.style().polish(self.end_edit)
        self.year_error.setVisible(bad)
        self.save.setEnabled(not bad)

    def values(self):
        return {
            "role": self.role_edit.text().strip() or None,
            "active_start_year": self.start_edit.get_value_or_none(),
            "active_end_year": self.end_edit.get_value_or_none(),
            "is_current": 1 if self.current_check.isChecked() else 0,
        }


# ──────────────────────────────────────────────────────────────────────────────
# _MembershipPanelBase  (shared by the two GroupMembership panels below)
# ──────────────────────────────────────────────────────────────────────────────


class _MembershipPanelBase(QWidget):
    """
    Shared table/reload/edit/remove scaffold for the two GroupMembership
    panels below. Subclasses provide the panel-specific labels as class
    attributes, and override `_memberships`/`_other_artist`/`_add` -- the
    parts where "this side" vs "the other side" of a GroupMembership
    genuinely differ (which artist is the group, which is the member).
    """

    _HEADERS: ClassVar[list[str]] = []
    _GROUPBOX_TITLE = ""
    _NAME_PLACEHOLDER = ""
    _ROLE_PLACEHOLDER = ""
    _ADD_BUTTON_TEXT = ""
    _EDIT_BUTTON_TEXT = "Edit Selected"
    _REMOVE_BUTTON_TEXT = "Remove Selected"
    _REMOVE_ERROR_TEXT = "Could not remove"

    def __init__(self, controller, artist, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.artist = artist
        self._build_ui()
        self._refresh_completer()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        grp = QGroupBox(self._GROUPBOX_TITLE)
        grp_layout = QVBoxLayout(grp)

        self.table = _make_table(self._HEADERS)
        self.table.cellDoubleClicked.connect(lambda row, _col: self._edit(row))
        grp_layout.addWidget(self.table)

        # ── Add-row form ──────────────────────────────────────────────────────
        add_row = QHBoxLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(self._NAME_PLACEHOLDER)
        self._name_completer = _attach_name_completer(self.name_edit)
        self.role_edit = QLineEdit()
        self.role_edit.setPlaceholderText(self._ROLE_PLACEHOLDER)
        self.start_edit = OptionalIntEdit("Start yr", width=70)
        self.end_edit = OptionalIntEdit("End yr", width=70)
        self.current_check = QCheckBox("Current")
        add_btn = QPushButton(self._ADD_BUTTON_TEXT)
        add_btn.clicked.connect(self._add)

        add_row.addWidget(self.name_edit, 2)
        add_row.addWidget(self.role_edit, 2)
        add_row.addWidget(QLabel("Start"))
        add_row.addWidget(self.start_edit)
        add_row.addWidget(QLabel("End"))
        add_row.addWidget(self.end_edit)
        add_row.addWidget(self.current_check)
        add_row.addWidget(add_btn)
        grp_layout.addLayout(add_row)

        btn_row = QHBoxLayout()
        edit_btn = QPushButton(self._EDIT_BUTTON_TEXT)
        edit_btn.clicked.connect(lambda: _edit_selected_row(self, self.table, self._edit))
        btn_row.addWidget(edit_btn)

        rm_btn = QPushButton(self._REMOVE_BUTTON_TEXT)
        rm_btn.clicked.connect(lambda: _remove_selected_row(self, self.table, self._remove))
        btn_row.addWidget(rm_btn)
        btn_row.addStretch()
        grp_layout.addLayout(btn_row)

        layout.addWidget(grp)

    def _refresh_completer(self):
        names = _fetch_artist_names(self.controller)
        self._name_completer.setModel(QStringListModel(names, self))

    def _memberships(self, artist):
        """Return the GroupMembership rows this panel displays."""
        raise NotImplementedError

    def _other_artist(self, membership):
        """Return the "other side" artist for a membership row."""
        raise NotImplementedError

    def load(self, artist):
        self.artist = artist
        self.table.setRowCount(0)
        for m in self._memberships(artist):
            other = self._other_artist(m)
            if other is None:
                continue
            _append_row(self.table, [other.artist_name, m.role or "", m.active_start_year or "", m.active_end_year or "", "Yes" if m.is_current else "No"], user_data=(m.group_id, m.member_id))

    def _reload(self):
        try:
            refreshed = self.controller.get.get_entity_object("Artist", artist_id=self.artist.artist_id)
            if refreshed:
                self.artist = refreshed
        except SQLAlchemyError as e:
            logger.warning(f"Could not reload artist: {e}")
        self.load(self.artist)

    def _add(self):
        raise NotImplementedError

    def _clear_add_form(self):
        self.name_edit.clear()
        self.role_edit.clear()
        self.start_edit.clear()
        self.end_edit.clear()
        self.current_check.setChecked(False)

    def _edit(self, row):
        data = self.table.item(row, 0).data(Qt.UserRole)
        if data is None:
            return
        group_id, member_id = data
        role = self.table.item(row, 1).text()
        start_year = self.table.item(row, 2).text() or None
        end_year = self.table.item(row, 3).text() or None
        is_current = self.table.item(row, 4).text() == "Yes"

        other = self.table.item(row, 0).text()
        member, group = (other, self.artist.artist_name) if group_id == self.artist.artist_id else (self.artist.artist_name, other)
        dialog = _EditMembershipDialog(role, start_year, end_year, is_current, self, member=member, group=group)
        if dialog.exec() != QDialog.Accepted:
            return
        success = self.controller.update.update_entity_by_filter("GroupMembership", {"group_id": group_id, "member_id": member_id}, **dialog.values())
        if not success:
            QMessageBox.critical(self, "Error", "Could not update membership.")
            return
        self._reload()

    def _remove(self, row):
        data = self.table.item(row, 0).data(Qt.UserRole)
        if data is None:
            return
        group_id, member_id = data
        try:
            self.controller.delete.delete_entity("GroupMembership", group_id=group_id, member_id=member_id)
        except SQLAlchemyError as e:
            QMessageBox.critical(self, "Error", f"{self._REMOVE_ERROR_TEXT}:\n{e}")
            return
        self._reload()


# ──────────────────────────────────────────────────────────────────────────────
# _GroupMembersPanel  (used when isgroup=True)
# ──────────────────────────────────────────────────────────────────────────────


class _GroupMembersPanel(_MembershipPanelBase):
    """
    Shows the members *of* this group artist, with an add/remove form.
    Only instantiated (and data-loaded) when the artist is a group.
    """

    _HEADERS: ClassVar[list[str]] = ["Member", "Role", "Start Year", "End Year", "Current"]
    _GROUPBOX_TITLE = "Members of this Group"
    _NAME_PLACEHOLDER = "Member artist name..."
    _ROLE_PLACEHOLDER = "Role (e.g. Guitarist)"
    _ADD_BUTTON_TEXT = "Add Member"
    _EDIT_BUTTON_TEXT = "Edit Selected Member"
    _REMOVE_BUTTON_TEXT = "Remove Selected Member"
    _REMOVE_ERROR_TEXT = "Could not remove member"

    def _memberships(self, artist):
        return getattr(artist, "group_memberships", [])

    def _other_artist(self, membership):
        return membership.member

    def _add(self):
        name = self.name_edit.text().strip()
        if not name:
            show_status_message(self, "Please enter a member artist name.")
            return
        try:
            member = _find_or_create_artist(self.controller, name)
        except SQLAlchemyError as e:
            QMessageBox.critical(self, "Error", f"Could not find/create artist:\n{e}")
            return
        try:
            self.controller.add.add_entity(
                "GroupMembership",
                group_id=self.artist.artist_id,
                member_id=member.artist_id,
                role=self.role_edit.text().strip() or None,
                active_start_year=self.start_edit.get_value_or_none(),
                active_end_year=self.end_edit.get_value_or_none(),
                is_current=1 if self.current_check.isChecked() else 0,
            )
        except SQLAlchemyError as e:
            QMessageBox.critical(self, "Error", f"Could not add member:\n{e}")
            return
        self._reload()
        self._refresh_completer()
        self._clear_add_form()


# ──────────────────────────────────────────────────────────────────────────────
# _AffiliationsPanel  (used when isgroup=False)
# ──────────────────────────────────────────────────────────────────────────────


class _AffiliationsPanel(_MembershipPanelBase):
    """
    Shows the groups *this* individual artist belongs to, with an add/remove form.
    Only instantiated (and data-loaded) when the artist is not a group.
    """

    _HEADERS: ClassVar[list[str]] = ["Group", "Role", "Start Year", "End Year", "Current"]
    _GROUPBOX_TITLE = "Groups This Artist Belongs To"
    _NAME_PLACEHOLDER = "Group / band name..."
    _ROLE_PLACEHOLDER = "Role (e.g. Vocalist)"
    _ADD_BUTTON_TEXT = "Add to Group"
    _EDIT_BUTTON_TEXT = "Edit Selected"
    _REMOVE_BUTTON_TEXT = "Remove Selected"
    _REMOVE_ERROR_TEXT = "Could not remove from group"

    def _memberships(self, artist):
        return getattr(artist, "member_memberships", [])

    def _other_artist(self, membership):
        return membership.group

    def _add(self):
        name = self.name_edit.text().strip()
        if not name:
            show_status_message(self, "Please enter a group name.")
            return
        try:
            group = _find_or_create_artist(self.controller, name, isgroup=1)
        except SQLAlchemyError as e:
            QMessageBox.critical(self, "Error", f"Could not find/create group:\n{e}")
            return
        try:
            self.controller.add.add_entity(
                "GroupMembership",
                group_id=group.artist_id,
                member_id=self.artist.artist_id,
                role=self.role_edit.text().strip() or None,
                active_start_year=self.start_edit.get_value_or_none(),
                active_end_year=self.end_edit.get_value_or_none(),
                is_current=1 if self.current_check.isChecked() else 0,
            )
        except SQLAlchemyError as e:
            QMessageBox.critical(self, "Error", f"Could not add to group:\n{e}")
            return
        self._reload()
        self._refresh_completer()
        self._clear_add_form()


# ──────────────────────────────────────────────────────────────────────────────
# MembersTab  (public API — unchanged from the caller's perspective)
# ──────────────────────────────────────────────────────────────────────────────

_GROUP_PAGE = 0
_AFFIL_PAGE = 1


class MembersTab(QWidget):
    """
    GroupMembership tab.

    Uses a QStackedWidget so only the relevant panel exists in the layout at any
    time — no hidden-but-present sibling confusing resizes or eating queries.

    Public API (unchanged):
        load(artist)                — populate and switch to the right panel
        update_visibility(is_group) — called by ArtistEditor on checkbox toggle
    """

    def __init__(self, controller, artist, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.artist = artist
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        self._stack = QStackedWidget()
        self._group_panel = _GroupMembersPanel(self.controller, self.artist)
        self._affil_panel = _AffiliationsPanel(self.controller, self.artist)
        self._stack.insertWidget(_GROUP_PAGE, self._group_panel)
        self._stack.insertWidget(_AFFIL_PAGE, self._affil_panel)

        layout.addWidget(self._stack)

    def load(self, artist):
        self.artist = artist
        is_group = bool(artist.isgroup)
        if is_group:
            self._group_panel.load(artist)
        else:
            self._affil_panel.load(artist)
        self._stack.setCurrentIndex(_GROUP_PAGE if is_group else _AFFIL_PAGE)

    def update_visibility(self, is_group: bool):
        """Called by ArtistEditor when the isgroup checkbox changes."""
        self._stack.setCurrentIndex(_GROUP_PAGE if is_group else _AFFIL_PAGE)
        # Re-load the now-visible panel so it always reflects current data.
        if is_group:
            self._group_panel.load(self.artist)
        else:
            self._affil_panel.load(self.artist)
