"""Coverage for src/foundation/asset_paths.py.

Focus: the one-time relocate of regenerable caches into cache/ and of user
data files from assets/ into config/, plus the cache() helper. The relocate
is best-effort: a failure or an existing target never raises.
"""

from pathlib import Path

from src.foundation import asset_paths


def _wire_dirs(monkeypatch, root: Path):
    """Point every dir constant the migration reads at a scratch tree."""
    config_dir = root / "config"
    images_dir = root / "images"
    cache_dir = root / "cache"
    imagecache_dir = cache_dir / "imagecache"
    for d in (config_dir, images_dir):
        d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(asset_paths, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(asset_paths, "IMAGES_DIR", images_dir)
    monkeypatch.setattr(asset_paths, "CACHE_DIR", cache_dir)
    monkeypatch.setattr(asset_paths, "IMAGECACHE_DIR", imagecache_dir)
    monkeypatch.setattr(asset_paths, "USER_DIR", root)
    return config_dir, images_dir, cache_dir, imagecache_dir


def test_regenerable_caches_live_under_cache_dir():
    assert asset_paths.IMAGECACHE_DIR.parent == asset_paths.CACHE_DIR
    assert asset_paths.WAVEFORMCACHE_DIR.parent == asset_paths.CACHE_DIR
    assert Path(asset_paths.cache("x.json")) == asset_paths.CACHE_DIR / "x.json"


def test_ensure_directories_exist_creates_waveform_cache(monkeypatch, tmp_path):
    wf_dir = tmp_path / "cache" / "waveforms"
    monkeypatch.setattr(asset_paths, "WAVEFORMCACHE_DIR", wf_dir)
    monkeypatch.setattr(asset_paths, "_migrate_legacy_locations", lambda: None)

    asset_paths.ensure_directories_exist()

    assert wf_dir.is_dir()


def test_relocates_legacy_analysis_cache_and_imagecache(monkeypatch, tmp_path):
    config_dir, images_dir, cache_dir, imagecache_dir = _wire_dirs(monkeypatch, tmp_path)
    (config_dir / "analysis_cache.json").write_text('{"analysed_ids": [1, 2]}')
    legacy_imagecache = images_dir / "imagecache"
    legacy_imagecache.mkdir()
    (legacy_imagecache / "artwork_cache.db").write_bytes(b"sqlite-ish")

    asset_paths._migrate_legacy_locations()

    assert not (config_dir / "analysis_cache.json").exists()
    assert (cache_dir / "analysis_cache.json").read_text() == '{"analysed_ids": [1, 2]}'
    assert not legacy_imagecache.exists()
    assert (imagecache_dir / "artwork_cache.db").read_bytes() == b"sqlite-ish"


def test_relocates_user_data_files_from_assets_to_config(monkeypatch, tmp_path):
    config_dir, _, _, _ = _wire_dirs(monkeypatch, tmp_path)
    legacy_assets = tmp_path / "assets"
    legacy_assets.mkdir()
    for name in asset_paths.USER_DATA_FILES:
        (legacy_assets / name).write_text(f'"{name}"')
    (config_dir / "mood_keywords.json").write_text("NEW")  # already migrated: kept

    asset_paths._migrate_legacy_locations()

    for name in asset_paths.USER_DATA_FILES:
        if name == "mood_keywords.json":
            assert (config_dir / name).read_text() == "NEW"
            assert (legacy_assets / name).exists()
        else:
            assert (config_dir / name).read_text() == f'"{name}"'
            assert not (legacy_assets / name).exists()


def test_user_data_files_resolve_under_config_dir():
    from src.common import dismissed_duplicates
    from src.foundation import censor
    from src.lyrics.autotag import mood_scoring, mood_word_review_widget

    paths = [
        dismissed_duplicates.DEFAULT_DISMISSED_DUPLICATES_PATH,
        mood_scoring._KEYWORDS_PATH,
        mood_scoring._OPPOSITES_PATH,
        mood_word_review_widget._KEYWORDS_PATH,
        mood_word_review_widget._DISMISSED_PATH,
        censor._USER_WORDLIST_PATH,
    ]
    for path in paths:
        assert path.parent == asset_paths.CONFIG_DIR, path


def test_relocate_keeps_new_location_when_both_exist(monkeypatch, tmp_path):
    config_dir, _, cache_dir, _ = _wire_dirs(monkeypatch, tmp_path)
    (config_dir / "analysis_cache.json").write_text("OLD")
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / "analysis_cache.json").write_text("NEW")

    asset_paths._migrate_legacy_locations()

    assert (cache_dir / "analysis_cache.json").read_text() == "NEW"
    assert (config_dir / "analysis_cache.json").read_text() == "OLD"


def test_relocate_is_best_effort(monkeypatch, tmp_path):
    config_dir, _, _, _ = _wire_dirs(monkeypatch, tmp_path)
    asset_paths._migrate_legacy_locations()  # nothing legacy present

    (config_dir / "analysis_cache.json").write_text("{}")

    def boom(*_a, **_k):
        raise OSError("cross-device link")

    monkeypatch.setattr(asset_paths.shutil, "move", boom)
    asset_paths._migrate_legacy_locations()  # logged, not raised


def test_dev_mode_user_dir_matches_base_dir():
    # conftest.py points the loaded module at a temp folder, so check a fresh, unpatched copy.
    import importlib.util

    spec = importlib.util.spec_from_file_location("_fresh_asset_paths", asset_paths.__file__)
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    assert fresh.USER_DIR == fresh.BASE_DIR
    assert fresh.CONFIG_DIR.parent == fresh.USER_DIR
    assert fresh.THEMES_DIR.parent == fresh.BASE_DIR


def test_frozen_mode_keeps_user_data_out_of_meipass(monkeypatch, tmp_path):
    import importlib
    import sys

    meipass = tmp_path / "_MEI123"
    exe_dir = tmp_path / "app"
    exe_dir.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "TrackYak"))
    try:
        frozen = importlib.reload(asset_paths)
        assert meipass / "assets" == frozen.ASSETS_DIR
        assert meipass / "themes" == frozen.THEMES_DIR
        for d in (frozen.CONFIG_DIR, frozen.LOGS_DIR, frozen.CACHE_DIR, frozen.PLAYLISTS_DIR, frozen.IMAGES_DIR, frozen.CHARTS_DIR):
            assert exe_dir in d.parents
    finally:
        monkeypatch.undo()
        importlib.reload(asset_paths)
