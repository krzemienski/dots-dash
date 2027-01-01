import argparse
import json
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import schedule
import store
from assist import suggest
from model import ContractError, REASONS, choice, digest, dump, require, project, token
from snapshot import desktop, make, now, validate
from sources import collect, observe


def args():
    p = argparse.ArgumentParser(prog="jobs-rec")
    commands = p.add_subparsers(dest="cmd", required=True)
    s = commands.add_parser("snapshot")
    for a in ("since", "until"):
        s.add_argument("--" + a, required=True)
    for a in (
        "source",
        "output",
        "google-config",
        "metadata",
        "linkedin-config",
        "provider-pages",
    ):
        s.add_argument("--" + a, type=Path)
    s.add_argument(
        "--desktop",
        type=Path,
        default=Path(os.environ.get("JOBS_DESKTOP", Path.home() / "Desktop/jobs")),
    )
    r = commands.add_parser("reconcile")
    r.add_argument("--input", required=True, type=Path)
    r.add_argument("--mode", choices=["dry-run"], required=True)
    r.add_argument("--advice-output", type=Path)
    s = commands.add_parser("supervise")
    s.add_argument("--job", choices=["jobs-reconcile"], required=True)
    s.add_argument("--mode", choices=["read-only"], required=True)
    s.add_argument("--input", type=Path)
    s.add_argument("--run")
    s.add_argument(
        "--interval", type=float, default=os.environ.get("JOBS_UNIT_INTERVAL", "0.01")
    )
    s.add_argument("--ttl", type=float, default=30)
    c = commands.add_parser("control")
    c.add_argument("action", choices=["status", "pause", "resume", "cancel"])
    c.add_argument("--run", required=True)
    c.add_argument("--request")
    w = commands.add_parser("publish")
    w.add_argument("--batch", required=True)
    w.add_argument("--verify-readback", required=True, action="store_true")
    w.add_argument("--shadow-directory")
    e = commands.add_parser("evidence")
    e.add_argument("--id", required=True)
    commands.add_parser("view")
    commands.add_parser("audit")
    commands.add_parser("review")
    commands.add_parser("admit")
    return p.parse_args()


def read(path):
    return json.loads(Path(path).read_bytes())


def private_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write((dump(data) + "\n").encode())
            f.flush()
            os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def reviews(v):
    binary = os.environ.get("JOBS_CODEX", str(Path.home() / ".bun/bin/codex"))
    return suggest(v, binary, os.environ.get("JOBS_CODEX_MODEL", "gpt-6.2-astra"))


def display(db):
    bid = store.visible(db)
    v = store.read_batch(db, bid) if bid else None
    if v:
        last = db.execute("SELECT created FROM batches WHERE id=?", (bid,)).fetchone()[
            0
        ]
        # Missing legacy detailed scopes and age are presentation state, never
        # new evidence or part of a deterministic replay.
        from datetime import datetime, timezone
        from model import LINKEDIN_DETAIL_SCOPES, coverage

        seen = {(c["account"], c["scope"]) for c in v["coverage"]}
        for scope in LINKEDIN_DETAIL_SCOPES:
            if ("LinkedIn", scope) not in seen:
                v["coverage"].append(
                    coverage("LinkedIn", scope, v["since"], v["until"])["data"]
                )
        v["coverage"].sort(key=lambda c: (c["account"], c["scope"]))
        for c in v["coverage"]:
            if (
                c["status"] == "Covered"
                and (
                    datetime.now(timezone.utc)
                    - datetime.fromisoformat(c["last_success"].replace("Z", "+00:00"))
                ).total_seconds()
                > 86400
            ):
                c["status"] = "Stale"
        # The stored cohort is historical. Do not display its rate as current
        # when any source has become stale or was never covered.
        if not v["coverage"] or any(c["status"] != "Covered" for c in v["coverage"]):
            v["metrics"]["advanced_percent"] = None
    else:
        last = None
    runs = [
        store.status(db, r[0])
        for r in db.execute("SELECT id FROM runs ORDER BY rowid DESC LIMIT 20")
    ]
    return {
        "view": v,
        "batch": bid,
        "last_reconciled": last,
        "runs": runs,
        "claude": observe(
            os.environ.get(
                "JOBS_CLAUDE_DIR",
                str(Path.home() / ".claude/projects/-Users-nick-Desktop-jobs"),
            )
        ),
        "publish": "staged",
        "writer_health": "Publish transport unavailable",
        "schedule": schedule.status(),
    }


def review(db, p):
    require(
        set(p) == {"operation", "target", "kind", "value", "reason", "batch", "preview"}
        and type(p["preview"]) is bool,
        "Invalid review fields",
    )
    token(p["operation"])
    token(p["target"])
    why = p["reason"].strip()
    from model import SECRET

    require(
        3 <= len(why) <= 240
        and not SECRET.search(why)
        and all(ord(c) >= 32 for c in why),
        "A brief correction reason is required",
    )
    with store.tx(db):
        previous = db.execute(
            "SELECT payload FROM corrections WHERE id=?", (p["operation"],)
        ).fetchone()
        if previous:
            c = json.loads(previous[0])
            require(
                all(
                    p[k] == c[k] for k in ("target", "kind", "value", "reason", "batch")
                ),
                "Conflicting operation key",
            )
            return {"saved": True, "entry": c}
        bid = store.visible(db)
        require(bid and p["batch"] == bid, "Review baseline changed")
        view = store.read_batch(db, bid)
        kind = choice(p["kind"], ["state", "match", "split"])
        roles = {o["id"] for o in view["opportunities"]}
        comms = {c["id"] for c in view["communications"]}
        if kind == "state":
            require(
                p["target"] in roles and p["value"] in ["paused", "waiting", *REASONS],
                "Invalid correction",
            )
        else:
            require(
                p["target"] in comms
                and (p["value"] in roles if kind == "match" else p["value"] is None),
                "Invalid match",
            )
        c = {k: p[k] for k in ("target", "kind", "value", "reason", "batch")}
        preview_key = "preview:" + p["operation"]
        if p["preview"]:
            store.put(db, preview_key, digest(c))
            return {"preview": c}
        require(
            store.setting(db, preview_key) == digest(c),
            "Preview this correction before saving",
        )
        c.update(id=p["operation"], at=now())
        db.execute(
            "INSERT INTO corrections(id,payload) VALUES(?,?)", (c["id"], dump(c))
        )
        store.audit(db, None, "owner correction", c)
        # Apply the correction to a new immutable edition, based on the same snapshot range.
        wanted = set(view["evidence_ids"])
        records = [
            {"id": r["id"], "kind": r["kind"], "data": json.loads(r["data"])}
            for r in db.execute("SELECT * FROM events")
            if r["id"] in wanted
        ]
        require(len(records) == len(wanted), "Missing baseline evidence")
        snap = {
            "events": records,
            "owner": view["owner"],
            "since": view["since"],
            "until": view["until"],
        }
        updated = store.build_batch(db, snap, view["reviews"], include_history=False)
        updated["coverage"] = view["coverage"]
        updated["runs"] = view.get("runs", [])
        new = digest(updated)
        db.execute(
            "INSERT OR IGNORE INTO batches VALUES(?,?,?)", (new, dump(updated), now())
        )
        require(store.read_batch(db, new) == updated, "Correction readback failed")
        store.put(
            db,
            "review_base",
            store.setting(db, "verified_shadow") or store.setting(db, "latest"),
        )
        store.put(db, "review_revision", new)
        return {"saved": True, "entry": c, "batch": new}


def assemble_snapshot(
    root,
    since,
    until,
    owner,
    *,
    source=None,
    metadata=None,
    linkedin_config=None,
    provider_pages=None,
    google_config=None,
):
    """Use the same source assembly for manual and scheduled snapshots."""
    raw = read(source) if source else desktop(root.resolve(), since, until)
    if metadata:
        meta = read(metadata)
        require(
            meta.get("version") == 1
            and meta.get("owner") == owner
            and (meta.get("since"), meta.get("until")) == (since, until),
            "Metadata owner or range mismatch",
        )
        from model import SCOPES

        accounts = set(SCOPES) - {"Desktop Jobs"}
        require(
            not meta.get("opportunities")
            and isinstance(meta["bindings"], dict)
            and set(meta["bindings"]) <= accounts
            and isinstance(meta["communications"], list)
            and isinstance(meta["coverage"], list)
            and all(r["account"] in accounts for r in meta["coverage"])
            and all(r["account"] in accounts for r in meta["communications"]),
            "Invalid metadata sources",
        )
        # Do not let a second collector silently replace an account binding.
        scopes = {(r["account"], r["scope"]) for r in raw["coverage"]}
        imported_scopes = {(r["account"], r["scope"]) for r in meta["coverage"]}
        require(not scopes & imported_scopes, "Overlapping metadata scope")
        for account, binding in meta["bindings"].items():
            require(
                account not in raw["bindings"] or raw["bindings"][account] == binding,
                "Conflicting metadata account binding",
            )
        raw["bindings"].update(meta["bindings"])
        raw["communications"].extend(meta["communications"])
        raw["coverage"].extend(meta["coverage"])
    if linkedin_config:
        from linkedin import collect_visible

        require(
            not any(r["account"] == "LinkedIn" for r in raw["coverage"]),
            "Overlapping LinkedIn collectors",
        )
        collect_visible(raw, read(linkedin_config))
    for config_path, recorded in ((provider_pages, True), (google_config, False)):
        if not config_path:
            continue
        config = read(config_path)
        if recorded:
            require(
                config["since"] == since and config["until"] == until,
                "Provider recording range mismatch",
            )
            accounts, archive = config["accounts"], config["responses"]
        else:
            accounts, archive = config, None
        require(
            not set(accounts) & {r["account"] for r in raw["coverage"]}
            and not set(accounts) & set(raw["bindings"]),
            "Overlapping Google collectors",
        )
        collect(raw, accounts, since, until, archive)
    return validate(make(raw, since, until, owner), owner)


def execute(a):
    owner = (
        os.environ.get("JOBS_OWNER_ID")
        or os.environ.get("DASHBOARD_OWNER_ID")
        or "local-shadow"
    )
    if a.cmd == "snapshot":
        s = assemble_snapshot(
            a.desktop,
            a.since,
            a.until,
            owner,
            source=a.source,
            metadata=a.metadata,
            linkedin_config=a.linkedin_config,
            provider_pages=a.provider_pages,
            google_config=a.google_config,
        )
        if a.output:
            private_write(a.output, s)
            return {
                "snapshot": str(a.output),
                "events": len(s["events"]),
                "hash": s["hash"],
            }
        return s
    if a.cmd == "reconcile":
        s = validate(read(a.input), owner)
        v = project(s["events"], s["since"], s["until"])
        proposals = reviews(v)
        if a.advice_output:
            private_write(a.advice_output, proposals)
        v["reviews"] = [
            {"communication": r["communication"], "state": "Needs review"}
            for r in proposals
        ]
        return v
    db = store.connect(
        os.environ.get(
            "JOBS_DB", str(Path.home() / ".local/share/dots-jobs/jobs.sqlite")
        ),
        owner,
    )
    try:
        if a.cmd == "evidence":
            import re

            require(re.fullmatch(r"[a-f0-9]{64}", a.id), "Invalid evidence ID")
            batch = store.read_batch(db, store.visible(db))
            require(a.id in batch["evidence_ids"], "Evidence unavailable")
            row = db.execute(
                "SELECT kind,data FROM events WHERE id=?", (a.id,)
            ).fetchone()
            require(row and row["kind"] == "opportunity", "Evidence unavailable")
            observation = json.loads(row["data"])
            # Resolve receipt paths only through the matching original local ledger.
            root = Path(
                os.environ.get("JOBS_DESKTOP", Path.home() / "Desktop/jobs")
            ).resolve()
            if (
                observation["signal"] == "submitted"
                and (root / "ledger.json").is_file()
            ):
                for entry in read(root / "ledger.json")["submissions"]:
                    if digest(["Ledger", entry["id"]]) != observation["record"]:
                        continue
                    from receipts import receipt

                    proof = receipt(root, entry, observation.get("receipt_hash"))
                    if proof and proof[2]:
                        import base64

                        return {
                            "image": base64.b64encode(proof[2]).decode(),
                            "mime": proof[1],
                        }
                    if proof:
                        return {
                            "evidence": a.id,
                            "verified_receipt_digest": proof[0],
                            "confirmation": "Application received",
                            "captured_observation": observation,
                        }
            return {
                "evidence": a.id,
                "source": "Desktop Jobs",
                "captured_observation": observation,
            }
        if a.cmd == "view":
            return display(db)
        if a.cmd == "audit":
            return [
                dict(r)
                for r in db.execute("SELECT * FROM audit ORDER BY seq DESC LIMIT 500")
            ]
        if a.cmd == "review":
            return review(db, json.load(sys.stdin))
        if a.cmd == "control":
            return store.control(db, a.run, a.action, a.request or store.uid())
        if a.cmd == "publish":
            return store.publish(db, a.batch, a.shadow_directory)
        if a.cmd == "admit":
            p = json.load(sys.stdin)
            s = validate(read(os.environ["JOBS_SNAPSHOT"]), owner)
            return {"run": store.admit(db, s, token(p["request"]))}
        require(
            1 <= a.ttl <= 600 and 0 <= a.interval < a.ttl / 2,
            "Invalid heartbeat settings",
        )
        if a.run:
            rid = a.run
        else:
            source = a.input or os.environ.get("JOBS_SNAPSHOT")
            if source:
                s = validate(read(source), owner)
            else:
                end = date.today()
                start = (end - timedelta(days=59)).isoformat()
                s = assemble_snapshot(
                    Path(os.environ.get("JOBS_DESKTOP", Path.home() / "Desktop/jobs")),
                    start,
                    end.isoformat(),
                    owner,
                    metadata=os.environ.get("JOBS_METADATA"),
                    google_config=os.environ.get("JOBS_GOOGLE_CONFIG"),
                )
            rid = store.admit(db, s, store.uid())
        return store.supervise(db, rid, a.ttl, a.interval, reviews)
    finally:
        db.close()


def main():
    os.umask(0o077)
    try:
        print(dump(execute(args())))
    except (
        ValueError,
        KeyError,
        OSError,
        TypeError,
        AttributeError,
        IndexError,
        store.sqlite3.Error,
    ) as ex:
        # Provider inputs and arbitrary exception strings may contain private source text.
        safe = (
            str(ex)
            if isinstance(ex, ContractError)
            else "Invalid input or unavailable private storage"
        )
        print("jobs-rec: " + safe, file=sys.stderr)
        sys.exit(2)
