"""Injects the developer-only "Primary Artist Count" album sort option.

``patch()`` mutates :class:`~src.album.view.album_sorting.AlbumSortingMixin` in place:

* appends a "Developer" sort group to the class-level ``_SORT_GROUPS`` list
  (only when the flag is on at install time — hence "restart to apply"), and
* wraps ``_sort_key`` so the ``primary_artist_count`` criteria resolves to the
  deduped primary-artist count (or ``0`` when the flag is off, keeping a stale
  persisted criteria harmless), and
* wraps ``_sort_filtered`` so that, for database albums, all counts come from
  one aggregate query before the sort. Reading ``track.primary_artists`` for
  each track would lazy-load the track's credits on the UI thread: one query
  for each track in the library.

Nothing in ``src/album`` references this module.
"""

from __future__ import annotations

import contextlib
import functools

from sqlalchemy import distinct, func, inspect, select
from sqlalchemy.exc import SQLAlchemyError

from src.album.view.album_sorting import AlbumSortingMixin
from src.db.db_tables.associations import TrackArtistRole
from src.db.db_tables.role import Role
from src.db.db_tables.track import Track
from src.dev import dev_mode
from src.foundation.logger_config import logger

CRITERIA = "primary_artist_count"

# Same shape as AlbumSortingMixin._SORT_GROUPS entries:
#   (group_label, [(item_label, criteria_key, descending), ...])
DEV_GROUP: tuple[str, list[tuple[str, str, bool]]] = ("Developer", [("Primary Artist Count (Most First)", CRITERIA, True), ("Primary Artist Count (Fewest First)", CRITERIA, False)])

_orig_sort_key = None
_orig_sort_filtered = None
_group_added = False


def owns(criteria: str) -> bool:
    """True for the sort criteria this module is responsible for."""
    return criteria == CRITERIA


def primary_artist_count(album) -> int:
    """Number of distinct primary artists credited across all of the album's
    tracks. Distinctness is by ``artist_id`` (falling back to object identity
    for the odd artist row with no id). No tracks / no "Primary Artist" credits
    ⇒ ``0``."""
    seen: set = set()
    for track in getattr(album, "tracks", None) or []:
        for artist in getattr(track, "primary_artists", None) or []:
            aid = getattr(artist, "artist_id", None)
            seen.add(aid if aid is not None else id(artist))
    return len(seen)


def primary_artist_counts_by_album(albums) -> dict[int, int] | None:
    """Distinct primary-artist count for each album id, from one query.

    Albums with no primary-artist credit are not in the result (count 0).
    Returns None when the albums are not attached to a database session.
    """
    session = None
    for album in albums:
        state = inspect(album, raiseerr=False)  # None for objects that are not mapped
        if state is not None and state.session is not None:
            session = state.session
            break
    if session is None:
        return None
    query = (
        select(Track.album_id, func.count(distinct(TrackArtistRole.artist_id)))
        .join(TrackArtistRole, TrackArtistRole.track_id == Track.track_id)
        .join(Role, Role.role_id == TrackArtistRole.role_id)
        .where(Role.role_name == "Primary Artist", Track.album_id.is_not(None))
        .group_by(Track.album_id)
    )
    try:
        return dict(session.execute(query).all())
    except SQLAlchemyError:
        logger.exception("Primary artist count query failed; counting from loaded tracks")
        return None


def patch() -> None:
    global _orig_sort_key, _orig_sort_filtered, _group_added

    if _orig_sort_key is None:
        _orig_sort_key = AlbumSortingMixin._sort_key
        original = _orig_sort_key

        @functools.wraps(original)
        def _sort_key(self, album):
            if owns(getattr(self, "_sort_criteria", None)):
                if not dev_mode.is_enabled():
                    return 0
                counts = getattr(self, "_dev_primary_counts", None)
                album_id = getattr(album, "album_id", None)
                if counts is not None and album_id is not None:
                    return counts.get(album_id, 0)
                return primary_artist_count(album)
            return original(self, album)

        AlbumSortingMixin._sort_key = _sort_key

    if _orig_sort_filtered is None:
        _orig_sort_filtered = AlbumSortingMixin._sort_filtered
        original_sort = _orig_sort_filtered

        @functools.wraps(original_sort)
        def _sort_filtered(self):
            if not (owns(getattr(self, "_sort_criteria", None)) and dev_mode.is_enabled()):
                return original_sort(self)
            self._dev_primary_counts = primary_artist_counts_by_album(self.filtered_albums)
            try:
                return original_sort(self)
            finally:
                self._dev_primary_counts = None

        AlbumSortingMixin._sort_filtered = _sort_filtered

    if dev_mode.is_enabled() and not _group_added:
        if DEV_GROUP not in AlbumSortingMixin._SORT_GROUPS:
            AlbumSortingMixin._SORT_GROUPS.append(DEV_GROUP)
        _group_added = True


def unpatch() -> None:
    """Restore the mixin. Used by tests; harmless if never patched."""
    global _orig_sort_key, _orig_sort_filtered, _group_added

    if _orig_sort_key is not None:
        AlbumSortingMixin._sort_key = _orig_sort_key
        _orig_sort_key = None
    if _orig_sort_filtered is not None:
        AlbumSortingMixin._sort_filtered = _orig_sort_filtered
        _orig_sort_filtered = None
    if _group_added:
        with contextlib.suppress(ValueError):
            AlbumSortingMixin._SORT_GROUPS.remove(DEV_GROUP)
        _group_added = False
