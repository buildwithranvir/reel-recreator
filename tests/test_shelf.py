"""The REEL EDITOR section: clips, creators and the brand."""
import io
import time

import pytest
from fastapi.testclient import TestClient

from reelforge import fetch
from reelforge.api.server import create_app
from reelforge.director import shelf
from reelforge.ffmpeg import ffmpeg


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("REELFORGE_HOME", str(tmp_path / "home"))
    a = create_app(tmp_path / "out", db_path=tmp_path / "jobs.sqlite3", start_worker=False, labels=tmp_path / "labels")
    with TestClient(a, headers={"X-ReelForge": "1"}) as c:
        yield c


def video(dst, size="64x112", src="testsrc2", sec=1, sound=False):
    ffmpeg(["-f", "lavfi", "-i", f"{src}=size={size}:rate=10", *(["-f", "lavfi", "-i", "sine=300"] if sound else []), "-t", str(sec), "-pix_fmt", "yuv420p", str(dst)], what="tiny")
    return dst


def seen(c, name="clips"):
    for _ in range(100):
        L = c.get("/api/director").json()[name]
        if all(x["ready"] for x in L):
            return L
        time.sleep(0.1)
    raise AssertionError(L)


def test_clips_dropped_and_chosen(app, tmp_path, monkeypatch):
    a, b = video(tmp_path / "a.mp4"), video(tmp_path / "b.mp4", "112x64", "testsrc", sound=True)
    with a.open("rb") as f:
        assert app.post("/api/director/clips/files", files={"files": ("a.mp4", f)}).json() == {"added": 1}
    monkeypatch.setattr(shelf, "pick", lambda title: [b, a])
    assert app.post("/api/director/clips/choose").json() == {"added": 1}  # a is there already
    L = seen(app)
    assert [(x["name"], x["shape"], x["kind"], x["copied"]) for x in L] == [("a.mp4", "tall", "extra", True), ("b.mp4", "wide", "extra", False)]
    assert app.get(f"/api/director/clips/{L[0]['id']}/thumb").status_code == 200
    app.put("/api/director/clips/order", json={"ids": [L[1]["id"], L[0]["id"]]})
    app.post(f"/api/director/clips/{L[0]['id']}/kind", json={"kind": "talking"})
    assert [(x["name"], x["kind"]) for x in seen(app)] == [("b.mp4", "extra"), ("a.mp4", "talking")]
    copy = shelf.CLIPS.folder / "a.mp4"
    assert copy.is_file()
    for x in L:
        assert app.delete(f"/api/director/clips/{x['id']}").json() == {"ok": True}
    assert not copy.exists() and a.is_file() and b.is_file()  # the user's own files are never touched


def test_same_clip_twice_is_kept_once(app, tmp_path):
    a = video(tmp_path / "a.mp4")
    for name in ("a.mp4", "again.mp4"):
        with a.open("rb") as f:
            app.post("/api/director/clips/files", files={"files": (name, f)})
    assert len(seen(app)) == 1 and len(list(shelf.CLIPS.folder.iterdir())) == 1


def test_wrong_files_are_refused(app, tmp_path):
    assert app.post("/api/director/clips/files", files={"files": ("x.txt", b"hi")}).status_code == 400
    r = app.post("/api/director/creators/files", files={"files": ("x.mp4", b"hi")})
    assert r.status_code == 400 and not list(shelf.CREATORS.folder.iterdir())
    assert app.post("/api/director/nope/files", files={"files": ("x.mp4", b"hi")}).status_code == 404
    assert app.delete("/api/director/clips/..%2Fx").status_code in (400, 404, 405)


def test_brand(app):
    b = app.put("/api/director/brand", json={"name": "  My  channel ", "accent": "#FFD22E", "mode": "dark", "words": "GPT, RAG\nGPT, Llama"}).json()
    assert (b["name"], b["accent"], b["mode"], b["words"]) == ("My channel", "#ffd22e", "dark", ["GPT", "RAG", "Llama"])
    assert app.put("/api/director/brand", json={"accent": "red"}).status_code == 400
    assert app.get("/api/director").json()["brand"]["name"] == "My channel"


def test_what_is_no_longer_used_is_not_kept(app):
    shelf._write("brand.json", {"name": "Mine", "music": "C:/songs"})
    b = app.put("/api/director/brand", json={"music": "Z:/nope", "stock_key": "x"}).json()
    assert b["name"] == "Mine" and not {"music", "stock_key"} & set(b)


def test_logo(app):
    from PIL import Image

    f = io.BytesIO()
    Image.new("RGBA", (3000, 900), (10, 20, 30, 128)).save(f, "PNG")
    r = app.post("/api/director/brand/logo/light", files={"file": ("l.png", f.getvalue())})
    assert r.json()["logos"]["light"] and not r.json()["logos"]["dark"]
    im = Image.open(io.BytesIO(app.get("/api/director/brand/logo/light").content))
    assert im.size == (2000, 600) and im.mode == "RGBA"
    assert app.post("/api/director/brand/logo/light", files={"file": ("l.png", b"no")}).status_code == 400
    assert app.post("/api/director/brand/logo/other", files={"file": ("l.png", f.getvalue())}).status_code == 400
    assert app.delete("/api/director/brand/logo/light").json()["logos"]["light"] == 0


def test_creator_from_a_link(app, tmp_path, monkeypatch):
    a, asked = video(tmp_path / "a.mp4", "112x64"), {}

    def fake(url, folder, cookies_from=None, **kw):
        asked.update(kw)
        folder.mkdir(parents=True, exist_ok=True)
        return video(folder / "youtube-abc.mp4", "112x64")

    monkeypatch.setattr(fetch, "download", fake)
    assert a.is_file() and app.post("/api/director/links", json={"text": "https://www.youtube.com/watch?v=abc"}).json() == {"added": 1}
    for _ in range(80):
        if app.get("/api/director").json()["creators"]:
            break
        time.sleep(0.1)
    assert [x["name"] for x in seen(app, "creators")] == ["youtube-abc.mp4"]
    assert asked["longest"] > 3600


def test_speech_is_told_from_noise(tmp_path):
    p = video(tmp_path / "n.mp4", sec=3, sound=True)
    assert shelf.speech_part(p, 3) < 0.1


def test_the_brand_is_saved_while_the_page_reads_it(app):
    import threading
    end, wrong = threading.Event(), []

    def read():
        while not end.is_set():
            try:
                shelf.brand()
            except Exception as e:
                wrong.append(e)
    T = [threading.Thread(target=read) for _ in range(3)]
    [t.start() for t in T]
    try:
        for i in range(150):
            assert shelf.save_brand({"name": f"n{i}"})["name"] == f"n{i}"
    finally:
        end.set()
        [t.join() for t in T]
    assert not wrong


def test_reels_have_their_own_list_and_are_learned_from_apart(app, tmp_path, monkeypatch):
    from reelforge.director import learn, videos

    def fake(url, folder, cookies_from=None, **kw):
        folder.mkdir(parents=True, exist_ok=True)
        return video(folder / f"instagram-{url[-1]}.mp4", "64x112")
    monkeypatch.setattr(fetch, "download", fake)
    assert app.post("/api/director/links", json={"text": "https://www.instagram.com/reel/a\nhttps://www.instagram.com/reel/b", "to": "reels"}).json() == {"added": 2}
    for _ in range(100):
        d = app.get("/api/director").json()
        if d["reels"] and all(x["ready"] and x["style"] for x in d["reels"]):
            break
        time.sleep(0.1)
    assert d["reels"] and not d["creators"] and {i["to"] for i in d["links"]} == {"reels"} and d["reels"][0]["shape"] == "tall" and d["reels"][0]["learned"] is False

    class Eyes:
        def ask(self, system, text, schema=None, images=(), **k):
            if "rules" in schema["properties"]:
                return {"rules": [f"Put rule number {n} of the reels right in the middle of the picture." for n in ("one", "two", "three")]}
            return {"whole_picture": ["Fill most of the upright picture with one large thing.", "Keep all words in the middle of it.", "Let one word grow at a time."], "beside_the_speaker": []}
    monkeypatch.setattr(learn, "_sheet", lambda *a: tmp_path / "x.jpg")
    monkeypatch.setattr(learn.ffmpeg, "ffprobe_json", lambda p: {"format": {"duration": 30}})
    assert [c["shape"] for c in learn.to_study()] == ["tall"] * len(d["reels"])
    for c in learn.to_study():
        learn.study(Eyes(), shelf.REELS.folder / c["name"], c["id"], learn.REEL, True)
    learn.condense(Eyes(), ("tall",))
    assert not learn.to_study() and app.get("/api/director").json()["reels"][0]["learned"] and app.get("/api/director").json()["learning"]["reels"] == len(d["reels"])
    assert "of the reels" in learn.advice("full", [], "tall") and "of the reels" not in learn.advice("full", [], "wide")
    assert videos.styles(["tall"]) and not videos.styles(["wide"]) and not videos.styles(["wide", "tall"])


def test_there_is_one_list_of_clips(app, tmp_path):
    """What is put in on the page is there for reels in which nobody talks too, next to the clips from before, and never twice."""
    a, b = video(tmp_path / "a.mp4"), video(tmp_path / "b.mp4", src="testsrc")
    from reelforge.editor import library
    (library.home() / "before.mp4").write_bytes(b.read_bytes())
    (library.home() / "same.mp4").write_bytes(a.read_bytes())
    with a.open("rb") as f:
        app.post("/api/director/clips/files", files={"files": ("a.mp4", f)})
    assert sorted(x["name"] for x in app.get("/api/clips").json()) == ["a.mp4", "before.mp4"]


def test_the_ai_trains_on_reels_and_on_long_videos(app, tmp_path):
    shelf.REELS.add(video(tmp_path / "r.mp4"))
    shelf.CREATORS.add(video(tmp_path / "c.mp4", "112x64"))
    seen(app, "reels"), seen(app, "creators")
    assert [x["name"] for x in shelf.liked()] == ["r.mp4", "c.mp4"]
    (tmp_path / "r.mp4").unlink()
    assert [x["name"] for x in shelf.liked()] == ["c.mp4"]
