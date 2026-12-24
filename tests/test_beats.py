from pathlib import Path

import numpy as np

from reelforge.director import assemble, beats


def test_a_beat_runs_into_its_own_beginning():
    x = beats.loop(5)
    assert 80 < len(x) / beats.SR < 100 and 0.5 < np.abs(x).max() < 0.8
    assert abs(float(x[0]) - float(x[-1])) < 0.02
    parts = [np.sqrt((p ** 2).mean()) for p in np.array_split(x, 32)]
    assert min(parts) > 0.03 and np.array_equal(x, beats.loop(5))


def test_clips_keep_their_beat_and_others_get_another():
    a, b = [Path("C:/x/one.mp4"), Path("two.mp4")], [Path("three.mp4")]
    assert beats.seed(a) == beats.seed([Path("D:/y/one.mp4"), Path("two.mp4")]) != beats.seed(b)
    assert beats.seed(a, 1) != beats.seed(a)


def test_the_beat_steps_back_while_somebody_talks(tmp_path):
    import soundfile as sf

    sr, n = assemble.SR, assemble.SR * 12
    t = np.arange(n) / sr
    talk = (np.sin(2 * np.pi * 180 * t) * 0.2 * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t)) * (t < 6)).astype(np.float32)
    beat = beats.write(tmp_path / "beat.wav", 5)
    loud = {}
    for name, b in (("with", beat), ("without", None)):
        assemble.master(talk, np.zeros(n, np.float32), False, b, tmp_path / f"{name}.wav")
        x = sf.read(str(tmp_path / f"{name}.wav"))[0].mean(1)
        loud[name] = [20 * np.log10(np.sqrt((x[round(a * sr):round(b_ * sr)] ** 2).mean()) + 1e-6) for a, b_ in ((1, 5), (8, 10))]
    assert abs(loud["with"][0] - loud["without"][0]) < 1.5  # the voice is as loud as without it
    assert loud["without"][1] < -60 < loud["with"][1] < loud["with"][0] - 3  # heard in the pause, never louder than the voice


def test_the_cleaned_voice_stays_on_the_lips(tmp_path):
    """Taking out noise must neither make the voice late nor cut off its end."""
    import soundfile as sf

    sr, n = assemble.SR, assemble.SR * 6 + 1234
    r = np.random.default_rng(3)
    talk = (r.normal(0, 0.12, n) * (np.sin(np.arange(n) / sr * 7) > 0.2)).astype(np.float32) + r.normal(0, 0.002, n).astype(np.float32)
    for noisy in (True, False):
        out = tmp_path / f"{noisy}.wav"
        assemble.master(talk, np.zeros(n, np.float32), noisy, None, out)
        x = sf.read(out)[0].mean(1)
        assert abs(len(x) - n) <= 2
        a, room = 2 * sr, sr // 10
        L = [float(np.dot(talk[a:a + sr], x[a + k:a + k + sr])) for k in range(-room, room, 24)]
        assert abs(np.argmax(np.abs(L)) * 24 - room) <= 96  # two thousandths of a second
