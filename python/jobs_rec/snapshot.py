from receipts import receipt as retained_receipt
import csv
import io
import json
from datetime import date, datetime, timezone
from model import (
    SCOPES,
    LINKEDIN_DETAIL_SCOPES,
    VERSION,
    coverage,
    digest,
    communication,
    opportunity,
    require,
    utc,
)


def now():
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def read_pair(root):
    paths = [root / "tracker.csv", root / "ledger.json"]

    def signatures():
        return [
            (p.stat().st_ino, p.stat().st_size, p.stat().st_mtime_ns) for p in paths
        ]

    for _ in range(3):
        before = signatures()
        rows = list(csv.DictReader(io.StringIO(paths[0].read_text())))
        ledger = json.loads(paths[1].read_bytes())["submissions"]
        if signatures() == before:
            return rows, ledger, before
    raise ValueError("Source changed during snapshot")


def desktop(root, start, end):
    rows, ledger, stats = read_pair(root)
    require(
        isinstance(ledger, list)
        and (not rows or {"url", "status", "id", "verified_at"} <= set(rows[0])),
        "Invalid Desktop Jobs schema",
    )
    signals = {
        "not_selected": ("closed", "internally not selected"),
        "duplicate": ("closed", "duplicate"),
        "closed": ("closed", "reason unknown"),
        "rejected": ("closed", "employer rejected"),
        "held": ("paused", None),
        "packet_ready": ("pre-submit", None),
    }
    out = []
    coverage_rows = []
    for name, items, ts in zip(SCOPES["Desktop Jobs"], (rows, ledger), stats):
        missing = 0
        for r in items:
            stamp = r.get("verified_at") if name == "Tracker" else r.get("submitted_at")
            if not stamp:
                missing += 1
                continue
            try:
                day_only = isinstance(stamp, str) and len(stamp) == 10
                at = utc(stamp + "T00:00:00Z" if day_only else stamp)
                if not start <= at[:10] <= end:
                    continue
                signal, reason = signals.get(r.get("status"), ("unknown", None))
                receipt_hash = None
                if name == "Ledger":
                    # Ledger entries can describe an unsuccessful attempt. Require retained page evidence.
                    if (
                        r.get("status") == "submitted_unconfirmed"
                        or not r.get("confirmation_page")
                        or str(r["confirmation_page"])
                        .lower()
                        .startswith("not_captured")
                    ):
                        missing += 1
                        continue
                    proof = retained_receipt(root, r)
                    receipt_hash = proof[0] if proof else None
                    if not receipt_hash:
                        missing += 1
                        continue
                    signal = "submitted"
                record = {
                    "record": digest([name, r["id"]]),
                    "receipt_hash": receipt_hash,
                    "company": r.get("company") or r["org"],
                    "role": r["title"],
                    "at": at,
                    "precision": "day" if day_only else "instant",
                    "url": r["url"],
                    "signal": signal,
                    "reason": reason or "reason unknown",
                }
                parts = r["id"].split("|")
                if (
                    len(parts) == 3
                    and all(parts)
                    and parts[0] == r.get("ats")
                    and parts[2] == str(r.get("job_id") or parts[2])
                ):
                    record["primary"] = parts
                opportunity(record)
                out.append(record)
            except (ValueError, KeyError, TypeError):
                missing += 1
        last = datetime.fromtimestamp(ts[2] / 1e9, timezone.utc).isoformat()
        coverage_rows.append(
            {
                "account": "Desktop Jobs",
                "scope": name,
                "pages": 1,
                "last_success": last,
                "status": "Partial" if missing else "Covered",
                "failure": "unverified rows" if missing else None,
            }
        )
    receipt_matches = {}
    for entry in ledger:
        receipt = entry.get("confirmation_email")
        if (
            isinstance(receipt, dict)
            and receipt.get("thread_id")
            and receipt.get("subject")
            and entry.get("url")
        ):
            key = digest([receipt["thread_id"], receipt["subject"].strip().casefold()])
            receipt_matches.setdefault(key, set()).add(entry["url"])
    return {
        "receipt_matches": receipt_matches,
        "version": 1,
        "opportunities": out,
        "communications": [],
        "coverage": coverage_rows,
        "bindings": {},
    }


def make(raw, start, end, owner):
    require(date.fromisoformat(start) <= date.fromisoformat(end), "Invalid date range")
    require(
        raw.get("version") == VERSION
        and all(
            isinstance(raw.get(k), list)
            for k in ("opportunities", "communications", "coverage")
        ),
        "Invalid source schema",
    )
    bindings = raw.get("bindings", {})
    events = {}

    def add(e):
        if e and start <= e["data"]["at"][:10] <= end:
            events[e["id"]] = e

    for row in raw["opportunities"]:
        add(opportunity(row))
    for row in raw["communications"]:
        add(communication(row, bindings))
    cov = {}
    for row in raw["coverage"]:
        key = (row["account"], row["scope"])
        require(
            key not in cov and key[0] in SCOPES and key[1] in SCOPES[key[0]],
            "Invalid or repeated scope",
        )
        cov[key] = row
    # The legacy Inbox is an aggregate of the two personal inbox categories.
    # If either category has a real observation, report Partial, never Covered.
    inbox_key = ("LinkedIn", "Inbox")
    if inbox_key not in cov:
        observed = [
            row
            for scope in ("Focused", "Other")
            if (row := cov.get(("LinkedIn", scope)))
            and row.get("status") in ("Partial", "Covered")
            and row.get("last_success")
            and type(row.get("pages")) is int
            and row["pages"] > 0
        ]
        if observed:
            cov[inbox_key] = {
                "status": "Partial",
                "pages": sum(row["pages"] for row in observed),
                "last_success": max(utc(row["last_success"]) for row in observed),
                "failure": "incomplete range",
            }
    for account, scopes in SCOPES.items():
        for scope in scopes:
            if scope == "Receipt search" and (account, scope) not in cov:
                continue
            row = cov.get(
                (account, scope),
                {
                    "status": "Offline" if account == "LinkedIn" else "Unknown",
                    "failure": "not configured",
                },
            )
            e = coverage(account, scope, start, end, row)
            events[e["id"]] = e
    result = {
        "version": VERSION,
        "owner": owner,
        "since": start,
        "until": end,
        "events": sorted(
            events.values(), key=lambda e: (e["data"].get("at", ""), e["id"])
        ),
    }
    result["hash"] = digest(result)
    return result


def validate(snap, owner):
    require(
        set(snap) == {"hash", "version", "owner", "since", "until", "events"}
        and snap["version"] == 1
        and snap["owner"] == owner
        and snap["hash"] == digest({k: v for k, v in snap.items() if k != "hash"}),
        "Snapshot invalid or belongs to another owner",
    )
    require(
        date.fromisoformat(snap["since"]) <= date.fromisoformat(snap["until"]),
        "Invalid range",
    )
    from model import event, identity, choice, CLASSES, token, provider_link
    import urllib.parse

    scopes = set()
    ids = set()
    require(isinstance(snap["events"], list), "Invalid events")

    for e in snap["events"]:
        d = e["data"]
        require(e == event(e["kind"], d), "Invalid evidence hash")
        require(e["id"] not in ids, "Repeated evidence")
        ids.add(e["id"])
        if e["kind"] != "coverage":
            require(
                snap["since"] <= utc(d["at"])[:10] <= snap["until"],
                "Evidence outside date range",
            )
        if e["kind"] == "opportunity":
            require(e == opportunity(d), "Invalid opportunity")
        elif e["kind"] == "coverage":
            require(
                e
                == coverage(d["account"], d["scope"], snap["since"], snap["until"], d),
                "Invalid coverage",
            )
            require((d["account"], d["scope"]) not in scopes, "Repeated coverage")
            scopes.add((d["account"], d["scope"]))
        elif e["kind"] == "communication":
            a = d["account"]
            choice(a, list(SCOPES)[1:])
            token(d["thread_id"])
            token(d["provider_id"])
            utc(d["at"])
            u = urllib.parse.urlsplit(d["link"])
            binding = (
                urllib.parse.unquote(u.path.split("/")[3])
                if a.endswith("Gmail")
                else urllib.parse.parse_qs(u.query).get("authuser", [None])[0]
            )
            require(
                provider_link(a, binding, d["thread_id"]) == d["link"],
                "Invalid evidence destination",
            )
            choice(d["classification"], CLASSES)
            choice(d["direction"], ["incoming", "outgoing", "notification"])
            require(
                set(d)
                == {
                    "account",
                    "provider_id",
                    "thread_id",
                    "at",
                    "direction",
                    "classification",
                    "link",
                    "keys",
                    "signal",
                    "reason",
                    "action",
                    "due",
                },
                "Invalid metadata",
            )
            from model import SIGNALS, REASONS, ACTIONS

            require(
                isinstance(d["keys"], list) and len(d["keys"]) <= 100,
                "Invalid role references",
            )
            for key in d["keys"]:
                require(
                    isinstance(key, list)
                    and (
                        (
                            len(key) == 2
                            and key[0] == "url"
                            and identity(key[1])["key"] == key
                        )
                        or (
                            len(key) == 3
                            and all(isinstance(k, str) and token(k) for k in key)
                        )
                    ),
                    "Invalid role reference",
                )
            require(
                (a == "Calendar") == d["classification"].startswith("calendar_"),
                "Invalid calendar classification",
            )
            require(
                d["signal"] != "interview booked"
                or d["classification"] == "calendar_confirmed",
                "Unconfirmed interview",
            )
            require(
                d["signal"] != "decision" or d["action"] in ACTIONS,
                "Missing verified action",
            )
            if d["signal"]:
                choice(d["signal"], SIGNALS)
            if d["reason"]:
                choice(d["reason"], REASONS)
            if d["action"]:
                choice(d["action"], ACTIONS)
            if d["due"]:
                date.fromisoformat(d["due"])
            require(
                d["classification"]
                not in ("notification_only", "calendar_hold_or_proposed")
                or not d["signal"],
                "Invalid milestone",
            )
        else:
            raise ValueError("Invalid event kind")
    require(
        {
            (a, s)
            for a, ss in SCOPES.items()
            for s in ss
            if s != "Receipt search"
            and not (a == "LinkedIn" and s in LINKEDIN_DETAIL_SCOPES)
        }
        <= scopes,
        "Missing coverage",
    )
    return snap
