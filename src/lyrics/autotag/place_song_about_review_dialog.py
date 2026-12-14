"""Tools-menu dialog for reviewing lyric-detected "Song About" place
candidates queued by src/lyrics/autotag/mood_autotag.py.

Lyric place detection (src/lyrics/autotag/place_matching.py) has no way to tell a
real "song about" place from a common word or name that happens to match a
place already in the library (e.g. "Bath", "England", a city name that's
also a person's name) -- so a fresh detection is queued here instead of
being written straight to place_associations. Approve, Change, or Reject
applies to every currently-queued track for that place name at once, and is
remembered in config/place_song_about_decisions.json so the same place name
resolves automatically -- without asking again -- on every later detection.
"""

from collections import defaultdict

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from sqlalchemy.exc import SQLAlchemyError

from src.common.widgets.cell_widget_delegate import use_full_cell_widgets
from src.common.widgets.entity_completer_context import _place_context, place_context_map
from src.common.widgets.entity_completer_edit import build_entity_search_widget
from src.core.status_widget import show_status_message
from src.foundation.logger_config import logger
from src.lyrics.autotag import place_song_about_store
from src.lyrics.autotag.mood_autotag import SONG_ABOUT_TYPE_NAME
from src.place.place_association_types import fetch_association_types, find_or_create_association_type


class _ChangePlaceDialog(QDialog):
    """Small modal: pick the place a queued detection should actually
    resolve to, in place of the one lyric matching picked."""

    def __init__(self, controller, original_name: str, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle(f'Change Place for "{original_name}"')
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f'Replace "{original_name}" with which place?'))

        self._search = build_entity_search_widget(controller, "Place", "place_name", "place_id", "Search places…", context_builder=place_context_map)
        self._search.returnPressed.connect(self.accept)
        layout.addWidget(self._search)

        button_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def resolve_place(self):
        """Return the chosen Place row, finding or creating it by name.
        None if nothing usable was typed."""
        names = self._search.split_names()
        if not names:
            return None
        name = names[0]
        matched_id = self._search.matched_id()
        if matched_id is not None:
            return self.controller.get.get_entity_object("Place", place_id=matched_id)
        known = self.controller.get.get_all_entities("Place") or []
        for place in known:
            if (place.place_name or "").strip().lower() == name.strip().lower():
                return place
        return self.controller.add.add_entity("Place", place_name=name)


class PlaceSongAboutReviewDialog(QDialog):
    """Tools-menu dialog listing pending "Song About" place detections,
    grouped by place name, for a one-click Approve/Change/Reject that
    applies to every track currently queued under that name."""

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self._song_about_type_id = None
        self.setWindowTitle("Review Song-About Places")
        self.setMinimumWidth(640)
        self.setMinimumHeight(420)
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Places lyric-detected in your tracks' lyrics but not yet confirmed. "
                "Approve, Change, or Reject a place once -- your choice is remembered, so "
                "the same place name never needs reviewing again."
            )
        )

        top_row = QHBoxLayout()
        self._status_label = QLabel("")
        top_row.addWidget(self._status_label)
        top_row.addStretch()
        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.clicked.connect(self.refresh)
        top_row.addWidget(self._refresh_btn)
        layout.addLayout(top_row)

        self._table = QTableWidget(0, 4)
        use_full_cell_widgets(self._table)
        self._table.setHorizontalHeaderLabels(["Place", "Match", "Tracks", ""])
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        self._table.verticalHeader().setDefaultSectionSize(42)
        self._table.setSortingEnabled(True)
        self._table.sortByColumn(0, Qt.AscendingOrder)
        layout.addWidget(self._table)

        button_box = QDialogButtonBox(QDialogButtonBox.Close)
        button_box.rejected.connect(self.reject)
        button_box.accepted.connect(self.accept)
        layout.addWidget(button_box)

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    def refresh(self):
        queue = place_song_about_store.load_queue()
        grouped: dict[str, list] = {}
        for entry in queue:
            grouped.setdefault(entry["place_name"], []).append(entry)

        # Same-named places (e.g. two "Greene County" rows in different
        # states) are valid data -- Place.place_name has no uniqueness
        # constraint. Looked up fresh here, not stored at detection time, so
        # the count reflects the library as it stands now, not as it stood
        # whenever the lyric match was queued.
        places_by_name: dict[str, list] = defaultdict(list)
        for place in self.controller.get.get_all_entities("Place") or []:
            places_by_name[(place.place_name or "").strip().lower()].append(place)

        # Rebuilding the table resets its scroll bar to the top; keep the
        # user's place so each decision doesn't jump them back to row one.
        scroll_bar = self._table.verticalScrollBar()
        scroll_pos = scroll_bar.value()
        # Sorting stays off while rows are inserted: with it on, each setItem
        # re-sorts and moves the half-filled row, so later cells land on the
        # wrong row. Turning it back on re-applies the user's header sort.
        self._table.setSortingEnabled(False)
        self._table.setRowCount(0)
        for place_name in sorted(grouped.keys(), key=str.lower):
            self._add_row(place_name, grouped[place_name], places_by_name)
        self._table.setSortingEnabled(True)
        scroll_bar.setValue(scroll_pos)

        count = len(grouped)
        self._status_label.setText(f"{count} place{'s' if count != 1 else ''} awaiting review" if count else "Nothing to review.")

    def _add_row(self, place_name: str, entries: list, places_by_name: dict):
        row = self._table.rowCount()
        self._table.insertRow(row)
        self._table.setItem(row, 0, QTableWidgetItem(place_name))
        self._table.setItem(row, 1, self._build_match_item(place_name, entries, places_by_name))
        # An int in the display role sorts numerically ("10" after "2").
        count_item = QTableWidgetItem()
        count_item.setData(Qt.DisplayRole, len(entries))
        self._table.setItem(row, 2, count_item)
        cell = self._build_action_cell(place_name)
        self._table.setCellWidget(row, 3, cell)

    def _build_match_item(self, place_name: str, entries: list, places_by_name: dict) -> QTableWidgetItem:
        """Cell text for the "Match" column: which specific place this name
        resolved to, and how many places share the name -- so a name like
        "Greene County" is not a blind guess of which one was matched."""
        candidates = places_by_name.get(place_name.strip().lower(), [])
        matched_place = next((p for p in candidates if p.place_id == entries[0]["place_id"]), None)
        hint = _place_context(matched_place) if matched_place else ""
        count = len(candidates)

        if count > 1:
            text = f"⚠ {count} places named this — matched {hint or 'one with no location on file'}"
            tooltip = f'{count} places in your library are named "{place_name}". This detection was linked to {hint or "the one with no location on file"}. Use Change… if that\'s the wrong one.'
        elif matched_place is None:
            text = "⚠ place no longer in library"
            tooltip = "The place this was matched to has since been deleted or renamed."
        elif hint:
            text = hint
            tooltip = ""
        else:
            text = "unique match, no location on file"
            tooltip = ""

        item = QTableWidgetItem(text)
        if tooltip:
            item.setToolTip(tooltip)
        return item

    def _build_action_cell(self, place_name: str) -> QWidget:
        cell = QWidget()
        cell.setProperty("bgTransparent", True)
        row_layout = QHBoxLayout(cell)
        row_layout.setContentsMargins(4, 2, 4, 2)

        approve_btn = QPushButton("Approve")
        approve_btn.setObjectName("PrimaryButton")
        approve_btn.clicked.connect(lambda _c, name=place_name: self._approve(name))
        row_layout.addWidget(approve_btn)

        change_btn = QPushButton("Change…")
        change_btn.clicked.connect(lambda _c, name=place_name: self._change(name))
        row_layout.addWidget(change_btn)

        reject_btn = QPushButton("Reject")
        reject_btn.clicked.connect(lambda _c, name=place_name: self._reject(name))
        row_layout.addWidget(reject_btn)

        return cell

    # ------------------------------------------------------------------
    # Decisions
    # ------------------------------------------------------------------

    def _song_about_type(self):
        if self._song_about_type_id is None:
            known_types = fetch_association_types(self.controller)
            song_about = find_or_create_association_type(self.controller, SONG_ABOUT_TYPE_NAME, known_types)
            self._song_about_type_id = song_about.association_type_id if song_about else None
        return self._song_about_type_id

    def _write_associations(self, entries: list, place_id: int) -> int:
        """Write a PlaceAssociation for every entry not already linked to
        `place_id`. Returns how many rows were written."""
        type_id = self._song_about_type()
        if type_id is None:
            return 0
        rows = []
        for entry in entries:
            track_id = entry["track_id"]
            existing = self.controller.get.get_entity_links("PlaceAssociation", entity_id=track_id, entity_type="Track")
            if any(a.place_id == place_id for a in existing):
                continue
            rows.append({"place_id": place_id, "entity_id": track_id, "entity_type": "Track", "association_type_id": type_id})
        if rows:
            self.controller.add.add_entities("PlaceAssociation", rows)
        return len(rows)

    def _approve(self, place_name: str):
        entries = place_song_about_store.load_queue()
        entries = [e for e in entries if e["place_name"] == place_name]
        if not entries:
            return
        place_id = entries[0]["place_id"]
        try:
            written = self._write_associations(entries, place_id)
        except SQLAlchemyError as e:
            logger.error(f"Failed to approve place '{place_name}': {e}")
            QMessageBox.critical(self, "Error", f"Failed to save place association: {e}")
            return
        place_song_about_store.save_decision(place_name, place_song_about_store.DECISION_APPROVED)
        place_song_about_store.remove_place_from_queue(place_name)
        show_status_message(self, f'Approved "{place_name}" for {written} track(s).')
        self.refresh()

    def _reject(self, place_name: str):
        place_song_about_store.save_decision(place_name, place_song_about_store.DECISION_REJECTED)
        removed = place_song_about_store.remove_place_from_queue(place_name)
        show_status_message(self, f'Rejected "{place_name}" ({len(removed)} track(s)).')
        self.refresh()

    def _change(self, place_name: str):
        dialog = _ChangePlaceDialog(self.controller, place_name, self)
        if dialog.exec_() != QDialog.Accepted:
            return
        try:
            new_place = dialog.resolve_place()
        except SQLAlchemyError as e:
            logger.error(f"Failed to resolve replacement place for '{place_name}': {e}")
            QMessageBox.critical(self, "Error", f"Failed to look up place: {e}")
            return
        if new_place is None:
            return

        entries = place_song_about_store.load_queue()
        entries = [e for e in entries if e["place_name"] == place_name]
        if not entries:
            return
        try:
            written = self._write_associations(entries, new_place.place_id)
        except SQLAlchemyError as e:
            logger.error(f"Failed to change place '{place_name}': {e}")
            QMessageBox.critical(self, "Error", f"Failed to save place association: {e}")
            return
        place_song_about_store.save_decision(place_name, place_song_about_store.DECISION_REMAPPED, place_id=new_place.place_id, remap_place_name=new_place.place_name)
        place_song_about_store.remove_place_from_queue(place_name)
        show_status_message(self, f'Changed "{place_name}" to "{new_place.place_name}" for {written} track(s).')
        self.refresh()
