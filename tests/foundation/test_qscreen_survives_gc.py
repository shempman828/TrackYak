"""Regression: freeing a dialog through the garbage collector must not delete the QScreen.

PySide6 before 6.12 makes the shared QScreen object a child of each widget that
calls screen(). When the garbage collector freed such a dialog from a reference
cycle, shiboken also deleted the C++ QScreen, and the next new widget crashed
the process in QScreen::virtualSiblings(). The scenario runs in a subprocess,
so that a crash fails this test and does not stop the whole suite.
"""

from pathlib import Path
import subprocess
import sys
import textwrap

_ROOT = Path(__file__).resolve().parents[2]

_SCENARIO = textwrap.dedent(
    """
    import gc
    import os
    import sys
    from types import SimpleNamespace

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    sys.path.insert(0, sys.argv[1])

    from PySide6.QtWidgets import QApplication, QWidget

    from src.place.dialogs.place_edit import PlaceEditDialog
    from src.place.place_assoc_details import AssociationDetailsDialog

    def place(place_id, name, parent_id=None):
        return SimpleNamespace(
            place_id=place_id, place_name=name, place_type="City", place_latitude=None,
            place_longitude=None, place_description="", parent_id=parent_id, MBID=None,
        )

    places = [place(1, "France"), place(2, "Paris", parent_id=1)]
    get = SimpleNamespace(
        get_all_entities=lambda *a, **k: list(places),
        get_entity_object=lambda *a, **k: next((p for p in places if p.place_id == k.get("place_id")), None),
    )
    app = QApplication([])
    gc.disable()  # keep both dialogs alive until the one collection below

    edit = PlaceEditDialog(SimpleNamespace(get=get), None, places[1])
    edit.show()
    app.processEvents()
    edit._show_error(edit.name_error, "Error text")  # its deferred grow calls screen()
    for _ in range(3):
        app.processEvents()
    edit.close()
    edit._cycle = [edit]
    del edit

    no_music = SimpleNamespace(get=SimpleNamespace(get_all_entities=lambda *a, **k: []))
    details = AssociationDetailsDialog(no_music, place(3, "A"))  # calls screen()
    details.close()
    details._cycle = [details]
    del details

    gc.enable()
    gc.collect()
    for _ in range(20):
        QWidget()  # reads the screen; crashed if the QScreen was deleted
    assert app.primaryScreen() is not None
    print("OK")
    """
)


def test_collected_dialogs_leave_the_screen_valid():
    result = subprocess.run([sys.executable, "-c", _SCENARIO, str(_ROOT)], capture_output=True, text=True, timeout=120, cwd=_ROOT, check=False)
    assert result.returncode == 0, f"exit code {result.returncode}\n{result.stderr[-2000:]}"
    assert result.stdout.strip().endswith("OK")
