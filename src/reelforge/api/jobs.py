"""Job store (SQLite) and the single background worker. No pipeline logic lives here, it calls pipeline.*"""

from __future__ import annotations

import json
import logging
import queue
import shutil
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from ..editor import remake, wishes
from ..errors import Cancelled, ReelForgeError
from ..pipeline import STAGE_LABELS, STAGES, RunOptions, options_dict, run_pipeline

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, created REAL NOT NULL, started REAL, finished REAL, status TEXT NOT NULL,
  source TEXT NOT NULL, options TEXT NOT NULL, reel_id TEXT, out_dir TEXT, title TEXT, duration REAL,
  device TEXT, error TEXT, stages TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS logs (
  job_id TEXT NOT NULL, seq INTEGER NOT NULL, ts REAL NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL,
  PRIMARY KEY (job_id, seq)
);
"""


def blank_stages(opts: dict[str, Any]) -> dict[str, Any]:
    names = remake.PHASES[opts.get("phase", "study")] if opts.get("kind") == "remake" else STAGES
    return {s: {"status": "pending", "seconds": 0, "summary": "", "confidence": None} for s in names}


class JobStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row
        return c

    def create(self, source: str, opts: dict[str, Any]) -> str:
        jid = uuid.uuid4().hex[:12]
        stages = blank_stages(opts)
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO jobs (id, created, status, source, options, stages) VALUES (?,?,?,?,?,?)",
                      (jid, time.time(), "queued", source, json.dumps(opts), json.dumps(stages)))
        return jid

    def update(self, jid: str, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = [json.dumps(v) if k in ("error", "stages", "options") and v is not None else v for k, v in fields.items()]
        with self._lock, self._conn() as c:
            c.execute(f"UPDATE jobs SET {cols} WHERE id = ?", (*vals, jid))

    def set_option(self, jid: str, **change: Any) -> None:
        with self._lock, self._conn() as c:
            row = c.execute("SELECT options FROM jobs WHERE id = ?", (jid,)).fetchone()
            if row is not None:
                c.execute("UPDATE jobs SET options = ? WHERE id = ?", (json.dumps({**json.loads(row["options"]), **change}), jid))

    def update_stage(self, jid: str, stage: str, **data: Any) -> None:
        with self._lock, self._conn() as c:
            row = c.execute("SELECT stages FROM jobs WHERE id = ?", (jid,)).fetchone()
            if row is None:
                return
            stages = json.loads(row["stages"])
            stages.setdefault(stage, {}).update(data)
            c.execute("UPDATE jobs SET stages = ? WHERE id = ?", (json.dumps(stages), jid))

    def get(self, jid: str) -> Optional[dict[str, Any]]:
        with self._conn() as c:
            row = c.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone()
        return _row(row) if row else None

    def list(self) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM jobs ORDER BY created DESC").fetchall()
        return [_row(r) for r in rows]

    def delete(self, jid: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM logs WHERE job_id = ?", (jid,))
            c.execute("DELETE FROM jobs WHERE id = ?", (jid,))

    def add_log(self, jid: str, level: str, message: str) -> None:
        with self._lock, self._conn() as c:
            seq = c.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM logs WHERE job_id = ?", (jid,)).fetchone()[0]
            c.execute("INSERT INTO logs VALUES (?,?,?,?,?)", (jid, seq, time.time(), level, message))

    def logs_after(self, jid: str, seq: int) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute("SELECT seq, ts, level, message FROM logs WHERE job_id = ? AND seq > ? ORDER BY seq",
                             (jid, seq)).fetchall()
        return [dict(r) for r in rows]

    def recover(self) -> list[str]:
        """After a restart: edits carry on, other running jobs are marked interrupted; queued jobs are returned for re-queueing."""
        with self._lock, self._conn() as c:
            for row in c.execute("SELECT id, options FROM jobs WHERE status = 'running'").fetchall():
                o = json.loads(row["options"])
                if o.get("kind") == "remake" and o.get("resumed", 0) < 3:
                    o["resumed"] = o.get("resumed", 0) + 1
                    c.execute("UPDATE jobs SET status = 'queued', options = ?, stages = ? WHERE id = ?",
                              (json.dumps(o), json.dumps(blank_stages(o)), row["id"]))
            c.execute("UPDATE jobs SET status = 'failed', finished = ?, error = ? WHERE status = 'running'",
                      (time.time(), json.dumps({"code": "interrupted", "message": "Reel Recreator stopped while this job "
                                                "was running.", "fix": "Start the job again from New job."})))
            rows = c.execute("SELECT id FROM jobs WHERE status = 'queued' ORDER BY created").fetchall()
        return [r["id"] for r in rows]


def _row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    for k in ("options", "stages", "error"):
        if d.get(k):
            d[k] = json.loads(d[k])
    return d


class _JobLogHandler(logging.Handler):
    """Copies log records emitted on the worker thread into the job's log table."""

    def __init__(self, store: JobStore, jid: str, thread_id: int) -> None:
        super().__init__(logging.INFO)
        self.store, self.jid, self.thread_id = store, jid, thread_id
        self.setFormatter(logging.Formatter("%(name)s: %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread != self.thread_id:
            return
        try:
            self.store.add_log(self.jid, record.levelname, self.format(record))
        except Exception:  # pragma: no cover
            pass


class Worker:
    """One job at a time, in a daemon thread."""

    def __init__(self, store: JobStore, out_root: Path) -> None:
        self.store = store
        self.out_root = out_root
        self.q: "queue.Queue[str]" = queue.Queue()
        self.cancels: dict[str, threading.Event] = {}
        self.progress: dict[str, dict[str, dict[str, Any]]] = {}
        self.current: Optional[str] = None
        self.thread = threading.Thread(target=self._loop, name="reelforge-worker", daemon=True)

    def start(self) -> None:
        for jid in self.store.recover():
            self.q.put(jid)
        self.thread.start()

    def submit(self, source: str, opts: RunOptions, parent: str = "") -> str:
        d = {**options_dict(opts), "parent": parent}
        jid = self.store.create(source, d)
        self.q.put(jid)
        return jid

    def submit_remake(self, opts: "remake.RemakeOptions") -> str:
        jid = self.store.create(opts.source, remake.options_dict(opts))
        self.q.put(jid)
        return jid

    def again(self, jid: str, **change: Any) -> None:
        """Run the next phase of a remake (see remake.PHASES)."""
        job = self.store.get(jid)
        if job["status"] in ("queued", "running"):
            raise ReelForgeError("It is still working on this reel.", "Wait until it is done.")
        o = {**job["options"], "resumed": 0, **change}
        self.store.update(jid, status="queued", options=o, stages=blank_stages(o), error=None, started=None, finished=None)
        self.q.put(jid)

    def free(self) -> None:
        """Called when nothing is left to do. Set from outside, like hold."""

    def hold(self) -> bool:
        """Must it wait for something else? The app replaces this."""
        return False

    def busy(self) -> bool:
        """Is the user's work running or waiting?"""
        return self.current is not None or not self.q.empty()

    def cancel(self, jid: str) -> bool:
        job = self.store.get(jid)
        if job is None:
            return False
        if job["status"] == "queued":
            self.store.update(jid, status="cancelled", finished=time.time())
            return True
        ev = self.cancels.get(jid)
        if ev is not None:
            ev.set()
            return True
        return False

    def _loop(self) -> None:
        while True:
            jid = self.q.get()
            job = self.store.get(jid)
            while self.hold():  # the graphics card has room for one of them
                time.sleep(2)
            job = self.store.get(jid)
            if job is None or job["status"] != "queued":
                continue
            self._run(job)

    def _run(self, job: dict[str, Any]) -> None:
        jid = job["id"]
        o = job["options"]
        if o.get("kind") == "remake":
            go, opts = remake.run, remake.RemakeOptions(
                source=o["source"], out_root=Path(o.get("out_root") or self.out_root), clips=o.get("clips") or [],
                effects=o.get("effects"), captions=o.get("captions"), sound=o.get("sound") or "", name=o.get("name", ""),
                phase=o.get("phase", "study"), assign=o.get("assign") or {}, slots=o.get("slots"))
        else:
            go, opts = run_pipeline, RunOptions(
                source=o["source"], out_root=Path(o.get("out_root") or self.out_root), mode=o["mode"], inpaint=o.get("inpaint"),
                text_layers=o.get("text_layers", True), motion=o.get("motion"), apply_motion=o.get("apply_motion", False))
        cancel = threading.Event()
        self.cancels[jid] = cancel
        self.current = jid
        self.progress[jid] = {}
        handler = _JobLogHandler(self.store, jid, threading.get_ident())
        logging.getLogger().addHandler(handler)
        self.store.update(jid, status="running", started=time.time())

        def on_event(ev: dict[str, Any]) -> None:
            t = ev.get("type")
            if t == "job":
                self.store.update(jid, reel_id=ev["reel_id"], out_dir=ev["out_dir"], device=ev.get("device"))
            elif t == "stage":
                data = {k: ev[k] for k in ("status", "seconds", "summary", "confidence", "error") if k in ev}
                if ev["status"] == "running":
                    data["started"] = time.time()
                self.store.update_stage(jid, ev["stage"], **data)
            elif t == "progress":
                self.progress[jid][ev["stage"]] = {"progress": ev["progress"], "message": ev.get("message", "")}

        try:
            res = go(opts, on_event=on_event, cancel=cancel)
            dur = res.report.get("probe", {}).get("duration")
            title = res.report.get("meta", {}).get("title") or Path(o["source"]).stem
            failed = [s["name"] for s in res.report["stages"] if s["status"] == "failed"]
            self.store.update(jid, status="done", finished=time.time(), duration=dur, title=title[:200],
                              error={"code": "partial", "message": f"Finished with failed stages: {', '.join(failed)}",
                                     "fix": "Open the report for details; the timeline uses fallbacks."}
                              if failed else None)
        except Cancelled:
            self.store.update(jid, status="cancelled", finished=time.time())
            log.info("job %s cancelled", jid)
        except ReelForgeError as exc:
            self.store.update(jid, status="failed", finished=time.time(), error=exc.to_dict())
        except Exception as exc:  # pragma: no cover
            log.exception("job %s crashed", jid)
            self.store.update(jid, status="failed", finished=time.time(),
                              error={"code": "crash", "message": f"{type(exc).__name__}: {exc}",
                                     "fix": "See the log panel; please report this."})
        finally:
            logging.getLogger().removeHandler(handler)
            self.cancels.pop(jid, None)
            self.current = None
        self.after(jid)
        if not self.busy():  # what was asked of the Editor meanwhile
            self.free()

    def after(self, jid: str) -> None:
        """What the user asked for while the edit was being made is done now."""
        job = self.store.get(jid)
        if job and job["status"] == "done" and job["options"].get("kind") == "remake" and job.get("out_dir"):
            root = Path(job["out_dir"])
            if (root / "plan.json").is_file() and wishes.waiting(root):
                self.again(jid, phase="ask")

    def delete(self, jid: str) -> bool:
        job = self.store.get(jid)
        if job is None:
            return False
        if job["status"] in ("running",):
            raise ReelForgeError("Job is still running.", "Cancel it first, then delete.")
        out = job.get("out_dir")
        if out:
            p = Path(out).resolve()
            root = Path(job["options"].get("out_root") or self.out_root).resolve()
            if root in p.parents and p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
        self.store.delete(jid)
        return True


def stage_labels() -> list[dict[str, str]]:
    return [{"key": s, "label": STAGE_LABELS[s]} for s in STAGES]
