"""
One-time backfill after the BPM and danceability fixes.

The old BPM estimate fell back to 120 BPM / confidence 0.1 on most tracks,
and the old danceability formula stopped at 0.65 and ranked speech and chant
highest. This recalculates, for every analysed track, the fields that depend
on them:

    bpm, tempo_confidence, primary_time_signature, time_signature_confidence,
    danceability, valence

The time-signature label is stored empty while
TIME_SIGNATURE_LABELS_ENABLED is False (see rhythm_mixin.py); its confidence
is stored. Valence uses the stored mode, key_confidence and spectral_centroid (they do
not change). No other analysis field is touched. Each changed track gets
needs_tag_write = 1, so the next tag write puts the new values in its file.

The database is copied to backups/ first. Results are committed every
COMMIT_EVERY tracks, in track_id order: after an interruption, run again
with --after-id <the last id printed> to continue.

Close YakTrack before you run it. From the repo root:

    python scripts/backfill_rhythm_analysis.py [--after-id N] [--limit N] [--workers N]
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts._db_backup import backup_db

DB_PATH = "music_library.db"
COMMIT_EVERY = 200

FIELDS = ("bpm", "tempo_confidence", "primary_time_signature", "time_signature_confidence", "danceability", "valence")


def recalculate(row: tuple) -> tuple[int, dict | None, str | None]:
    """Worker process: new rhythm values for one track. Plain values only cross the process boundary."""
    track_id, path, mode, key_confidence, centroid = row
    from src.analysis.audio.calculations import AudioCalculations
    from src.analysis.audio.rhythm_mixin import TIME_SIGNATURE_LABELS_ENABLED

    if not path or not Path(path).exists():
        return track_id, None, "file not found"
    calc = AudioCalculations(path)
    try:
        if not calc._ensure_loaded():
            return track_id, None, "cannot decode"
        bpm, tempo_confidence = calc.calculate_bpm()
        time_signature, time_signature_confidence = calc.calculate_time_signature(bpm=bpm, tempo_confidence=tempo_confidence)
        if not TIME_SIGNATURE_LABELS_ENABLED:
            time_signature = None
        values = {
            "bpm": bpm,
            "tempo_confidence": tempo_confidence,
            "primary_time_signature": time_signature,
            "time_signature_confidence": time_signature_confidence,
            "danceability": calc.calculate_danceability(),
            "valence": calc.calculate_valence(bpm=bpm, mode=mode, key_confidence=key_confidence, centroid=centroid),
        }
        return track_id, values, None
    except Exception as e:
        return track_id, None, str(e)
    finally:
        calc.release()


def select_tracks(con: sqlite3.Connection, after_id: int, limit: int | None) -> list[tuple]:
    query = "SELECT track_id, track_file_path, mode, key_confidence, spectral_centroid FROM tracks WHERE danceability IS NOT NULL AND track_file_path IS NOT NULL AND track_id > ? ORDER BY track_id"
    rows = con.execute(query, (after_id,)).fetchall()
    return rows[:limit] if limit else rows


def write_results(con: sqlite3.Connection, results: list[tuple[int, dict]]) -> int:
    """Write the new values; mark a track for tag write only when a value changed. Returns rows changed."""
    changed = 0
    for track_id, values in results:
        old = con.execute(f"SELECT {', '.join(FIELDS)} FROM tracks WHERE track_id = ?", (track_id,)).fetchone()
        if old is not None and tuple(old) == tuple(values[f] for f in FIELDS):
            continue
        assignments = ", ".join(f"{f} = ?" for f in FIELDS)
        con.execute(f"UPDATE tracks SET {assignments}, needs_tag_write = 1 WHERE track_id = ?", (*(values[f] for f in FIELDS), track_id))
        changed += 1
    con.commit()
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--after-id", type=int, default=0, help="continue after this track_id")
    parser.add_argument("--limit", type=int, default=None, help="process at most this many tracks")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    parser.add_argument("--no-backup", action="store_true", help="skip the database copy (only with --after-id, after a first run)")
    args = parser.parse_args()

    if not Path(DB_PATH).exists():
        sys.exit(f"{DB_PATH} not found -- run this from the repo root.")
    if args.no_backup and not args.after_id:
        sys.exit("--no-backup is only for continuing a run (--after-id).")
    if not args.no_backup:
        print(f"Backed up database to {backup_db(DB_PATH, tag='rhythm')}", flush=True)

    con = sqlite3.connect(DB_PATH, timeout=60)
    rows = select_tracks(con, args.after_id, args.limit)
    total = len(rows)
    print(f"{total} analysed track(s) to recalculate with {args.workers} worker(s).", flush=True)

    done = changed = failed = 0
    pending: list[tuple[int, dict]] = []
    last_id = args.after_id
    start = time.monotonic()
    try:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            # map() keeps track_id order, so "last id written" is a safe resume point
            for track_id, values, error in pool.map(recalculate, rows, chunksize=4):
                done += 1
                if error:
                    failed += 1
                    print(f"  skipped track {track_id}: {error}", flush=True)
                else:
                    pending.append((track_id, values))
                last_id = track_id
                if len(pending) >= COMMIT_EVERY or done == total:
                    changed += write_results(con, pending)
                    pending.clear()
                    rate = done / max(time.monotonic() - start, 1e-6)
                    eta_min = (total - done) / rate / 60 if rate else 0
                    print(f"  {done}/{total} done, {changed} changed, {failed} skipped; last id {last_id}; about {eta_min:.0f} min left", flush=True)
    except KeyboardInterrupt:
        changed += write_results(con, pending)
        print(f"\nStopped. Continue with: python scripts/backfill_rhythm_analysis.py --after-id {last_id} --no-backup")
        return
    finally:
        con.close()

    print(f"\nDone: {done} track(s), {changed} changed (marked for tag write), {failed} skipped.")


if __name__ == "__main__":
    main()
