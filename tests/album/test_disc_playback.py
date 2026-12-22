"""Play and queue actions of the album Disc tab (TrackSortingDisplay and DiscTabView).

Feature: double-click a track row to play it now at the current queue
position, "Play Next" and "Add to End of Queue" in the track context menu,
and a Shuffle button that replaces the queue with the album in random order.
Edit Track moved off the double-click to the context menu.
"""

from types import SimpleNamespace

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QMenu

from src.album.disc.disc_sorting import TrackSortingDisplay
from src.album.disc.disc_view import DiscTabView
from src.player.core.queue_utility import QueueManager


def _track(track_id, name="Track", disc_id=None, track_number=1):
    return SimpleNamespace(track_id=track_id, track_name=name, disc_id=disc_id, track_number=track_number, side=None, duration_formatted="3:00", track_file_path=f"/music/{track_id}.flac")


class _FakePlayer:
    def __init__(self):
        self.loaded = []
        self.play_calls = 0

    def load_track(self, path):
        self.loaded.append(str(path))
        return True

    def play(self):
        self.play_calls += 1


class _FakeGet:
    def __init__(self, tracks=()):
        self._tracks = {t.track_id: t for t in tracks}
        self.session = SimpleNamespace(expire_all=lambda: None)

    def get_entity_object(self, model_name, track_id=None, **kwargs):
        return self._tracks.get(track_id)

    def get_all_entities(self, model_name, **kwargs):
        return list(self._tracks.values()) if model_name == "Track" else []


class _FakeController:
    def __init__(self, tracks=()):
        self.get = _FakeGet(tracks)
        self.queue_manager = QueueManager()
        self.mediaplayer = _FakePlayer()


def _view(tracks, virtual_links=()):
    controller = _FakeController(tracks)
    return TrackSortingDisplay(tracks, virtual_links=list(virtual_links), controller=controller), controller


def _rows(view):
    group = view.topLevelItem(0)
    return [group.child(i) for i in range(group.childCount())]


def _ids(tracks):
    return [t.track_id for t in tracks]


def _menu_actions(view, item, monkeypatch):
    menus = []

    class _RecordingMenu(QMenu):
        def exec(self, *a, **k):
            menus.append(self)

    monkeypatch.setattr("src.album.disc.disc_sorting.QMenu", _RecordingMenu)
    view.itemAt = lambda _pos: item
    view.show_context_menu(QPoint(0, 0))
    return {a.text().strip(): a for a in menus[0].actions() if a.text()}


# AC1 -------------------------------------------------------------------------


def test_double_click_plays_track_at_current_position(qapp):
    album = [_track(1, track_number=1), _track(2, track_number=2)]
    view, controller = _view(album)
    qm = controller.queue_manager
    current, upcoming = _track(90), _track(91)
    qm.add_tracks_to_queue([current, upcoming])

    view.itemDoubleClicked.emit(_rows(view)[1], 1)

    assert _ids(qm.queue) == [2, 91]
    assert list(qm.history)[-1] is current
    assert controller.mediaplayer.loaded == ["/music/2.flac"]
    assert controller.mediaplayer.play_calls == 1


def test_double_click_plays_track_on_empty_queue(qapp):
    album = [_track(1)]
    view, controller = _view(album)

    view.itemDoubleClicked.emit(_rows(view)[0], 1)

    assert _ids(controller.queue_manager.queue) == [1]
    assert not controller.queue_manager.history
    assert controller.mediaplayer.play_calls == 1


def test_double_click_plays_virtual_track(qapp):
    physical = _track(1)
    borrowed = _track(5, name="Borrowed", track_number=2)
    link = SimpleNamespace(track=borrowed, virtual_disc_number=None, virtual_track_number=2, virtual_side=None)
    view, controller = _view([physical], [link])
    virtual_row = next(r for r in _rows(view) if r.data(0, 256) == 5)

    view.itemDoubleClicked.emit(virtual_row, 1)

    assert _ids(controller.queue_manager.queue) == [5]
    assert controller.mediaplayer.loaded == ["/music/5.flac"]


# AC2 -------------------------------------------------------------------------


def test_double_click_track_does_not_open_editor(qapp, monkeypatch):
    album = [_track(1)]
    view, _controller = _view(album)
    edited = []
    monkeypatch.setattr(view, "_edit_track", edited.append)

    view.itemDoubleClicked.emit(_rows(view)[0], 1)

    assert edited == []


def test_context_menu_still_offers_edit_track(qapp, monkeypatch):
    album = [_track(1)]
    view, _controller = _view(album)
    edited = []
    monkeypatch.setattr(view, "_edit_track", edited.append)

    actions = _menu_actions(view, _rows(view)[0], monkeypatch)
    next(a for text, a in actions.items() if "Edit Track" in text).trigger()

    assert edited == [[1]]


# AC3 -------------------------------------------------------------------------


def test_play_next_inserts_selection_in_row_order_after_current(qapp, monkeypatch):
    album = [_track(1, track_number=1), _track(2, track_number=2), _track(3, track_number=3)]
    view, controller = _view(album)
    qm = controller.queue_manager
    qm.add_tracks_to_queue([_track(90), _track(91)])
    rows = _rows(view)
    rows[2].setSelected(True)
    rows[0].setSelected(True)

    actions = _menu_actions(view, rows[0], monkeypatch)
    next(a for text, a in actions.items() if "Play Next" in text).trigger()

    assert _ids(qm.queue) == [90, 1, 3, 91]
    assert controller.mediaplayer.play_calls == 0


# AC4 -------------------------------------------------------------------------


def test_add_to_end_of_queue_appends_selection(qapp, monkeypatch):
    album = [_track(1, track_number=1), _track(2, track_number=2)]
    view, controller = _view(album)
    qm = controller.queue_manager
    qm.add_tracks_to_queue([_track(90), _track(91)])

    actions = _menu_actions(view, _rows(view)[1], monkeypatch)
    next(a for text, a in actions.items() if "End of Queue" in text).trigger()

    assert _ids(qm.queue) == [90, 91, 2]
    assert controller.mediaplayer.play_calls == 0


# AC5 -------------------------------------------------------------------------


class _StubAlbum:
    album_id = 1
    album_name = "Test Album"
    release_type = None


def test_shuffle_button_replaces_queue_with_album_and_plays(qapp):
    album = [_track(i, track_number=i) for i in range(1, 6)]
    controller = _FakeController(album)
    qm = controller.queue_manager
    qm.add_tracks_to_queue([_track(90), _track(91)])
    view = DiscTabView(_StubAlbum(), controller)

    assert view.shuffle_btn.isEnabled()
    view.shuffle_btn.click()

    assert sorted(_ids(qm.queue)) == [1, 2, 3, 4, 5]
    assert controller.mediaplayer.loaded == [qm.queue[0].track_file_path]
    assert controller.mediaplayer.play_calls == 1


def test_shuffle_button_disabled_when_album_has_no_tracks(qapp):
    view = DiscTabView(_StubAlbum(), _FakeController([]))

    assert not view.shuffle_btn.isEnabled()
