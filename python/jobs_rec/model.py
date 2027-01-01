"""Version one of the owner-private snapshot and projection contracts."""

import hashlib
import json
import re
from datetime import date, datetime, timezone
from urllib.parse import parse_qs, quote, unquote, urlsplit

VERSION = 1
LINKEDIN_DETAIL_SCOPES = ("Focused", "Other", "Company inbox")
SCOPES = {
    "Desktop Jobs": ["Tracker", "Ledger"],
    "Personal Gmail": ["Sent", "Archive", "Inbox", "Receipt search"],
    "WithAgents Gmail": ["Sent", "Archive", "Inbox", "Receipt search"],
    "LinkedIn": ["Inbox", "InMail", "Archive", "Outgoing", *LINKEDIN_DETAIL_SCOPES],
    "Calendar": ["Events"],
}
REASONS = [
    "employer rejected",
    "candidate withdrew",
    "posting closed/moved",
    "duplicate",
    "internally not selected",
    "reason unknown",
]
STAGES = [
    "pre-submit",
    "recruiter brief",
    "submitted",
    "employer acknowledged",
    "interview booked",
    "advanced",
]
STATES = ["Needs you", "Waiting on them", "Scheduled", "Paused", "Closed", "Unknown"]
SIGNALS = STAGES + ["paused", "closed", "decision", "waiting", "unknown"]
HEALTH = ["Covered", "Partial", "Stale", "Offline", "Unknown"]
CLASSES = [
    "direct",
    "notification_only",
    "calendar_confirmed",
    "calendar_hold_or_proposed",
]
ACTIONS = [
    "Review consent request",
    "Choose interview time",
    "Provide requested information",
    "Review offer",
]
SECRET = re.compile(
    r"one.time|verification code|security code|(?:code|pin)\s*(?:is|[:#-])?\s*\d{4,8}\b|\b\d{4,8} (?:is )?your (?:code|pin)|passcode|password|sign.in code|\botp\b|bearer\s|session.cookie|api.key|sk-[\w-]{10,}",
    re.I,
)
KEY = re.compile(r"[A-Za-z0-9_:@.\-]{1,250}\Z")
SEG = r"[A-Za-z0-9_.~-]+"
BOARDS = {
    "job-boards.greenhouse.io": ("greenhouse", f"/({SEG})/jobs/({SEG})"),
    "boards.greenhouse.io": ("greenhouse", f"/({SEG})/jobs/({SEG})"),
    "job-boards.eu.greenhouse.io": ("greenhouse-eu", f"/({SEG})/jobs/({SEG})"),
    "jobs.ashbyhq.com": ("ashby", f"/({SEG})/({SEG})(?:/application)?"),
    "jobs.lever.co": ("lever", f"/({SEG})/({SEG})(?:/apply)?"),
    "jobs.eu.lever.co": ("lever-eu", f"/({SEG})/({SEG})(?:/apply)?"),
    "jobs.smartrecruiters.com": ("smartrecruiters", rf"/({SEG})/(\d+)(?:-[^/]*)?"),
    "apply.workable.com": ("workable", f"/({SEG})/j/({SEG})"),
    "ats.rippling.com": ("rippling", f"/({SEG})/jobs/({SEG})"),
    "jobs.gem.com": ("gem", f"/({SEG})/({SEG})"),
}


class ContractError(ValueError):
    """Static, operator-safe contract failure."""


def require(condition, message):
    if not condition:
        raise ContractError(message)


def dump(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )


def digest(value):
    return hashlib.sha256(dump(value).encode()).hexdigest()


def utc(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(t.tzinfo is not None, "Timezone required")
    return (
        t.astimezone(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def choice(value, choices):
    require(value in choices, "Invalid enum value")
    return value


def token(value):
    require(
        isinstance(value, str) and KEY.fullmatch(value), "Invalid source identifier"
    )
    return value


def label(value):
    require(
        isinstance(value, str)
        and 0 < len(value.strip()) <= 250
        and not SECRET.search(value)
        and all(ord(c) >= 32 for c in value),
        "Invalid metadata label",
    )
    return value.strip()


def identity(url):
    require(
        isinstance(url, str)
        and len(url) < 2048
        and not re.search(r"[\\\s\x00-\x1f]", url),
        "Invalid posting URL",
    )
    u = urlsplit(url)
    require(
        u.scheme == "https"
        and u.hostname
        and u.netloc.lower() == u.hostname
        and re.fullmatch(r"[a-z0-9.-]+", u.hostname),
        "Invalid posting origin",
    )
    host = u.hostname
    path = u.path.rstrip("/")
    require(
        path and not any(s in (".", "..") for s in unquote(path).split("/")),
        "Invalid posting path",
    )
    known = BOARDS.get(host)
    match = re.fullmatch(known[1], path) if known else None
    if match:
        board, req = match.groups()
        ats = known[0]
        canonical_host = (
            "job-boards.greenhouse.io" if host == "boards.greenhouse.io" else host
        )
        canonical = (
            "https://"
            + canonical_host
            + path.removesuffix("/application").removesuffix("/apply")
        )
        return {
            "key": [ats, board.lower(), req],
            "ats": ats,
            "namespace": board.lower(),
            "requisition": req,
            "url": canonical,
            "posting": canonical,
        }
    # A path-only home/search page cannot uniquely identify a requisition.
    query = parse_qs(u.query)
    allowed = [
        (k, v[0])
        for k, v in sorted(query.items())
        if k in ("gh_jid", "jobId", "job_id", "requisitionId")
        and len(v) == 1
        and KEY.fullmatch(v[0])
    ]
    require(
        len(path.split("/")) > 2 or allowed or re.search(r"\d", path),
        "Unresolved posting URL",
    )
    canonical = (
        "https://"
        + host
        + path
        + ("?" + "&".join(k + "=" + v for k, v in allowed) if allowed else "")
    )
    return {
        "key": ["url", canonical],
        "ats": "custom",
        "namespace": host,
        "requisition": None,
        "url": canonical,
        "posting": None,
    }


def provider_link(account, identity_value, thread):
    if account.endswith("Gmail") or account == "Calendar":
        require(
            isinstance(identity_value, str)
            and re.fullmatch(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", identity_value),
            "Account binding missing",
        )
    if account.endswith("Gmail"):
        return (
            "https://mail.google.com/mail/u/"
            + quote(identity_value, safe="@")
            + "/#all/"
            + quote(thread, safe="")
        )
    if account == "Calendar":
        import base64

        eid = (
            base64.urlsafe_b64encode((thread + " " + identity_value).encode())
            .decode()
            .rstrip("=")
        )
        return (
            "https://calendar.google.com/calendar/event?eid="
            + eid
            + "&authuser="
            + quote(identity_value, safe="")
        )
    return "https://www.linkedin.com/messaging/thread/" + quote(thread, safe="") + "/"


def event(kind, data):
    return {"id": digest([kind, data]), "kind": kind, "data": data}


def opportunity(r):
    ident = identity(r["url"])
    primary = r.get("primary")
    if primary:
        require(
            isinstance(primary, list)
            and len(primary) == 3
            and all(
                isinstance(k, str) and re.fullmatch(r"[A-Za-z0-9_./~-]{1,180}", k)
                for k in primary
            ),
            "Invalid requisition identity",
        )
        ats, board, req = primary
        if ident["requisition"] is None:
            ident.update(
                key=[ats, board.lower(), req],
                ats=ats,
                namespace=board.lower(),
                requisition=req,
            )
        else:
            require(
                ident["requisition"] == req and ident["namespace"] == board.lower(),
                "Conflicting requisition identity",
            )
    receipt = r.get("receipt_hash")
    require(
        receipt is None
        or isinstance(receipt, str)
        and re.fullmatch(r"[a-f0-9]{64}", receipt),
        "Invalid receipt digest",
    )
    fact = choice(r["signal"], SIGNALS)
    reason = (
        choice(r.get("reason", "reason unknown"), REASONS) if fact == "closed" else None
    )
    action = choice(r.get("action"), ACTIONS) if fact == "decision" else None
    due = r.get("due") if action else None
    if due:
        due = date.fromisoformat(due).isoformat()
    return event(
        "opportunity",
        dict(
            ident,
            primary=primary,
            receipt_hash=receipt,
            precision=choice(r.get("precision", "instant"), ["day", "instant"]),
            company=label(r["company"]),
            role=label(r["role"]),
            signal=fact,
            reason=reason,
            action=action,
            due=due,
            at=utc(r["at"]),
            source="Desktop Jobs",
            record=token(r["record"]),
        ),
    )


def communication(r, bindings):
    if (
        r.get("recruiting") is not True
        or r.get("draft")
        or r.get("security")
        or SECRET.search(str(r.get("subject", "")))
    ):
        return None
    account = choice(r["account"], list(SCOPES)[1:])
    kind = choice(r["classification"], CLASSES)
    require(
        (account == "Calendar") == kind.startswith("calendar_"),
        "Calendar classification mismatch",
    )
    direction = choice(r["direction"], ["incoming", "outgoing", "notification"])
    if r.get("digest") or direction == "notification":
        kind, direction = "notification_only", "notification"
    mid, thread = token(r["provider_id"]), token(r["thread_id"])
    keys = [identity(url)["key"] for url in r.get("postings", [])]
    signal = r.get("signal")
    if signal:
        choice(signal, SIGNALS)
    if kind in ("notification_only", "calendar_hold_or_proposed") or (
        signal == "interview booked" and kind != "calendar_confirmed"
    ):
        signal = None
    if signal == "decision":
        choice(r.get("action"), ACTIONS)
    return event(
        "communication",
        {
            "account": account,
            "provider_id": mid,
            "thread_id": thread,
            "at": utc(r["at"]),
            "direction": direction,
            "classification": kind,
            "link": provider_link(account, bindings.get(account), thread),
            "keys": sorted(keys),
            "signal": signal,
            "reason": choice(r.get("reason", "reason unknown"), REASONS)
            if signal == "closed"
            else None,
            "action": r.get("action") if signal == "decision" else None,
            "due": date.fromisoformat(r["due"]).isoformat()
            if signal == "decision" and r.get("due")
            else None,
        },
    )


def coverage(account, scope, start, end, row=None):
    r = row or {}
    status = choice(r.get("status", "Unknown"), HEALTH)
    failure = r.get("failure")
    if failure:
        choice(
            failure,
            [
                "unavailable",
                "quota",
                "invalid source",
                "incomplete range",
                "not configured",
                "unverified rows",
                "authentication",
                "cursor expired",
            ],
        )
    pages = r.get("pages", 0)
    require(type(pages) is int and pages >= 0, "Invalid page count")
    cursor = r.get("cursor") or None
    require(
        cursor is None
        or isinstance(cursor, str)
        and re.fullmatch(r"[A-Za-z0-9_.=+/:-]{1,2048}", cursor),
        "Invalid source cursor",
    )
    last = utc(r["last_success"]) if r.get("last_success") else None
    if status == "Covered":
        require(
            last and not cursor and not failure and pages > 0,
            "Incomplete coverage proof",
        )
    throttle = [utc(t) for t in r.get("throttle", [])]
    return event(
        "coverage",
        dict(
            account=account,
            scope=choice(scope, SCOPES[account]),
            since=start,
            until=end,
            status=status,
            pages=pages,
            cursor=cursor,
            last_success=last,
            failure=failure,
            throttle=throttle,
        ),
    )


def project(events, start, end, corrections=()):
    opps, comms, cov = {}, {}, {}
    timelines = {}
    canonical_owners = {}
    fallback_labels = {}
    unresolved = []
    for e in events:
        if e["kind"] != "opportunity":
            continue
        d = e["data"]
        if d["key"][0] == "url":
            fallback_labels.setdefault(d["url"], set()).add(
                (d["company"].casefold(), d["role"].casefold())
            )
        else:
            canonical_owners.setdefault(d["url"], set()).add(tuple(d["key"]))
    for e in events:
        d = e["data"]
        if e["kind"] == "coverage":
            cov[(d["account"], d["scope"])] = d
        elif e["kind"] == "opportunity":
            key = d["key"]
            if key[0] == "url":
                candidates = canonical_owners.get(d["url"], set())
                if len(candidates) > 1 or (
                    not candidates and len(fallback_labels[d["url"]]) != 1
                ):
                    unresolved.append(
                        {
                            "evidence": e["id"],
                            "reason": "Ambiguous posting URL",
                            "company": d["company"],
                            "role": d["role"],
                        }
                    )
                    continue
                if candidates:
                    key = list(next(iter(candidates)))
            oid = digest(key)
            opps[oid] = {
                "id": oid,
                **{
                    k: d[k]
                    for k in (
                        "ats",
                        "namespace",
                        "requisition",
                        "company",
                        "role",
                        "url",
                        "posting",
                    )
                },
            }
            if key[0] != "url":
                opps[oid].update(ats=key[0], namespace=key[1], requisition=key[2])
            timelines.setdefault(oid, []).append(
                {
                    "evidence": e["id"],
                    "source": d["source"],
                    "precision": d["precision"],
                    "link": "/api/jobs/evidence/" + e["id"],
                    **{k: d[k] for k in ("at", "signal", "reason", "action", "due")},
                }
            )
    # Provider URLs can identify a primary requisition only if exactly one role owns the URL.
    aliases = {}
    for oid, o in opps.items():
        aliases.setdefault(digest(identity(o["url"])["key"]), set()).add(oid)
    by_thread = {}
    for e in events:
        if e["kind"] == "communication":
            d = e["data"]
            key = (d["account"], d["thread_id"])
            candidates = by_thread.setdefault(key, set())
            for k in d["keys"]:
                hashed = digest(k)
                candidates.update(
                    {hashed} if hashed in opps else aliases.get(hashed, {hashed})
                )
    for e in events:
        if e["kind"] != "communication":
            continue
        d = e["data"]
        cid = digest([d["account"], d["provider_id"]])
        candidates = by_thread[(d["account"], d["thread_id"])]
        oid = (
            next(iter(candidates))
            if len(candidates) == 1 and next(iter(candidates)) in opps
            else None
        )
        for c in corrections:
            if c["target"] == cid and c["kind"] in ("match", "split"):
                oid = c["value"] if c["kind"] == "match" else None
        history = comms.get(cid, {}).get("history", [])
        comms[cid] = {**d, "id": cid, "opportunity": oid, "history": history}
        comms[cid]["history"].append(
            {"evidence": e["id"], "at": d["at"], "signal": d["signal"]}
        )
        if oid:
            timelines[oid].append(
                {
                    "evidence": e["id"],
                    "source": d["account"],
                    "link": d["link"],
                    **{k: d[k] for k in ("at", "signal", "action", "reason", "due")},
                }
            )
    counts = {s: 0 for s in STAGES[2:]}
    for oid, o in opps.items():
        history = timelines[oid]
        for c in corrections:
            if c["target"] == oid and c["kind"] == "state":
                history.append(
                    dict(
                        at=c["at"],
                        evidence=c["id"],
                        source="Owner correction",
                        link=None,
                        signal="closed" if c["value"] in REASONS else c["value"],
                        reason=c["value"] if c["value"] in REASONS else c["reason"],
                        action=None,
                        due=None,
                    )
                )
        history.sort(
            key=lambda h: (
                h["at"],
                h["signal"] not in ("unknown", "pre-submit"),
                h["evidence"],
            )
        )
        stage, state, owner = "pre-submit", "Unknown", "Unknown"
        decision = None
        reason = "Awaiting verified evidence"
        due = None
        signals = set()
        last_source = None
        for h in history:
            s = h["signal"]
            if not s or s == "unknown":
                continue
            if s in STAGES:
                signals.add(s)
            if s in STAGES and STAGES.index(s) >= STAGES.index(stage):
                stage = s
            if (s == "pre-submit" and state != "Unknown") or (
                s == "submitted" and state in ("Closed", "Scheduled")
            ):
                continue
            reason = h["reason"] or s
            if s == "decision":
                state, owner = "Needs you", "Nick"
            elif s == "interview booked":
                state, owner = "Scheduled", "Calendar"
            elif s == "paused":
                state, owner = "Paused", "Unknown"
            elif s == "closed":
                state, owner = "Closed", "None"
            elif s in ("waiting", "submitted", "employer acknowledged", "advanced"):
                state, owner = "Waiting on them", "Employer"
            else:
                state, owner = "Unknown", "Unknown"
            decision, due, last_source = h["action"], h["due"], h
        submitted = next(
            (
                h["at"]
                for h in history
                if h["signal"] == "submitted" and start <= h["at"][:10] <= end
            ),
            None,
        )
        if submitted:
            milestones = {h["signal"] for h in history if h["at"] >= submitted}
            for s in counts:
                counts[s] += s in milestones
        o.update(
            stage=stage,
            state=state,
            owner=owner,
            reason=reason,
            action=decision,
            due=due,
            last_touch=history[-1]["at"],
            evidence=[h["evidence"] for h in history],
            timeline=history,
            latest=last_source,
        )
    counts["advanced_percent"] = (
        round(100 * counts["advanced"] / counts["submitted"], 1)
        if counts["submitted"]
        and not unresolved
        and all(("LinkedIn", scope) in cov for scope in LINKEDIN_DETAIL_SCOPES)
        and all(x["status"] == "Covered" for x in cov.values())
        and not any(
            not c["opportunity"] and c["classification"] == "direct"
            for c in comms.values()
        )
        else None
    )
    return {
        "version": VERSION,
        "since": start,
        "until": end,
        "unresolved": unresolved,
        "opportunities": sorted(opps.values(), key=lambda o: o["id"]),
        "communications": sorted(comms.values(), key=lambda c: c["id"]),
        "coverage": sorted(cov.values(), key=lambda c: (c["account"], c["scope"])),
        "metrics": counts,
    }
