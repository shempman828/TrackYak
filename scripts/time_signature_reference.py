"""
Reference tracks with a known meter, used to calibrate and check
calculate_time_signature on real recordings (synthetic click tracks are in
tests/analysis/test_audio_time_signature.py).

Each entry is (path under LIBRARY_ROOT, expected label, other acceptable labels, group).

* expected: the meter of most of the recording.
* acceptable: other labels that are not an error. Use it for real
  ambiguity only: 6/8 vs 12/8 vs 3/4 for slow triple-feel ballads, a shuffle
  (4/4 or 12/8), or a song with a long section in a second meter.
* group: "odd" (5, 7, 9, 11 or 13 pulses), "compound" (6/8, 12/8, 9/8 feel),
  "triple" (3/4 waltzes), "anchor44" (plain 4/4) or "swing44" (swing jazz in
  4/4, whose swung eighths lean toward triplets). The anchors find false
  positives: an odd or compound label on a plain 4/4 or 3/4 song is the error
  that matters most.

Run it (YakTrack can stay open; nothing is written):

    .venv/bin/python scripts/time_signature_reference.py [--workers N] [--group odd]
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# One BLAS/OpenMP thread per worker process: with one per core in every
# worker, the run is about three times slower.
for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_var, "1")

LIBRARY_ROOT = Path("/music/Music Library/Music")

TRIPLE_FEEL = ("3/4", "6/8", "12/8", "9/8")

REFERENCE_TRACKS: list[tuple[str, str, tuple[str, ...], str]] = [
    # --- Odd meters -----------------------------------------------------------
    ("Pink Floyd/The Dark Side of the Moon/06 - Money.flac", "7/4", ("4/4",), "odd"),  # 4/4 guitar solo in the middle
    ("Pink Floyd/Delicate Sound of Thunder/05 - Money.flac", "7/4", ("4/4",), "odd"),
    ("Dave Brubeck/Time Out/03 - Take Five.flac", "5/4", (), "odd"),
    ("Dave Brubeck/At Carnegie Hall/06 - Take Five (Live).flac", "5/4", (), "odd"),
    ("Peter Gabriel/Peter Gabriel/02 - Solsbury Hill.flac", "7/4", (), "odd"),
    ("The Dave Brubeck Quartet/Time Further Out/03 - Unsquare Dance.flac", "7/4", (), "odd"),
    ("Dave Brubeck/Time Out/01 - Blue Rondo à la Turk.flac", "9/8", ("4/4",), "odd"),  # long 4/4 swing solos
    ("Dave Brubeck/At Carnegie Hall/05 - Blue Rondo A La Turk (Live).flac", "9/8", ("4/4",), "odd"),
    ("Dave Brubeck/At Carnegie Hall/01 - Eleven Four (Live).flac", "11/4", ("11/8",), "odd"),
    ("Radiohead/In Rainbows/01 - 15 Step.flac", "5/4", (), "odd"),
    ("Radiohead/Kid A/09 - Morning Bell.flac", "5/4", (), "odd"),
    ("Radiohead/Kid A/01 - Everything In Its Right Place.flac", "5/4", ("10/4",), "odd"),  # 10/4, i.e. two bars of 5/4
    ("Gorillaz/Gorillaz/02 - 5_4.flac", "5/4", (), "odd"),
    ("Muse/The 2nd Law/07 - Animals.flac", "5/4", (), "odd"),
    ("Soundgarden/Superunknown/08 - Spoonman.flac", "7/4", ("4/4",), "odd"),
    ("Soundgarden/Badmotorfinger/02 - Outshined.flac", "7/4", ("4/4",), "odd"),
    ("Tool/10,000 Days/01 - Vicarious.flac", "5/4", (), "odd"),
    ("Tool/Lateralus/05 - Schism.flac", "13/8", ("5/4", "7/8", "6/8", "7/4", "11/8"), "odd"),  # 5/8 + 7/8 alternation
    ("Tool/Lateralus/09 - Lateralus.flac", "9/8", ("7/8", "11/8", "5/4", "7/4"), "odd"),  # 9/8 + 8/8 + 7/8
    ("Tool/10,000 Days/02 - Jambi.flac", "9/8", ("4/4",), "odd"),
    ("Tool/Fear Inoculum/09 - 7empest.flac", "7/8", ("7/4", "5/4", "11/8", "4/4"), "odd"),
    ("Led Zeppelin/IV/06 - Four Sticks.flac", "11/8", ("5/4", "7/8", "6/8"), "odd"),  # 5/8 + 6/8
    ("Genesis/Duke (Piros)/07 - Turn It On Again.flac", "13/8", ("7/8", "7/4", "11/8", "5/4"), "odd"),
    ("King Crimson/Discipline/07 - Discipline.flac", "5/4", ("7/8", "11/8", "9/8", "7/4"), "odd"),
    # --- Compound meters (12/8, 6/8) ---------------------------------------------
    ("The Jimi Hendrix Experience/Are You Experienced/03 - Red House.flac", "12/8", ("6/8",), "compound"),
    ("R.E.M./Automatic For The People/04 - Everybody Hurts.flac", "12/8", ("6/8",), "compound"),
    ("Etta James/At Last!/02 - At Last.flac", "12/8", ("6/8",), "compound"),
    ("Sam Cooke/Ain't That Good News/07 - A Change Is Gonna Come.flac", "12/8", ("6/8",), "compound"),
    ("Otis Redding/Otis Blue/03 - A Change Is Gonna Come.flac", "12/8", ("6/8",), "compound"),
    ("Aretha Franklin/I Never Loved a Man the Way I Love You/11 - A Change Is Gonna Come.flac", "12/8", ("6/8",), "compound"),
    ("Queen/News of the World/02 - We Are the Champions.flac", "6/8", ("12/8", "3/4"), "compound"),
    ("Jeff Buckley/Grace/06 - Hallelujah.flac", "12/8", ("6/8",), "compound"),
    ("Metallica/Metallica/08 - Nothing Else Matters.flac", "6/8", ("12/8", "3/4"), "compound"),
    ("Alicia Keys/Unplugged/15 - Fallin'.flac", "12/8", ("6/8",), "compound"),
    ("Red Hot Chili Peppers/Blood Sugar Sex Magik/03 - Breaking the Girl.flac", "6/8", ("12/8", "3/4"), "compound"),
    ("Pink Floyd/The Dark Side of the Moon/07 - Us and Them.flac", "6/8", ("12/8", "3/4"), "compound"),
    ("Etta James/Tell Mama/02 - I'd Rather Go Blind.flac", "12/8", ("6/8",), "compound"),
    ("Otis Redding/Otis Blue/05 - I've Been Loving You Too Long.flac", "12/8", ("6/8",), "compound"),
    ("The Jimi Hendrix Experience/Are You Experienced/02 - Manic Depression_01.flac", "9/8", ("3/4", "6/8"), "compound"),
    ("Miles Davis/Kind Of Blue/04 - All Blues.flac", "6/8", ("3/4", "12/8"), "compound"),
    # --- Waltzes and other 3/4 ---------------------------------------------------
    ("Billy Joel/Piano Man/02 - Piano Man.flac", "3/4", ("6/8",), "triple"),
    ("Eagles/One of These Nights/06 - Take It to the Limit.flac", "3/4", ("6/8", "12/8"), "triple"),
    ("Andy Williams/Moon River/01 - Moon River.flac", "3/4", ("6/8",), "triple"),
    ("John Coltrane/My Favorite Things/01 - My Favorite Things.flac", "3/4", ("6/8",), "triple"),
    ("Miles Davis/Someday My Prince Will Come/01 - Someday My Prince Will Come.flac", "3/4", ("6/8",), "triple"),
    ("Tom Jones/Delilah/01 - Delilah.flac", "3/4", ("6/8",), "triple"),
    ("The Beatles/Rubber Soul/02 - Norwegian Wood (This Bird Has Flown).flac", "3/4", ("6/8", "12/8"), "triple"),
    ("Pink Floyd/The Dark Side of the Moon/10 - Eclipse.flac", "3/4", ("6/8",), "triple"),
    ("Eagles/One of These Nights/03 - Hollywood Waltz (2013 Remaster).flac", "3/4", ("6/8",), "triple"),
    ("Bill Monroe/Unknown Album/01 - Kentucky Waltz.flac", "3/4", ("6/8",), "triple"),
    ("Kitty Wells/After Dark/08 - Honky Tonk Waltz (1953 Single Version).flac", "3/4", ("6/8",), "triple"),
    ("Frank Yankovic/Yankovic's Favorite Polkas/02 - Blue Skirt Waltz.flac", "3/4", ("6/8",), "triple"),
    ("Dick Justice/Guian Valley Waltz _ Poor Girl's Waltz/01 - Guian Valley Waltz.flac", "3/4", ("6/8",), "triple"),
    ("The Dave Brubeck Quartet/Time Further Out/01 - It’s a Raggy Waltz.flac", "3/4", ("6/8",), "triple"),  # noqa: RUF001
    ("Pittsburgh Symphony Orchestra/Offenbach_ Gaité Parisienne/14 - Gaîté parisienne _ Offenbach_ Gaîté parisienne - Grand Valse.flac", "3/4", ("6/8",), "triple"),
    ("Berliner Philharmoniker/Radetzky-Marsch/04 - Delirien Waltz, Op.212.flac", "3/4", ("6/8",), "triple"),
    ("Lang Lang/Lang Lang_ The Chopin Album/15 - Grande Valse Brillante, Op. 18, No. 1 in E-Flat Major.flac", "3/4", ("6/8",), "triple"),
    ("Aki Takase/New Blues/06 - Jitterbug Waltz.flac", "3/4", ("6/8",), "triple"),
    ("John Denver/Back Home Again/07 - Annie's Song.flac", "3/4", ("6/8",), "triple"),
    # --- Plain 4/4 anchors --------------------------------------------------------
    ("ABBA/Arrival/02 - Dancing Queen.flac", "4/4", (), "anchor44"),
    ("Stevie Wonder/Talking Book/06 - Superstition.flac", "4/4", (), "anchor44"),
    ("Bee Gees/Saturday Night Fever (The Original Movie Soundtrack)/01 - Stayin' Alive.flac", "4/4", (), "anchor44"),
    ("Coldplay/A Rush Of Blood To The Head/05 - Clocks.flac", "4/4", (), "anchor44"),
    ("Eurythmics/Sweet Dreams (Are Made of This)/06 - Sweet Dreams (Are Made of This).flac", "4/4", (), "anchor44"),
    ("Nirvana/Nevermind/01 - Smells Like Teen Spirit.flac", "4/4", (), "anchor44"),
    ("Queen/Hot Space/06 - Under Pressure.flac", "4/4", (), "anchor44"),
    ("Aretha Franklin/I Never Loved a Man the Way I Love You/01 - Respect.flac", "4/4", (), "anchor44"),
    ("Fleetwood Mac/Rumours/02 - Dreams.flac", "4/4", (), "anchor44"),
    ("Guns N' Roses/Appetite For Destruction/09 - Sweet Child O' Mine.flac", "4/4", (), "anchor44"),
    ("Eric Clapton/Slowhand/01 - Cocaine.flac", "4/4", (), "anchor44"),
    ("Santana/Abraxas/03 - Oye Como Va.flac", "4/4", (), "anchor44"),
    ("Muse/Black Holes And Revelations/03 - Supermassive Black Hole.flac", "4/4", ("12/8",), "anchor44"),
    ("Britney Spears/In The Zone/06 - Toxic.flac", "4/4", (), "anchor44"),
    ("Dolly Parton/Jolene/01 - Jolene.flac", "4/4", (), "anchor44"),
    ("John Lennon/Imagine/01 - Imagine.flac", "4/4", (), "anchor44"),
    ("Foo Fighters/Greatest Hits/03 - Everlong.flac", "4/4", (), "anchor44"),
    ("Radiohead/Pablo Honey/02 - Creep.flac", "4/4", (), "anchor44"),
    ("Radiohead/OK Computer/06 - Karma Police.flac", "4/4", (), "anchor44"),
    ("Radiohead/In Rainbows/09 - Jigsaw Falling Into Place.flac", "4/4", (), "anchor44"),
    ("Tool/Undertow/03 - Sober.flac", "4/4", (), "anchor44"),
    ("Tool/10,000 Days/05 - The Pot.flac", "4/4", (), "anchor44"),
    ("Tool/Ænima/01 - Stinkfist.flac", "4/4", (), "anchor44"),
    ("Pink Floyd/The Dark Side of the Moon/04 - Time.flac", "4/4", (), "anchor44"),
    ("Pink Floyd/The Wall/01 - Hey You.flac", "4/4", (), "anchor44"),
    ("Pink Floyd/The Dark Side of the Moon/08 - Any Colour You Like.flac", "4/4", (), "anchor44"),
    ("Dire Straits/Brothers in Arms/02 - Money for Nothing.flac", "4/4", (), "anchor44"),
    ("ABBA/Arrival/06 - Money, Money, Money.flac", "4/4", (), "anchor44"),
    ("Barrett Strong/Money (That's What I Want) _ Oh I Apologize/01 - Money (That’s What I Want).flac", "4/4", (), "anchor44"),  # noqa: RUF001
    ("Tears For Fears/The Hurting/02 - Mad World.flac", "4/4", (), "anchor44"),
    ("OutKast/Speakerboxxx_The Love Below/09 - Hey Ya!.flac", "4/4", (), "anchor44"),  # one 2/4 bar per phrase
    ("Soundgarden/Superunknown/07 - Black Hole Sun.flac", "4/4", (), "anchor44"),
    ("Creedence Clearwater Revival/Green River/01 - Bad Moon Rising.flac", "4/4", (), "anchor44"),
    ("Johnny Cash/I Walk the Line/01 - I Walk the Line.flac", "4/4", (), "anchor44"),
    ("Fleetwood Mac/Rumours/05 - Go Your Own Way.flac", "4/4", (), "anchor44"),
    ("Supertramp/Breakfast in America/04 - Breakfast in America.flac", "4/4", (), "anchor44"),
    ("King Crimson/Discipline/01 - Elephant Talk.flac", "4/4", (), "anchor44"),
    ("Led Zeppelin/Physical Graffiti/06 - Kashmir.flac", "4/4", ("3/4",), "anchor44"),  # 3/4 riff over 4/4 drums
    ("Deep Purple/Machine Head/06 - Lazy.flac", "4/4", ("12/8",), "anchor44"),  # shuffle
    # --- Swing jazz in 4/4 (swung eighths lean toward triplets: no 12/8) -------
    ("Miles Davis/Kind Of Blue/02 - Freddie Freeloader.flac", "4/4", (), "swing44"),
    ("Miles Davis/Kind Of Blue/01 - So What.flac", "4/4", (), "swing44"),
    ("John Coltrane/Giant Steps/01 - Giant Steps.flac", "4/4", (), "swing44"),
    ("The Delta Rhythm Boys/Presenting.../04 - Take the _A_ Train.flac", "4/4", (), "swing44"),
    ("Dave Brubeck/At Carnegie Hall/01 - St. Louis Blues (Live).flac", "4/4", (), "swing44"),
    ("Dave Brubeck/At Carnegie Hall/04 - Pennies From Heaven (Live).flac", "4/4", (), "swing44"),
    ("Charles Mingus/Blues & Roots/03 - Moanin'.flac", "4/4", (), "swing44"),
    ("John Coltrane/Coltrane's Sound/01 - Body and Soul.flac", "4/4", (), "swing44"),
    ("Benny Goodman/Flying Home _ Rose Room/01 - Flying Home.flac", "4/4", (), "swing44"),
    ("Benny Goodman/Just One Of Those Things _ Get Happy/01 - Get Happy.flac", "4/4", (), "swing44"),
    ("Benny Goodman/Wholly Cats _ Royal Garden Blues/01 - Wholly Cats.flac", "4/4", (), "swing44"),
    ("Count Basie/I Keep Remembering (Someone I Should Forget) _ Out the Window/01 - Out the Window.flac", "4/4", (), "swing44"),
    ("Count Basie/Oh Lady Be Good _ You Can Depend On Me/01 - You Can Depend on Me.flac", "4/4", (), "swing44"),
    ("Count Basie/Chairman Of The Board/04 - Kansas City Shout (2003 Remaster).flac", "4/4", (), "swing44"),
    ("Art Blakey/A Jazz Message/06 - The Song Is You.flac", "4/4", (), "swing44"),
    ("Glenn Miller/Little Brown Jug _ Pavanne/01 - Little Brown Jug.flac", "4/4", (), "swing44"),
    ("Count Basie/Cherokee/01 - Cherokee (Part 2).flac", "4/4", (), "swing44"),
    ("Oscar Peterson/Oscar Peterson Trio Plus One/01 - Brotherhood Of Man.flac", "4/4", (), "swing44"),
]

GROUPS = ("odd", "compound", "triple", "anchor44", "swing44")


def classify(label: str | None, expected: str, acceptable: tuple[str, ...]) -> str:
    """exact, ok (an acceptable label), none (no label) or wrong."""
    if label is None:
        return "none"
    if label == expected:
        return "exact"
    if label in acceptable:
        return "ok"
    return "wrong"


def analyse(rel_path: str) -> tuple[str, float, float, str | None, float, float]:
    """Worker process: (path, bpm, tempo confidence, label, meter confidence, seconds)."""
    from src.analysis.audio.calculations import AudioCalculations

    start = time.perf_counter()
    calc = AudioCalculations(str(LIBRARY_ROOT / rel_path))
    try:
        if not calc._ensure_loaded():
            return rel_path, 0.0, 0.0, None, 0.0, 0.0
        bpm, tempo_confidence = calc.calculate_bpm()
        label, confidence = calc.calculate_time_signature(bpm=bpm, tempo_confidence=tempo_confidence)
        return rel_path, bpm, tempo_confidence, label, confidence, time.perf_counter() - start
    finally:
        calc.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--group", choices=GROUPS)
    args = parser.parse_args()

    tracks = [t for t in REFERENCE_TRACKS if args.group in (None, t[3])]
    missing = [t[0] for t in tracks if not (LIBRARY_ROOT / t[0]).exists()]
    for path in missing:
        print(f"missing: {path}")
    tracks = [t for t in tracks if t[0] not in missing]

    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        results = {r[0]: r for r in pool.map(analyse, [t[0] for t in tracks])}

    tally: dict[str, dict[str, int]] = {g: {"exact": 0, "ok": 0, "none": 0, "wrong": 0} for g in GROUPS}
    for rel_path, expected, acceptable, group in tracks:
        _, bpm, tempo_confidence, label, confidence, seconds = results[rel_path]
        outcome = classify(label, expected, acceptable)
        tally[group][outcome] += 1
        name = Path(rel_path).stem[:44]
        print(f"{group:9} {outcome:5} {expected:>5} -> {label or '-':>5}  conf {confidence:.2f}  bpm {bpm:6.1f} ({tempo_confidence:.2f})  {seconds:4.1f}s  {name}")

    print()
    for group in GROUPS:
        t = tally[group]
        total = sum(t.values())
        if total:
            print(f"{group:9} n={total:3}  exact {t['exact']:3}  ok {t['ok']:3}  none {t['none']:3}  wrong {t['wrong']:3}")


if __name__ == "__main__":
    main()
