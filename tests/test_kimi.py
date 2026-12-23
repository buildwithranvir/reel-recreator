"""Kimi at NVIDIA, against a stand-in on this computer: nothing here goes online."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from reelforge.director import doing, invent, kimi, make, shelf, videos
from reelforge.errors import ReelForgeError
from tests.test_shelf import app  # noqa: F401
from tests.test_videos import talk, wait  # noqa: F401

KEY = "nvapi-" + "x" * 40
FORM = {"type": "object", "required": ["n"], "additionalProperties": False, "properties": {"n": {"type": "integer", "minimum": 0, "maximum": 5}}}


@pytest.fixture()
def nvidia(monkeypatch):
    got, answers = [], []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.headers["Authorization"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            code, text, *end = answers.pop(0) if answers else (200, '{"n": 1}')
            self.send_response(code)
            if code == 302:
                self.send_header("Location", "/elsewhere")
            self.end_headers()
            if code == 200:
                for m in ({"reasoning_content": "hmm"}, {"content": text[:5]}, {"content": text[5:]}):
                    self.wfile.write(f"data: {json.dumps({'choices': [{'delta': m, 'finish_reason': None}]})}\n\n".encode())
                self.wfile.write(f"data: {json.dumps({'choices': [{'delta': {}, 'finish_reason': end[0] if end else 'stop'}]})}\n\ndata: [DONE]\n\n".encode())

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(kimi, "URL", f"http://127.0.0.1:{s.server_port}/v1")
    monkeypatch.setattr(kimi, "GAP", 0)
    monkeypatch.setattr(kimi.Kimi, "_wait", lambda *a: None)
    yield got, answers
    s.shutdown()
    s.server_close()


def test_questions_and_answers(nvidia, tmp_path):
    got, answers = nvidia
    said = []
    k = kimi.Kimi(KEY)
    pic = tmp_path / "a.jpg"
    pic.write_bytes(b"jpg")
    answers += [(200, 'Here it is: ```json\n{"n": 9, "extra": 1}\n```')]
    with doing.told(said.append):
        assert k.ask("You count.", "How many?", schema=FORM, images=[pic], most=2200) == {"n": 5}
    who, body = got[0]
    assert who == f"Bearer {KEY}" and body["model"] == "moonshotai/kimi-k3.1-pro" and body["reasoning_effort"] == "high"
    assert set(body) <= {"model", "messages", "max_tokens", "stream", "reasoning_effort", "seed"}  # it refuses everything else
    assert body["messages"][1]["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert any("thinking" in s.get("detail", "") for s in said) and KEY not in json.dumps(said)
    answers += [(429, ""), (503, ""), (200, "no json"), (200, '{"n": 2}')]
    assert k.ask("s", "t", schema=FORM) == {"n": 2} and "right form" in str(got[-1][1]["messages"][1])
    answers += [(200, "no"), (200, "again no")]
    with pytest.raises(ValueError):
        k.ask("s", "t", schema=FORM)
    answers += [(200, '{"n": 1', "length")]
    with pytest.raises(ValueError):
        k.ask("s", "t", schema=FORM)


def test_what_goes_wrong_is_said_plainly_and_without_the_key(nvidia):
    got, answers = nvidia
    for code in (401, 402, 404):
        answers.append((code, ""))
        with pytest.raises(ReelForgeError) as e:
            kimi.Kimi(KEY).ask("s", "t")
        assert KEY not in f"{e.value.message}{e.value.fix}"
    n = len(got)
    answers += [(302, "")] * 6  # sent somewhere else: the key does not follow
    with pytest.raises(ReelForgeError):
        kimi.Kimi(KEY).ask("s", "t")
    assert len(got) == n + 6


def test_answers_are_brought_into_form():
    plan = {"see": "x", "title": "A " * 60, "layout": "row", "links": [], "beats": [{"word": "one", "act": "explode", "on": "a"}] + [{"word": "one", "act": "good", "on": "a", "value": "70"}] * 6,
            "blocks": [{"id": "a", "look": "card", "icon": "no-such-icon", "parts": [{"kind": "row", "text": "Hello"}]}]}
    p = kimi.fit(plan, invent.script_schema("one two"))
    assert len(p["title"]) <= 48 and "icon" not in p["blocks"][0] and len(p["beats"]) == 6 and p["beats"][0]["value"] == 70
    assert invent.tidy(p, "one two")["blocks"]
    with pytest.raises(ValueError):
        kimi.fit({**plan, "layout": "spiral"}, invent.script_schema("one two"))


def test_the_key_is_tried_kept_and_never_shown(app, nvidia):  # noqa: F811
    got, answers = nvidia
    put = lambda **k: app.put("/api/director/brand", json=k)
    assert put(stock_key="p" * 30).json()["stock_key"]
    answers.append((401, ""))
    assert put(kimi_key=KEY).status_code == 400 and not shelf.kimi_key()
    r = put(kimi_key=KEY)
    assert r.json()["kimi_key"] is True and KEY not in r.text + app.get("/api/director").text
    assert shelf.kimi_key() == KEY and shelf.stock_key() == "p" * 30  # one key does not push out the other
    answers.append((410, ""))  # the model was taken away: that is not the fault of the key
    r = put(kimi_key="nvapi-" + "y" * 40)
    assert r.status_code == 400 and "taken this version" in r.text and shelf.kimi_key() == KEY
    assert put(kimi_key="with a space").status_code == 400
    assert put(kimi_key="").json()["kimi_key"] is False and shelf.stock_key()


def test_the_same_video_by_kimi(talk, monkeypatch):  # noqa: F811
    ran = []

    def run(o, work, open_, tell):
        ran.append((o, getattr(open_, "far", False)))
        (work / "heard").mkdir(parents=True, exist_ok=True)
        (work / "heard" / f"{len(ran)}.json").write_text("{}")
        (work / "final-wide.mp4").write_bytes(b"video")
        return {"files": {"wide": str(work / "final-wide.mp4")}, "seconds": 1, "raw": 1, "notes": [], "graphics": {"wide": []}}
    monkeypatch.setattr(make, "make", run)
    monkeypatch.setattr(videos, "thinker", lambda: (lambda: None, "Gemma"))
    first = talk.post("/api/director/videos", json={"shapes": ["wide"]}).json()["id"]
    wait(talk, "done")
    assert talk.post(f"/api/director/videos/{first}/compare").status_code == 400  # no key
    monkeypatch.setattr(shelf, "kimi_key", lambda: KEY)
    assert talk.post(f"/api/director/videos/{first}/compare").status_code == 200
    v = wait(talk, "done")
    assert v["who"] == v["ai"].lower() == "kimi" and [far for _, far in ran] == [False, True] and ran[0][0] == ran[1][0]  # the very same order
    assert (videos.root() / v["id"] / "work" / "heard" / "1.json").is_file()
    assert talk.post(f"/api/director/videos/{v['id']}/compare").status_code == 400
    assert KEY not in "".join(f.read_text(encoding="utf-8") for f in videos.root().rglob("*.json"))


def test_both_at_the_same_time(talk, monkeypatch):  # noqa: F811
    go, busy, most = {True: threading.Event(), False: threading.Event()}, [], []

    def run(o, work, open_, tell):
        far = getattr(open_, "far", False)
        work.mkdir(parents=True, exist_ok=True)
        while not go[far].is_set():
            tell(0.4, "thinking", step="plan")
            time.sleep(0.03)
        with doing.turn():  # drawing: never both at once
            busy.append(far)
            most.append(len(busy))
            time.sleep(0.2)
            busy.remove(far)
        (work / "final-wide.mp4").write_bytes(b"video")
        return {"files": {"wide": str(work / "final-wide.mp4")}, "seconds": 1, "raw": 1, "notes": [], "graphics": {"wide": []}}

    def until(f):
        for _ in range(150):
            if f(L := {v["who"]: v for v in talk.get("/api/director").json()["videos"]}):
                return L
            time.sleep(0.05)
        raise AssertionError(L)
    monkeypatch.setattr(make, "make", run)
    monkeypatch.setattr(videos, "thinker", lambda: (lambda: None, "Gemma"))
    monkeypatch.setattr(shelf, "kimi_key", lambda: KEY)
    act = lambda vid, what: talk.post(f"/api/director/videos/{vid}/{what}").status_code
    first = talk.post("/api/director/videos", json={"shapes": ["wide"]}).json()["id"]
    assert act(first, "compare") == 400  # the clips were not listened to yet
    monkeypatch.setattr(make, "listened", lambda *a: True)
    assert act(first, "compare") == 200 and act(first, "compare") == 400  # one by each
    L = until(lambda L: len(L) == 2 and all(v["state"] == "working" for v in L.values()))
    assert L["gemma"]["outside"] is None  # Kimi's connection is not held against Gemma
    assert talk.post("/api/director/videos", json={"shapes": ["wide"]}).status_code == 400
    assert talk.delete(f"/api/director/videos/{L['kimi']['id']}").status_code == 400
    act(L["kimi"]["id"], "stop")
    L = until(lambda L: L["kimi"]["state"] == "stopped")
    assert L["gemma"]["state"] == "working"  # stopping one leaves the other
    assert act(L["kimi"]["id"], "start") == 200
    go[True].set()
    go[False].set()
    until(lambda L: all(v["state"] == "done" for v in L.values()))
    assert most == [1, 1]


def test_a_slow_answer(nvidia, monkeypatch):
    got, answers = nvidia
    real, slow = kimi._open, threading.Event()

    def late(q, timeout):
        slow.wait(10)
        return real(q, timeout=timeout)
    monkeypatch.setattr(kimi, "_open", late)

    def stop(x):
        raise videos.Stopped
    t = time.time()
    with pytest.raises(videos.Stopped), doing.told(stop):  # Stop does not wait for NVIDIA
        kimi.Kimi(KEY)._post({})
    monkeypatch.setattr(doing, "now", lambda *a, **k: (_ for _ in ()).throw(videos.Stopped()) if time.time() - t > 5 else None)
    with pytest.raises(videos.Stopped):
        kimi.Kimi(KEY)._post({})
    assert time.time() - t < 9
    slow.set()

    def never(q, timeout):
        raise TimeoutError
    monkeypatch.setattr(kimi, "_open", never)
    kimi.check(KEY)  # it waits in line: the key was accepted
