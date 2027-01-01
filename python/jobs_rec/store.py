"""Owner-bound SQLite state. Every checkpoint and its evidence commit together."""

import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from model import digest, dump, project, require
from snapshot import now, validate


def uid():
    return uuid.uuid4().hex


SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,kind TEXT NOT NULL,data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, input TEXT NOT NULL, state TEXT NOT NULL, checkpoint INTEGER DEFAULT 0,
    fence INTEGER, heartbeat REAL, expires REAL, batch TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS controls(seq INTEGER PRIMARY KEY, request TEXT UNIQUE, run TEXT NOT NULL, action TEXT NOT NULL, ack TEXT);
CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY,at TEXT NOT NULL,run TEXT,action TEXT NOT NULL,detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY,body TEXT NOT NULL,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS advice(id TEXT PRIMARY KEY,body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS corrections(seq INTEGER PRIMARY KEY,id TEXT UNIQUE,payload TEXT NOT NULL);
"""


def connect(filename, owner):
    require(isinstance(owner, str) and owner.strip(), "Owner binding required")
    path = Path(filename).resolve()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=8, isolation_level=None)
    db.row_factory = sqlite3.Row
    if db.execute("PRAGMA user_version").fetchone()[0] == 1:
        require(setting(db, "owner") == owner, "Owner mismatch")
        return db
    # Concurrent first readers can collide while SQLite converts an empty file to WAL.
    until = time.monotonic() + 8
    while True:
        try:
            db.execute("PRAGMA journal_mode=WAL")
            break
        except sqlite3.OperationalError as error:
            if (
                error.sqlite_errorcode
                not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
                or time.monotonic() >= until
            ):
                raise
            time.sleep(0.025)
    db.execute("PRAGMA synchronous=FULL")
    db.executescript(SCHEMA)
    with tx(db):
        db.execute("INSERT OR IGNORE INTO settings VALUES('owner',?)", (owner,))
        require(setting(db, "owner") == owner, "Owner mismatch")
        for t in ("events", "audit", "batches", "corrections", "advice"):
            for op in ("UPDATE", "DELETE"):
                db.execute(
                    f"CREATE TRIGGER IF NOT EXISTS immutable_{t}_{op} BEFORE {op} ON {t} BEGIN SELECT RAISE(ABORT,'Immutable history'); END"
                )
        db.execute("PRAGMA user_version=1")
    return db


@contextmanager
def tx(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        db.rollback()
        raise
    else:
        db.commit()


def setting(db, key):
    r = db.execute("SELECT v FROM settings WHERE k=?", (key,)).fetchone()
    return r[0] if r else None


def put(db, k, v):
    db.execute(
        "INSERT INTO settings VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v WHERE settings.v!=excluded.v",
        (k, v),
    )


def audit(db, run, action, detail):
    db.execute(
        "INSERT INTO audit(at,run,action,detail) VALUES(?,?,?,?)",
        (now(), run, action, dump(detail)),
    )


def live(row):
    t = time.time()
    return (
        row["heartbeat"] is not None
        and row["expires"] is not None
        and row["heartbeat"] <= t < row["expires"]
        and t - row["heartbeat"] <= 600
    )


def row_for(db, rid):
    r = db.execute(
        "SELECT id,state,checkpoint,heartbeat,expires,fence,batch,created FROM runs WHERE id=?",
        (rid,),
    ).fetchone()
    require(r is not None, "Unknown run")
    return dict(r)


def status(db, rid):
    r = row_for(db, rid)
    if r["state"] in ("Running", "Paused", "Cancelling") and not live(r):
        r["state"] = "Unknown"
    r["receipts"] = [
        dict(x)
        for x in db.execute(
            "SELECT request,action,ack FROM controls WHERE run=? ORDER BY seq DESC LIMIT 10",
            (rid,),
        )
    ]
    r["errors"] = [
        json.loads(x[0])
        for x in db.execute(
            "SELECT detail FROM audit WHERE run=? AND action='failed'", (rid,)
        )
    ]
    r.update(
        engine="codex",
        mode="read-only",
        publish="staged" if r["batch"] else None,
        pending=[
            dict(x)
            for x in db.execute(
                "SELECT request,action FROM controls WHERE run=? AND ack IS NULL ORDER BY seq",
                (rid,),
            )
        ],
    )
    return r


def admit(db, snap, request):
    with tx(db):
        existing = db.execute(
            "SELECT run,action FROM controls WHERE request=?", (request,)
        ).fetchone()
        if existing:
            require(existing["action"] == "start", "Operation key conflict")
            return existing["run"]
        require(
            not db.execute(
                "SELECT 1 FROM runs WHERE state='Ready' OR (state IN ('Running','Paused','Cancelling') AND expires>?)",
                (time.time(),),
            ).fetchone(),
            "Worker already admitted",
        )
        rid = uid()
        db.execute(
            "INSERT INTO runs(id,input,state,created) VALUES(?,?,'Ready',?)",
            (rid, dump(snap), now()),
        )
        db.execute(
            "INSERT INTO controls(request,run,action) VALUES(?,?,'start')",
            (request, rid),
        )
        audit(db, rid, "requested", {"action": "start", "request": request})
        return rid


def control(db, rid, cmd, request):
    if cmd == "status":
        return status(db, rid)
    with tx(db):
        existing = db.execute(
            "SELECT * FROM controls WHERE request=?", (request,)
        ).fetchone()
        if existing:
            require(
                (existing["run"], existing["action"]) == (rid, cmd),
                "Operation key conflict",
            )
            return dict(existing)
        r = row_for(db, rid)
        require(
            r["state"] in ("Running", "Ready", "Paused", "Cancelling"),
            "Run is terminal",
        )
        db.execute(
            "INSERT INTO controls(request,run,action) VALUES(?,?,?)",
            (request, rid, cmd),
        )
        audit(db, rid, "requested", {"action": cmd, "request": request})
    return {"run": rid, "action": cmd, "request": request, "ack": None}


def acquire(db, rid, ttl):
    with tx(db):
        r = row_for(db, rid)
        require(
            r["state"] in ("Ready", "Running", "Paused", "Cancelling") and not live(r),
            "Run unavailable or lease held",
        )
        require(
            not db.execute(
                "SELECT 1 FROM runs WHERE id!=? AND state IN ('Ready','Running','Paused','Cancelling') AND (state='Ready' OR expires>?)",
                (rid, time.time()),
            ).fetchone(),
            "Lease held by another worker",
        )
        fence = int(setting(db, "fence") or 0) + 1
        put(db, "fence", str(fence))
        db.execute(
            "UPDATE runs SET state=?,fence=?,heartbeat=?,expires=? WHERE id=?",
            (
                "Paused" if r["state"] == "Paused" else "Running",
                fence,
                time.time(),
                time.time() + ttl,
                rid,
            ),
        )
        audit(
            db, rid, "lease acquired", {"fence": fence, "checkpoint": r["checkpoint"]}
        )
    return fence


def build_batch(db, snap, reviews, *, include_history=True):
    history = {}
    for r in (
        db.execute("SELECT id,kind,data FROM events WHERE kind!='coverage'")
        if include_history
        else ()
    ):
        d = json.loads(r["data"])
        if snap["since"] <= d["at"][:10] <= snap["until"]:
            history[r["id"]] = {"id": r["id"], "kind": r["kind"], "data": d}
    for e in snap["events"]:
        history[e["id"]] = e
    events = sorted(history.values(), key=lambda e: (e["data"].get("at", ""), e["id"]))
    changes = [
        json.loads(r[0])
        for r in db.execute("SELECT payload FROM corrections ORDER BY seq")
    ]
    view = project(events, snap["since"], snap["until"], changes)
    if include_history:
        by_scope = {(c["account"], c["scope"]): c for c in view["coverage"]}
        for row in db.execute("SELECT data FROM events WHERE kind='coverage'"):
            old = json.loads(row[0])
            c = by_scope.get((old["account"], old["scope"]))
            if not c or (old["since"], old["until"]) != (c["since"], c["until"]):
                continue
            c["last_success"] = max(
                filter(None, (c["last_success"], old["last_success"])), default=None
            )
            c["throttle"] = sorted(set(c["throttle"]) | set(old["throttle"]))
    view["evidence_ids"] = [e["id"] for e in events]
    view["reviews"] = reviews
    view["owner"] = snap["owner"]
    return view


def stage(db, view):
    bid = digest(view)
    db.execute("INSERT OR IGNORE INTO batches VALUES(?,?,?)", (bid, dump(view), now()))
    require(read_batch(db, bid) == view, "Outbox readback mismatch")
    put(db, "latest", bid)
    return bid


def visible(db):
    base = setting(db, "verified_shadow") or setting(db, "latest")
    if base and base == setting(db, "review_base"):
        return setting(db, "review_revision") or base
    return base


def read_batch(db, bid):
    r = db.execute("SELECT body FROM batches WHERE id=?", (bid,)).fetchone()
    require(r is not None, "Unknown batch")
    v = json.loads(r[0])
    require(
        digest(v) == bid and v["owner"] == setting(db, "owner"), "Readback mismatch"
    )
    return v


@contextmanager
def heartbeat(db, rid, fence, ttl):
    # A model call is one in-flight unit. Renew its lease while the worker drains it.
    filename = db.execute("PRAGMA database_list").fetchone()["file"]
    stop = threading.Event()

    def renew():
        conn = sqlite3.connect(filename, timeout=5, isolation_level=None)
        try:
            while not stop.wait(min(ttl / 4, 3)):
                ts = time.time()
                changed = conn.execute(
                    "UPDATE runs SET heartbeat=?,expires=? WHERE id=? AND fence=? AND expires>? AND state='Running'",
                    (ts, ts + ttl, rid, fence, ts),
                ).rowcount
                if not changed:
                    return
        finally:
            conn.close()

    thread = threading.Thread(target=renew, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def supervise(db, rid, ttl, interval, classify):
    fence = acquire(db, rid, ttl)
    try:
        return owned_loop(db, rid, fence, ttl, interval, classify)
    except Exception:
        with tx(db):
            if (
                row_for(db, rid)["fence"] == fence
                and int(setting(db, "fence")) == fence
            ):
                db.execute(
                    "UPDATE runs SET state='Failed',expires=NULL WHERE id=?", (rid,)
                )
                audit(
                    db,
                    rid,
                    "failed",
                    {
                        "error": "Unable to verify next unit",
                        "checkpoint": row_for(db, rid)["checkpoint"],
                    },
                )
        raise


def owned_loop(db, rid, fence, ttl, interval, classify):
    snap = json.loads(
        db.execute("SELECT input FROM runs WHERE id=?", (rid,)).fetchone()[0]
    )
    validate(snap, setting(db, "owner"))
    aid = digest([snap["hash"], os.environ.get("JOBS_CODEX_MODEL", "gpt-6.2-astra"), 1])
    cached = db.execute("SELECT body FROM advice WHERE id=?", (aid,)).fetchone()
    reviews = json.loads(cached[0]) if cached else None
    while True:
        classify_unit = False
        with tx(db):
            r = row_for(db, rid)
            require(
                r["fence"] == fence and int(setting(db, "fence")) == fence and live(r),
                "Lease lost",
            )
            state = r["state"]
            for c in db.execute(
                "SELECT * FROM controls WHERE run=? AND ack IS NULL ORDER BY seq",
                (rid,),
            ).fetchall():
                action = c["action"]
                if state != "Cancelling":
                    state = {
                        "pause": "Paused",
                        "resume": "Running",
                        "cancel": "Cancelling",
                        "start": state,
                    }[action]
                db.execute("UPDATE controls SET ack=? WHERE seq=?", (now(), c["seq"]))
                audit(
                    db,
                    rid,
                    "acknowledged",
                    {
                        "action": action,
                        "request": c["request"],
                        "checkpoint": r["checkpoint"],
                    },
                )
            pos = r["checkpoint"]
            bid = None
            if state == "Cancelling":
                state = "Ended"
                audit(db, rid, "cancelled", {"checkpoint": pos})
            elif state == "Running" and pos < len(snap["events"]):
                e = snap["events"][pos]
                db.execute(
                    "INSERT OR IGNORE INTO events VALUES(?,?,?)",
                    (e["id"], e["kind"], dump(e["data"])),
                )
                pos += 1
            elif state == "Running" and reviews is None:
                classify_unit = True
            elif state == "Running":
                db.execute(
                    "INSERT OR IGNORE INTO advice VALUES(?,?)", (aid, dump(reviews))
                )
                view = build_batch(db, snap, reviews)
                view["runs"] = [
                    status(db, x[0])
                    for x in db.execute("SELECT id FROM runs ORDER BY rowid DESC")
                ]
                this = next(x for x in view["runs"] if x["id"] == rid)
                this.update(
                    state="Completed",
                    expires=None,
                    publish="staged",
                    checkpoint=pos,
                    pending=[],
                    output_counts={
                        k: len(view[k])
                        for k in ("opportunities", "communications", "coverage")
                    },
                )
                bid = stage(db, view)
                state = "Completed"
                audit(db, rid, "staged", {"batch": bid, "verified_units": pos})
            done = state in ("Ended", "Completed")
            db.execute(
                "UPDATE runs SET state=?,checkpoint=?,heartbeat=?,expires=?,batch=? WHERE id=? AND fence=?",
                (
                    state,
                    pos,
                    time.time(),
                    None if done else time.time() + ttl,
                    bid,
                    rid,
                    fence,
                ),
            )
        if done:
            return status(db, rid)
        if classify_unit:
            with heartbeat(db, rid, fence, ttl):
                reviews = classify(
                    project(snap["events"], snap["since"], snap["until"])
                )
        if interval or state == "Paused":
            time.sleep(max(interval, 0.05 if state == "Paused" else 0))


def publish(db, bid, shadow):
    body = read_batch(db, bid)
    with tx(db):
        prev = setting(db, "verified_shadow")
        baseline = read_batch(db, prev) if prev else {}

        def rows(v):
            return {
                (group, x.get("id") or (x["account"], x["scope"])): digest(x)
                for group in ("opportunities", "communications", "coverage", "runs")
                for x in v.get(group, [])
            }

        old, new = rows(baseline), rows(body)
        changes = {
            "changed": sum(old.get(k) != v for k, v in new.items()),
            "unchanged": sum(old.get(k) == v for k, v in new.items()),
            "removed": len(old.keys() - new.keys()),
        }
        health = "Publish transport unavailable"
        readback = "outbox"
        if shadow:
            try:
                require(
                    bid == setting(db, "latest")
                    or (bid == setting(db, "review_revision") and bid == visible(db)),
                    "Superseded batch",
                )
                # Independent local destination. Both new and unchanged rows must read back byte-for-byte.
                folder = Path(shadow).resolve()
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                require(
                    folder.stat().st_mode & 0o077 == 0,
                    "Shadow directory must be owner private",
                )
                require(
                    not folder.is_relative_to(
                        Path(__file__).resolve().parents[2] / "dist"
                    ),
                    "Private destination required",
                )
                target = folder / (bid + ".json")
                content = dump(body).encode()
                require(not target.is_symlink(), "Private destination required")
                if not target.exists():
                    import tempfile

                    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as h:
                        tmp = Path(h.name)
                        try:
                            h.write(content)
                            h.flush()
                            os.fsync(h.fileno())
                            os.link(tmp, target)
                        finally:
                            tmp.unlink(missing_ok=True)
                require(target.read_bytes() == content, "Uncertain shadow readback")
                put(db, "verified_shadow", bid)
                readback = "shadow verified"
            except (OSError, ValueError):
                readback = "shadow unconfirmed"
        receipt = {
            "batch": bid,
            "publish": "staged",
            "writer_health": health,
            "readback": readback,
            **changes,
        }
        if setting(db, "publish_receipt") != dump(receipt):
            audit(db, None, "publish", receipt)
            put(db, "publish_receipt", dump(receipt))
        return receipt
