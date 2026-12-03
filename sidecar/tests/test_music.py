"""The code composer: sections start on their cue, harmony stays in key with smooth pads, the track is clean."""

import numpy as np
import soundfile as sf

from ai import prompts
from ai.media import music
from ai.media.helpers.synth import SR, note_midi
from ai.media.music import Composer

CLEAN = note_midi(prompts.looks()["clean"].key)  # A3 = 57


def test_sections_start_on_their_cue():
    bar = 4 * 60 / 104
    bars = music.section_bars(30.0, [{"t": 0, "kind": "intro"}, {"t": 6.92, "kind": "groove"}, {"t": 20.0, "kind": "drop"}], bar)
    starts = [(round(t, 2), s) for t, s, k in bars if k == 0]
    assert starts == [(0.0, "intro"), (6.92, "groove"), (20.0, "drop")]
    assert all(b2[0] - b1[0] <= bar + 1e-6 for b1, b2 in zip(bars, bars[1:]))


def test_harmony_is_in_key_and_voice_led():
    prev = None
    for step in music.PROG_SETS[0]["groove"]:
        ch = music._chord(CLEAN, step, prev)
        assert all((n - 57) % 12 in {0, 2, 3, 5, 7, 8, 10} for n in ch["pad"])  # A natural minor
        if prev:
            assert sum(min(abs(n - q) for q in prev) for n in ch["voicing"]) <= 5  # smooth pad movement
        prev = ch["voicing"]


def test_compose_writes_a_clean_track(tmp_path):
    out = tmp_path / "m.wav"
    r = Composer(12.0, [{"t": 0, "kind": "intro"}, {"t": 4.6, "kind": "drop"}, {"t": 9.2, "kind": "outro"}], 104.0, 7, "hype").write(str(out))
    x, sr = sf.read(out)
    assert sr == SR and abs(len(x) / sr - 12.05) < 0.01
    assert not np.isnan(x).any() and 0.8 < np.abs(x).max() <= 0.9
    assert r["sections"][:2] == ["0.00:intro", "4.60:drop"]


def test_every_track_stays_in_key_and_tracks_differ(tmp_path):
    """A different track (the assistant's "change the music") moves key and progressions, never out of key."""
    for track in range(len(music.PROG_SETS) * 2):
        tonic = CLEAN + music.KEY_SHIFT[track % len(music.KEY_SHIFT)]
        for sec, steps in music.PROG_SETS[track % len(music.PROG_SETS)].items():
            for step in steps:
                ch = music._chord(tonic, step, None)
                assert all((n - tonic) % 12 in {0, 2, 3, 5, 7, 8, 10} for n in ch["pad"]), (track, sec)
    cues = [{"t": 0, "kind": "intro"}, {"t": 4.6, "kind": "drop"}]
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    Composer(8.0, cues, 104.0, 7, "clean", 0).write(str(a))
    Composer(8.0, cues, 104.0, 7, "clean", 1).write(str(b))
    xa, _ = sf.read(a)
    xb, _ = sf.read(b)
    assert np.abs(xa - xb).mean() > 0.01


def test_note_names():
    assert [note_midi(n) for n in ("A3", "C3", "F#2", "Bb3")] == [57, 48, 42, 58]
