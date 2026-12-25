"""Measuring a creator's style from a video made here, whose cuts and grounds are known."""
import subprocess

from reelforge.director import style


def test_cuts_grounds_and_colour(tmp_path):
    p = tmp_path / "a.mp4"
    part = lambda c, i: f"color=c={c}:s=640x360:r=10:d=4,drawbox=x=200:y=120:w=240:h=100:color=0x3060ff:t=fill[{i}]"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-filter_complex", f"{part('0x101418', 'a')};{part('0x303a50', 'b')};{part('0x101418', 'c')};[a][b][c]concat=n=3[o]", "-map", "[o]", "-pix_fmt", "yuv420p", str(p)], check=True)
    s = style.measure(p)
    assert 11.5 < s["seconds"] < 12.5 and s["cut_every"] == 4.0
    assert s["share"]["graphic"] == 1.0 and s["mode"] == "dark"
    r, g, b = (int(s["accent"][i:i + 2], 16) for i in (1, 3, 5))
    assert b > 200 and r < 100


def test_blend_leaves_out_who_shows_no_face():
    s = lambda face, mode, cut: {"cut_every": cut, "graphic_every": 20, "share": {"face": face, "graphic": 1 - face, "screen": 0, "footage": 0}, "stays": {"graphic": 9}, "corner": 0, "mode": mode}
    b = style.blend([s(0.5, "dark", 4), s(0.3, "dark", 6), s(0.0, "light", 9)])
    assert b["share"]["face"] == 0.4 and b["mode"] == "dark" and b["cut_every"] == 6 and style.blend([]) == {}


def test_keeping(tmp_path):
    f = tmp_path / "x" / "s.json"
    style.save(f, {"a": 1})
    assert style.load(f) == {"a": 1} and style.load(tmp_path / "none.json") is None


def test_the_bars_beside_an_upright_reel_are_not_graphics(tmp_path):
    from reelforge import ffmpeg
    f = tmp_path / "r.mp4"
    ffmpeg.ffmpeg(["-f", "lavfi", "-i", "nullsrc=s=180x320:r=10:d=4,geq=random(1)*255:128:128", "-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv420p", str(f)], what="test")  # grain, as in a filmed picture
    assert style.measure(f, tall=True)["share"]["footage"] == 1
