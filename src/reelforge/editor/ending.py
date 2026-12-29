"""A recreated reel is done: the reel, the edit and the working files go and the room is free again. What the tool learned from it lies
elsewhere (taste, rules, training) and is not touched. The same question and the same answer as in the Editor (director/done.py)."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from ..director import done, hand, shelf
from ..errors import ReelForgeError
from ..paths import reelforge_home
from . import names


def _root(job: dict) -> Path | None:
    return Path(job["out_dir"]) if job.get("out_dir") else None


def _plan(job: dict) -> str:
    r = _root(job)
    try:
        return (r / "plan.json").read_text(encoding="utf-8").lower() if r else ""
    except OSError:
        return ""


def _parts(job: dict, jobs: list[dict]) -> dict:
    """What belongs to this reel and to no other one."""
    root = _root(job)
    rest = [j for j in jobs if j["id"] != job["id"] and j["id"] != job["options"].get("layers_job")]
    alone = root is not None and not any(_root(j) == root for j in rest)
    media = [p for p in (reelforge_home() / "capcut_media").glob(f"{root.name}-*") if p.name[len(root.name) + 1:].isdigit()] if alone else []
    others = "\n".join(_plan(j) for j in rest)
    from ..director import videos

    others += "\n".join(json.dumps(x.get("clips", []) + x.get("extra", [])).lower() for p in (videos.root().iterdir() if videos.root().is_dir() else []) if (p / "video.json").is_file() for x in [videos._load(p)])
    mine = _plan(job)
    note = lambda c: json.dumps(str(c["path"]), ensure_ascii=False)[1:-1].lower()  # noqa: E731
    clips = [c for c in shelf.CLIPS.items() if note(c) in mine and note(c) not in others]
    src = Path(job["source"])
    up = (reelforge_home() / "uploads").resolve()
    sent = src.resolve().parent if up in src.resolve().parents and src.resolve().parent != up and not any(Path(j["source"]).parent == src.parent for j in rest) else None
    name = names.kept(root) if root else ""
    capcut = {"group": [p.name for p in media], "every": {p.name: {"name": name or job.get("title") or "", "made": job.get("created") or 0} for p in media}}
    return {"root": root, "media": media, "clips": clips, "sent": sent, "name": name or job.get("title") or "My reel", "capcut": capcut}


def _film(q: dict) -> list[Path]:
    return [f for f in [q["root"] / "final.mp4"] if f.is_file()] if q["root"] else []


def plan(job: dict, jobs: list[dict]) -> dict:
    """What would go, for the question on the page."""
    q = _parts(job, jobs)
    ours = [c for c in q["clips"] if done._ours(shelf.CLIPS, c["path"])]
    mine = [c for c in q["clips"] if c not in ours and Path(c["path"]).is_file()]
    drafts, exports = done._in_capcut(q["capcut"]) if q["media"] else ([], [])
    size = lambda L: sum(done.size(Path(p)) for p in L if p)  # noqa: E731
    return {"versions": 1, "bytes": size([q["root"], q["sent"], *(c["path"] for c in ours)]), "clips": len(q["clips"]), "originals": len(mine), "drafts": sorted(p.name for p in drafts),
            "exports": sorted(f.name for f in exports), "original_bytes": size(c["path"] for c in mine), "folders": sorted({str(Path(c["path"]).parent) for c in mine}),
            "capcut_bytes": size([*drafts, *exports, *q["media"]]), "finished": bool(_film(q)), "saved": done._saved(_film(q))}


def finish(worker, job: dict, jobs: list[dict], save: bool = False, capcut: bool = False, originals: bool = False) -> dict:
    if job["status"] in ("queued", "running"):
        raise ReelForgeError("This reel is being worked on right now.", "Stop it first, or wait until it is done.")
    q = _parts(job, jobs)
    drafts, exports = done._in_capcut(q["capcut"]) if capcut and q["media"] else ([], [])
    if drafts and done.writer.capcut_running():
        raise ReelForgeError("CapCut is open.", "Close CapCut, then press the button again.")
    if save:  # when this does not work nothing at all is deleted
        for f in _film(q):
            hand.save(f, q["name"], hand.finished())
    freed = done.size(q["root"]) if q["root"] else 0
    child = job["options"].get("layers_job")
    if child and worker.store.get(child):
        worker.delete(child)
    out = Path(job["options"].get("out_root") or worker.out_root).resolve()
    if q["root"] and out in q["root"].resolve().parents and not any(p == q["root"] for p in (_root(j) for j in jobs if j["id"] != job["id"])):
        for _ in range(12):  # the page may just have let go of the film
            shutil.rmtree(q["root"], ignore_errors=True)
            if not q["root"].exists():
                break
            time.sleep(.25)
        else:
            raise ReelForgeError("The video is still open somewhere.", "Close it, then press the button again.")
        worker.store.delete(job["id"])
    else:
        freed = 0  # another project works in the same folder
        worker.store.delete(job["id"])
    for p in [q["sent"], *(q["media"] if capcut else [])]:
        if p and p.is_dir():
            n = done.size(p)
            shutil.rmtree(p, ignore_errors=True)
            freed += n - (done.size(p) if p.exists() else 0)
    left = done.to_bin([*drafts, *exports])
    if gone := [p for p in drafts if not p.exists()]:
        done.writer.forget(gone[0].parent if (gone[0].parent / "root_meta_info.json").is_file() else done.writer.capcut_drafts_root() or gone[0].parent, gone)
    if originals:
        left += done.to_bin([Path(c["path"]) for c in q["clips"] if not done._ours(shelf.CLIPS, c["path"]) and Path(c["path"]).is_file()])
    for c in q["clips"]:
        ours, n = done._ours(shelf.CLIPS, c["path"]), done.size(Path(c["path"]))
        shelf.CLIPS.remove(c["id"])
        freed += n if ours and not Path(c["path"]).exists() else 0
    return {"freed": freed, "left": left}
