import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy.exc import SQLAlchemyError

from src.common.alias.entity_alias_tab import EntityAliasesTab
from src.common.widgets.entity_completer_context import artist_context_map, place_context_map, publisher_context_map
from src.common.widgets.entity_completer_edit import EntityCompleterEdit, find_or_create_by_name
from src.common.widgets.form_labels import center_form_labels
from src.foundation.logger_config import logger
from src.place.place_association_types import fetch_association_types, find_or_create_association_type
from src.publisher.publisher_hierarchy import get_descendant_publisher_ids

_HEADQUARTERS_TYPE_NAME = "Headquarters"
_MBID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


class OptionalIntEdit(QLineEdit):
    """A QLineEdit that only accepts integers and returns None when empty."""

    def __init__(self, placeholder="", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setFixedWidth(60)
        self.setAlignment(Qt.AlignCenter)
        self.setValidator(QIntValidator(0, 9999, self))

    def get_value_or_none(self):
        """Return the entered integer, or None when the field is empty."""
        text = self.text().strip()
        return int(text) if text else None

    def set_from_db(self, val):
        """Show a DB integer value, or clear the field for None."""
        self.setText(str(int(val)) if val is not None else "")


class PublisherEditDialog(QDialog):
    """Dialog that creates a new publisher or edits all fields of an existing one."""

    def __init__(self, controller, publisher=None, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.publisher = publisher
        # Populated after a successful save so callers (e.g. the "New Parent"/
        # "New Child" context menu actions) can link the resulting publisher
        # without re-querying the database.
        self.result_publisher = None
        self.tab_aliases = None
        self._hq_association_id = None
        # (artist_id, artist_name) pairs synced to PublisherFounder rows on save;
        # artist_id is None for a new artist that is created only on save.
        self._founder_ids = []
        self.setup_ui()
        self.load_data()

    def setup_ui(self):
        """Build the title field, the overview page (and Aliases tab when editing), and the buttons."""
        self.setWindowTitle("Edit Publisher" if self.publisher else "New Publisher")
        if self.publisher:
            self.setMinimumSize(820, 700)
            self.resize(900, 780)
        else:
            self.setMinimumSize(560, 480)
            self.resize(600, 520)

        root = QVBoxLayout(self)

        # -- Title -------------------------------------------------------------
        # The publisher's own name, styled as a page title (Wikipedia-style)
        # rather than buried as one more row in a form.
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Publisher Name")
        self.name_input.setFrame(False)
        title_font = self.name_input.font()
        title_font.setPointSize(title_font.pointSize() + 8)
        title_font.setBold(True)
        self.name_input.setFont(title_font)
        root.addWidget(self.name_input)

        title_rule = QFrame()
        title_rule.setFrameShape(QFrame.HLine)
        title_rule.setFrameShadow(QFrame.Sunken)
        root.addWidget(title_rule)

        overview = self._build_overview_page()

        # Aliases only make sense once the publisher exists (they need a
        # publisher_id to point at), so the tab is edit-only. A brand-new
        # publisher just gets the overview page directly -- a lone tab would
        # be pointless chrome.
        if self.publisher:
            tabs = QTabWidget()
            tabs.addTab(overview, "Overview")

            self.tab_aliases = EntityAliasesTab(self.controller, self.publisher, "Publisher", "publisher_id", placeholder="e.g. EMI Records", list_style=True)
            aliases_page = QWidget()
            aliases_layout = QVBoxLayout(aliases_page)
            aliases_layout.setContentsMargins(12, 12, 12, 12)
            aliases_layout.addWidget(self.tab_aliases)
            tabs.addTab(aliases_page, "Aliases")

            root.addWidget(tabs, 1)
        else:
            root.addWidget(overview, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.validate)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _build_overview_page(self):
        """Build the scrollable two-column page: description and founders, plus a facts infobox."""
        body = QHBoxLayout()
        body.setSpacing(16)

        # -- Main content (left) ------------------------------------------
        main_col = QVBoxLayout()
        main_col.setSpacing(12)

        desc_group = QGroupBox("Description")
        desc_layout = QVBoxLayout(desc_group)
        self.desc_input = QTextEdit()
        self.desc_input.setPlaceholderText("A short summary of this publisher/label…")
        self.desc_input.setMinimumHeight(160)
        desc_layout.addWidget(self.desc_input)
        main_col.addWidget(desc_group)

        # Artists credited with founding this record company. Staged in
        # self._founder_ids and synced to PublisherFounder rows on save (see
        # _save_founders) so it works for both new and existing publishers.
        founders_group = QGroupBox("Founded By")
        founders_layout = QVBoxLayout(founders_group)

        self.founders_list = QListWidget()
        self.founders_list.setMaximumHeight(110)
        founders_layout.addWidget(self.founders_list)

        founder_add_row = QHBoxLayout()
        self.founder_edit = EntityCompleterEdit("Search artist…")
        artists = self.controller.get.get_all_entities("Artist") or []
        self._known_artists = artists
        self.founder_edit.set_index({a.artist_name: a.artist_id for a in artists if a.artist_name}, artist_context_map(artists))
        self.founder_edit.returnPressed.connect(self._add_founder)
        founder_add_btn = QPushButton("Add")
        founder_add_btn.clicked.connect(self._add_founder)
        founder_remove_btn = QPushButton("Remove Selected")
        founder_remove_btn.clicked.connect(self._remove_selected_founder)
        founder_add_row.addWidget(self.founder_edit, 1)
        founder_add_row.addWidget(founder_add_btn)
        founder_add_row.addWidget(founder_remove_btn)
        founders_layout.addLayout(founder_add_row)
        main_col.addWidget(founders_group)
        main_col.addStretch()

        body.addLayout(main_col, 2)

        # -- Infobox (right) -----------------------------------------------
        infobox = QFrame()
        infobox.setObjectName("publisherInfobox")
        infobox.setFrameShape(QFrame.StyledPanel)
        infobox.setMaximumWidth(300)
        infobox_layout = QVBoxLayout(infobox)
        infobox_layout.setContentsMargins(12, 12, 12, 12)
        infobox_layout.setSpacing(10)

        facts_form = QFormLayout()
        facts_form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        facts_form.setFormAlignment(Qt.AlignTop)

        # Parent publisher picker. Excludes this publisher and its own
        # descendants from the index so a completion can never introduce a
        # cycle in the hierarchy.
        self.parent_edit = EntityCompleterEdit("Search parent publisher…")
        excluded_ids = set()
        if self.publisher:
            excluded_ids = set(get_descendant_publisher_ids(self.controller, self.publisher.publisher_id))
        publishers = self.controller.get.get_all_entities("Publisher")
        # Kept unfiltered (unlike parent_index below) so find-or-create in
        # validate() can still recognize an excluded descendant by name --
        # the cycle check there is what rejects it, not a missing lookup.
        self._known_publishers = publishers
        parent_index = {p.publisher_name: p.publisher_id for p in publishers if p.publisher_name and p.publisher_id not in excluded_ids}
        self.parent_edit.set_index(parent_index, publisher_context_map(publishers))
        self.parent_edit.returnPressed.connect(self.validate)
        facts_form.addRow("Parent:", self.parent_edit)

        # Headquarters place picker -- same find-or-create completer pattern
        # as the parent publisher field above, backed by a Place row linked
        # through the generic PlaceAssociation table (type "Headquarters"),
        # the same mechanism used for e.g. artist birthplaces.
        self.hq_edit = EntityCompleterEdit("Search place…")
        places = self.controller.get.get_all_entities("Place") or []
        self._known_places = places
        self.hq_edit.set_index({p.place_name: p.place_id for p in places if p.place_name}, place_context_map(places))
        self.hq_edit.returnPressed.connect(self.validate)
        facts_form.addRow("Headquarters:", self.hq_edit)

        self.begin_year_edit = OptionalIntEdit("YYYY")
        self.end_year_edit = OptionalIntEdit("YYYY")
        years_row = QHBoxLayout()
        years_row.addWidget(self.begin_year_edit)
        years_row.addWidget(QLabel("to"))
        years_row.addWidget(self.end_year_edit)
        years_row.addStretch()
        facts_form.addRow("Founded / Defunct:", years_row)

        self.is_active_check = QCheckBox("Active")
        facts_form.addRow("Status:", self.is_active_check)

        self.wiki_input = QLineEdit()
        self.wiki_input.setPlaceholderText("https://en.wikipedia.org/...")
        facts_form.addRow("Wikipedia:", self.wiki_input)

        self.mbid_input = QLineEdit()
        self.mbid_input.setPlaceholderText("MusicBrainz label ID")
        facts_form.addRow("MBID:", self.mbid_input)

        center_form_labels(facts_form)
        infobox_layout.addLayout(facts_form)

        review_rule = QFrame()
        review_rule.setFrameShape(QFrame.HLine)
        infobox_layout.addWidget(review_rule)

        review_label = QLabel("Review Status")
        review_label.setProperty("textRole", "muted")
        infobox_layout.addWidget(review_label)
        self.first_pass_check = QCheckBox("First pass complete")
        self.second_pass_check = QCheckBox("Second pass complete")
        infobox_layout.addWidget(self.first_pass_check)
        infobox_layout.addWidget(self.second_pass_check)
        infobox_layout.addStretch()

        body.addWidget(infobox, 1)

        content_container = QWidget()
        content_container.setLayout(body)

        content_scroll = QScrollArea()
        content_scroll.setWidgetResizable(True)
        content_scroll.setFrameShape(QFrame.NoFrame)
        content_scroll.setWidget(content_container)
        return content_scroll

    def load_data(self):
        """Fill the fields from the publisher being edited, or set create-mode defaults."""
        if self.publisher:
            self.name_input.setText(self.publisher.publisher_name or "")
            self.desc_input.setPlainText(self.publisher.description or "")
            if self.publisher.parent_id:
                parent = self.controller.get.get_entity_object("Publisher", publisher_id=self.publisher.parent_id)
                self.parent_edit.setText(parent.publisher_name if parent else "")
            hq_assocs = self.controller.get.get_all_entities("PlaceAssociation", entity_type="Publisher", entity_id=self.publisher.publisher_id) or []
            hq_assoc = next((a for a in hq_assocs if a.association_type and a.association_type.type_name == _HEADQUARTERS_TYPE_NAME), None)
            if hq_assoc and hq_assoc.place:
                self.hq_edit.setText(hq_assoc.place.place_name)
                self._hq_association_id = hq_assoc.association_id
            founder_assocs = self.controller.get.get_all_entities("PublisherFounder", publisher_id=self.publisher.publisher_id) or []
            self._founder_ids = [(assoc.artist.artist_id, assoc.artist.artist_name) for assoc in founder_assocs if assoc.artist]
            self._refresh_founders_list()
            self.begin_year_edit.set_from_db(self.publisher.begin_year)
            self.end_year_edit.set_from_db(self.publisher.end_year)
            self.is_active_check.setChecked(bool(self.publisher.is_active))
            self.wiki_input.setText(self.publisher.wikipedia_link or "")
            self.mbid_input.setText(self.publisher.MBID or "")
            for edit in (self.parent_edit, self.hq_edit, self.wiki_input, self.mbid_input):
                edit.setCursorPosition(0)
            self.first_pass_check.setChecked(bool(self.publisher.first_pass))
            self.second_pass_check.setChecked(bool(self.publisher.second_pass))
            if self.tab_aliases:
                self.tab_aliases.load(self.publisher)
        else:
            self.is_active_check.setChecked(True)

    def validate(self):
        """Check the fields, resolve parent and headquarters, then save and accept."""
        name = self.name_input.text().strip()
        description = self.desc_input.toPlainText().strip() or None

        if not name:
            QMessageBox.warning(self, "Validation", "Publisher name is required")
            return

        existing = self.controller.get.get_entity_object("Publisher", publisher_name=name)
        if existing and (not self.publisher or existing.publisher_id != self.publisher.publisher_id):
            QMessageBox.warning(self, "Validation", "Publisher name already exists")
            return

        parent_name = self.parent_edit.text().strip()
        parent_id = None
        if parent_name:
            # Prefer the id locked in when the user picked a completion --
            # falls back to a name lookup for the edit-mode prefill, which
            # sets the text directly and never locks an id.
            parent_id = self.parent_edit.matched_id()
            if parent_id is None:
                parent_obj = self.controller.get.get_entity_object("Publisher", publisher_name=parent_name)
                parent_id = parent_obj.publisher_id if parent_obj else None
            if parent_id is None:
                # No existing publisher matches what was typed -- create one
                # on the fly rather than blocking the save, mirroring the
                # find-or-create pattern used by the other completer fields.
                parent_obj = find_or_create_by_name(self.controller, "Publisher", "publisher_name", parent_name, self._known_publishers)
                parent_id = parent_obj.publisher_id if parent_obj else None
            if self.publisher and parent_id in get_descendant_publisher_ids(self.controller, self.publisher.publisher_id):
                QMessageBox.warning(self, "Invalid Parent", "Cannot set parent to this publisher itself or one of its own descendants.")
                return

        hq_name = self.hq_edit.text().strip()
        hq_place_id = None
        if hq_name:
            # Same resolution order as the parent publisher field: prefer
            # the id locked in by picking a completion, else an exact-name
            # lookup, else create a new Place on the fly.
            hq_place_id = self.hq_edit.matched_id()
            if hq_place_id is None:
                place_obj = self.controller.get.get_entity_object("Place", place_name=hq_name)
                hq_place_id = place_obj.place_id if place_obj else None
            if hq_place_id is None:
                place_obj = find_or_create_by_name(self.controller, "Place", "place_name", hq_name, self._known_places)
                hq_place_id = place_obj.place_id if place_obj else None

        begin_year = self.begin_year_edit.get_value_or_none()
        end_year = self.end_year_edit.get_value_or_none()
        if begin_year is not None and end_year is not None and begin_year > end_year:
            QMessageBox.warning(self, "Validation", "The founded year cannot be after the defunct year.")
            return
        mbid = self.mbid_input.text().strip() or None
        if mbid and not _MBID_RE.match(mbid):
            QMessageBox.warning(self, "Validation", "The MBID must be a MusicBrainz ID such as 12345678-90ab-cdef-1234-567890abcdef.")
            return
        is_active = 1 if self.is_active_check.isChecked() else 0
        wikipedia_link = self.wiki_input.text().strip() or None
        first_pass = 1 if self.first_pass_check.isChecked() else 0
        second_pass = 1 if self.second_pass_check.isChecked() else 0

        try:
            if self.publisher:  # Editing
                self.controller.update.update_entity(
                    "Publisher",
                    self.publisher.publisher_id,
                    publisher_name=name,
                    description=description,
                    parent_id=parent_id,
                    begin_year=begin_year,
                    end_year=end_year,
                    is_active=is_active,
                    wikipedia_link=wikipedia_link,
                    MBID=mbid,
                    first_pass=first_pass,
                    second_pass=second_pass,
                )
                self.result_publisher = self.publisher
            else:  # Creating
                self.result_publisher = self.controller.add.add_entity(
                    "Publisher",
                    publisher_name=name,
                    description=description,
                    parent_id=parent_id,
                    begin_year=begin_year,
                    end_year=end_year,
                    is_active=is_active,
                    wikipedia_link=wikipedia_link,
                    MBID=mbid,
                    first_pass=first_pass,
                    second_pass=second_pass,
                )
                # A later headquarters/founder failure keeps the dialog open; a retry must update, not re-create.
                self.publisher = self.result_publisher
            self._save_headquarters(self.result_publisher.publisher_id, hq_place_id)
            self._save_founders(self.result_publisher.publisher_id)
            self.accept()
        except SQLAlchemyError as e:
            logger.error(f"Error saving publisher: {e!s}")
            QMessageBox.critical(self, "Error", f"Failed to save publisher: {e!s}")

    def _save_headquarters(self, publisher_id, hq_place_id):
        """Sync this publisher's single "Headquarters" PlaceAssociation to hq_place_id."""
        if hq_place_id is None:
            if self._hq_association_id is not None:
                self.controller.delete.delete_entity("PlaceAssociation", self._hq_association_id)
                self._hq_association_id = None
            return

        if self._hq_association_id is not None:
            self.controller.update.update_entity("PlaceAssociation", self._hq_association_id, place_id=hq_place_id)
        else:
            known_types = fetch_association_types(self.controller)
            hq_type = find_or_create_association_type(self.controller, _HEADQUARTERS_TYPE_NAME, known_types)
            assoc = self.controller.add.add_entity(
                "PlaceAssociation", entity_id=publisher_id, entity_type="Publisher", place_id=hq_place_id, association_type_id=hq_type.association_type_id if hq_type else None
            )
            if assoc is None:
                # add_entity returns None if the uq_place_assoc_entity_place_type
                # index rejected this insert -- another path (e.g. a MusicBrainz
                # import running on its own thread/session) committed the same
                # place+type association first. Adopt that row instead of
                # leaving this publisher with no known headquarters.
                existing = self.controller.get.get_all_entities("PlaceAssociation", entity_type="Publisher", entity_id=publisher_id) or []
                assoc = next((a for a in existing if a.place_id == hq_place_id and hq_type and a.association_type_id == hq_type.association_type_id), None)
            self._hq_association_id = assoc.association_id if assoc else None

    def _refresh_founders_list(self):
        """Show the staged founders in the list widget."""
        self.founders_list.clear()
        for index, (artist_id, artist_name) in enumerate(self._founder_ids):
            item = QListWidgetItem(artist_name if artist_id is not None else f"{artist_name} (new)")
            item.setData(Qt.UserRole, index)
            self.founders_list.addItem(item)

    def _add_founder(self):
        """Stage the typed artist name(s) as founders, without creating any rows yet."""
        names = self.founder_edit.split_names()
        if not names:
            return

        # matched_id only names a single typed founder -- with several typed
        # at once (e.g. "Ahmet Ertegun;Herb Abramson") each is resolved by
        # name instead of relying on that one-shot completer pick.
        single_matched_id = self.founder_edit.matched_id() if len(names) == 1 else None
        already_listed = []
        for name in names:
            # Resolution order: the completer's locked-in id, else an exact-name
            # lookup, else a case-insensitive known-artist match. A miss is staged
            # with a None id and created in _save_founders, so Cancel creates nothing.
            artist_id = single_matched_id
            artist_name = name
            if artist_id is None:
                artist_obj = self.controller.get.get_entity_object("Artist", artist_name=name)
                if artist_obj is None:
                    lowered = name.lower()
                    artist_obj = next((a for a in self._known_artists if (a.artist_name or "").strip().lower() == lowered), None)
                if artist_obj is not None:
                    artist_id = artist_obj.artist_id
                    artist_name = artist_obj.artist_name

            if any((fid == artist_id) if artist_id is not None else (fid is None and fname.lower() == artist_name.lower()) for fid, fname in self._founder_ids):
                already_listed.append(artist_name)
            else:
                self._founder_ids.append((artist_id, artist_name))

        self._refresh_founders_list()
        if already_listed:
            QMessageBox.information(self, "Already Added", "Already listed as a founder:\n" + "\n".join(already_listed))

        self.founder_edit.reset()

    def _remove_selected_founder(self):
        """Remove the selected founder from the staged list."""
        item = self.founders_list.currentItem()
        if not item:
            return
        del self._founder_ids[item.data(Qt.UserRole)]
        self._refresh_founders_list()

    def _save_founders(self, publisher_id):
        """Sync this publisher's PublisherFounder rows to self._founder_ids, creating staged new artists."""
        resolved = []
        for artist_id, artist_name in self._founder_ids:
            if artist_id is None:
                artist_obj = find_or_create_by_name(self.controller, "Artist", "artist_name", artist_name, self._known_artists)
                if artist_obj is None:
                    continue
                artist_id = artist_obj.artist_id
                artist_name = artist_obj.artist_name
            resolved.append((artist_id, artist_name))
        self._founder_ids = resolved

        existing = self.controller.get.get_all_entities("PublisherFounder", publisher_id=publisher_id) or []
        existing_ids = {assoc.artist_id for assoc in existing}
        target_ids = {artist_id for artist_id, _ in self._founder_ids}

        for assoc in existing:
            if assoc.artist_id not in target_ids:
                self.controller.delete.delete_entity("PublisherFounder", publisher_id=publisher_id, artist_id=assoc.artist_id)
        for artist_id in target_ids - existing_ids:
            self.controller.add.add_entity("PublisherFounder", publisher_id=publisher_id, artist_id=artist_id)
