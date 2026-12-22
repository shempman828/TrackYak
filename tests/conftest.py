import os
from pathlib import Path
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# The offscreen platform has no GL. With PySide6 6.12, Chromium's in-process GPU thread
# stops the run (SIGTRAP) when a second QWebEngineView starts after one was destroyed.
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

# Point every user-data directory at a temporary folder before any src module is imported.
# Without this, tests that save Config, the play queue or other user files write to the user's real
# config/config.ini (for example the main window size and dock layout) and logs.
from src.foundation import asset_paths

_REAL_CONFIG_DIR = asset_paths.CONFIG_DIR
_TEST_USER_DIR = Path(tempfile.mkdtemp(prefix="yaktrack-tests-"))


def _redirect_user_dirs():
    asset_paths.USER_DIR = _TEST_USER_DIR
    asset_paths.IMAGES_DIR = _TEST_USER_DIR / "images"
    asset_paths.LOGS_DIR = _TEST_USER_DIR / "logs"
    asset_paths.PLAYLISTS_DIR = _TEST_USER_DIR / "playlists"
    asset_paths.CONFIG_DIR = _TEST_USER_DIR / "config"
    asset_paths.CACHE_DIR = _TEST_USER_DIR / "cache"
    asset_paths.ARTIST_IMAGES_DIR = asset_paths.IMAGES_DIR / "artist_images"
    asset_paths.IMAGECACHE_DIR = asset_paths.CACHE_DIR / "imagecache"
    asset_paths.WAVEFORMCACHE_DIR = asset_paths.CACHE_DIR / "waveforms"
    asset_paths.CHARTS_DIR = _TEST_USER_DIR / "assets" / "charts"


_redirect_user_dirs()

# QSettings (dock tabs, tree expansion) must not write to the user's real settings either.
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

for _fmt in (QSettings.NativeFormat, QSettings.IniFormat):
    QSettings.setPath(_fmt, QSettings.UserScope, str(_TEST_USER_DIR / "qsettings"))
import pytest  # noqa: E402


def _real_config_snapshot():
    return {p.name: p.stat().st_mtime_ns for p in _REAL_CONFIG_DIR.glob("*") if p.is_file()} if _REAL_CONFIG_DIR.exists() else {}


@pytest.fixture(scope="session", autouse=True)
def _user_config_untouched():
    """Fail the run if a test changed a file in the user's real config folder."""
    before = _real_config_snapshot()
    yield
    after = _real_config_snapshot()
    changed = sorted(n for n in before.keys() | after.keys() if before.get(n) != after.get(n))
    assert not changed, f"tests changed the user's real config files: {changed}"


@pytest.fixture(autouse=True)
def _qsettings_cleared():
    """Start each test with empty QSettings, so saved view state from one test does not leak into the next."""
    QSettings().clear()


@pytest.fixture(autouse=True)
def _user_dirs_redirected():
    """Apply the redirect again: a test that reloads asset_paths resets it to the real folders."""
    if asset_paths.CONFIG_DIR != _TEST_USER_DIR / "config":
        _redirect_user_dirs()


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app
