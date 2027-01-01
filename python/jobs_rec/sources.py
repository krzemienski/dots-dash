"""Read-only adapters. Token names and verified account identities are private operator configuration."""

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from model import SCOPES, SECRET, digest, require
from snapshot import now


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def get(host, path, params, secret):
    query = urllib.parse.urlencode(params, doseq=True)
    req = urllib.request.Request(
        "https://" + host + path + "?" + query,
        headers={"Authorization": "Bearer " + secret},
    )
    with urllib.request.build_opener(NoRedirect).open(req, timeout=15) as result:
        data = result.read(4_000_001)
        require(len(data) <= 4_000_000, "Provider page exceeds limit")
        return json.loads(data)


def collect(raw, config, start, end, archive=None):
    def request(account, scope, host, path, params, secret):
        if archive is None:
            return get(host, path, params, secret)
        import io

        rows = [
            r
            for r in archive
            if (r["account"], r["scope"], r["path"], r.get("cursor"))
            == (account, scope, path, params.get("pageToken"))
        ]
        require(len(rows) == 1, "Missing or ambiguous recorded provider page")
        r = rows[0]
        if r["status"] != 200:
            raise urllib.error.HTTPError(
                host,
                r["status"],
                "Recorded provider error",
                {},
                io.BytesIO(json.dumps(r["response"]).encode()),
            )
        require(isinstance(r["response"], dict), "Invalid provider page")
        return r["response"]

    stop = (date.fromisoformat(end) + timedelta(days=1)).isoformat()
    for account, conf in config.items():
        require(
            account in ("Personal Gmail", "WithAgents Gmail", "Calendar"),
            "Unknown provider binding",
        )
        email = conf["email"]
        secret = (
            os.environ.get(conf.get("token_env", "")) if archive is None else "recorded"
        )
        raw["bindings"][account] = email
        calendar = account == "Calendar"
        host = "www.googleapis.com" if calendar else "gmail.googleapis.com"
        base = "/calendar/v3/calendars/primary" if calendar else "/gmail/v1/users/me"
        scopes = [s for s in SCOPES[account] if s != "Receipt search"]
        allowed = {v.casefold() for v in conf["recruiter_addresses"]}
        require(
            allowed and all("@" in x for x in allowed),
            "Explicit recruiter addresses required",
        )
        for scope in scopes:
            cursor = None
            seen = set()
            pages = 0
            last = None
            failure = None
            throttles = []
            try:
                if not secret:
                    raise PermissionError()
                profile = request(
                    account,
                    scope,
                    host,
                    base if calendar else base + "/profile",
                    {"fields": "id" if calendar else "emailAddress"},
                    secret,
                )
                if (
                    str(profile.get("id" if calendar else "emailAddress")).casefold()
                    != email.casefold()
                ):
                    raise PermissionError()
                while True:
                    params = {"maxResults": 100}
                    if cursor:
                        params["pageToken"] = cursor
                    if calendar:
                        params.update(
                            timeMin=start + "T00:00:00Z",
                            timeMax=stop + "T00:00:00Z",
                            singleEvents="true",
                            fields="nextPageToken,items(id,status,start,updated,summary,organizer/email,attendees(self,responseStatus))",
                        )
                        page = request(
                            account, scope, host, base + "/events", params, secret
                        )
                        require(
                            isinstance(page.get("items", []), list),
                            "Invalid calendar page",
                        )
                        for item in page.get("items", []):
                            if (
                                item.get("organizer", {}).get("email", "").casefold()
                                not in allowed
                            ):
                                continue
                            title = item.get("summary", "")
                            if SECRET.search(title) or not re.search(
                                r"\b(interview|screening|technical screen)\b",
                                title,
                                re.I,
                            ):
                                continue
                            confirmed = (
                                item["status"] == "confirmed"
                                and any(
                                    a.get("self")
                                    and a.get("responseStatus") == "accepted"
                                    for a in item.get("attendees", [])
                                )
                                and not re.search(
                                    r"hold|tentative|proposed", title, re.I
                                )
                            )
                            raw["communications"].append(
                                dict(
                                    recruiting=True,
                                    account=account,
                                    at=item["updated"],
                                    provider_id=item["id"],
                                    thread_id=item["id"],
                                    direction="incoming",
                                    classification="calendar_confirmed"
                                    if confirmed
                                    else "calendar_hold_or_proposed",
                                    signal="interview booked" if confirmed else None,
                                )
                            )
                    else:
                        # The recruiting contact allowlist defines the private index scope.
                        terms = " ".join(
                            (prefix + addr)
                            for addr in sorted(allowed)
                            for prefix in ("from:", "to:")
                        )
                        params.update(
                            q="after:"
                            + start.replace("-", "/")
                            + " before:"
                            + stop.replace("-", "/")
                            + " -in:drafts -in:trash -in:spam "
                            + {
                                "Sent": "in:sent ",
                                "Archive": "-in:inbox -in:sent ",
                                "Inbox": "in:inbox ",
                            }[scope]
                            + "{"
                            + terms
                            + "}",
                            fields="messages(id),nextPageToken",
                        )
                        page = request(
                            account, scope, host, base + "/messages", params, secret
                        )
                        require(
                            isinstance(page.get("messages", []), list),
                            "Invalid Gmail page",
                        )
                        for ref in page.get("messages", []):
                            msg = request(
                                account,
                                scope,
                                host,
                                base
                                + "/messages/"
                                + urllib.parse.quote(ref["id"], safe=""),
                                {
                                    "format": "metadata",
                                    "metadataHeaders": ["Subject"],
                                    "fields": "id,threadId,labelIds,internalDate,payload/headers",
                                },
                                secret,
                            )
                            subject = next(
                                (
                                    h["value"]
                                    for h in msg.get("payload", {}).get("headers", [])
                                    if h["name"].lower() == "subject"
                                ),
                                "",
                            )
                            if "DRAFT" in msg.get("labelIds", []) or SECRET.search(
                                subject
                            ):
                                continue
                            if not re.search(
                                r"\b(role|application|recruiter|recruiting|interview|opportunity|job|hiring|offer)\b",
                                subject,
                                re.I,
                            ):
                                continue
                            alert = bool(
                                re.search(
                                    r"job alert|digest|jobs for you|new jobs",
                                    subject,
                                    re.I,
                                )
                            )
                            raw["communications"].append(
                                dict(
                                    recruiting=True,
                                    account=account,
                                    at=datetime.fromtimestamp(
                                        int(msg["internalDate"]) / 1000, timezone.utc
                                    ).isoformat(),
                                    provider_id=msg["id"],
                                    thread_id=msg["threadId"],
                                    direction="outgoing"
                                    if "SENT" in msg["labelIds"]
                                    else "incoming",
                                    classification="notification_only"
                                    if alert
                                    else "direct",
                                    digest=alert,
                                    postings=sorted(
                                        raw.get("receipt_matches", {}).get(
                                            digest(
                                                [
                                                    msg["threadId"],
                                                    subject.strip().casefold(),
                                                ]
                                            ),
                                            [],
                                        )
                                    ),
                                    signal="employer acknowledged"
                                    if not alert
                                    and "SENT" not in msg["labelIds"]
                                    and re.search(
                                        r"application (?:has been )?received|thank(?: you|s) for (?:applying|your application)|application confirmation",
                                        subject,
                                        re.I,
                                    )
                                    else None,
                                )
                            )
                    last = (
                        config[account]["recorded_at"] if archive is not None else now()
                    )
                    pages += 1
                    cursor = page.get("nextPageToken")
                    if not cursor:
                        break
                    if cursor in seen or pages >= 500:
                        failure = "incomplete range"
                        break
                    seen.add(cursor)
            except urllib.error.HTTPError as exc:
                if exc.code in (403, 429):
                    try:
                        details = (
                            json.loads(exc.read(16000))
                            .get("error", {})
                            .get("errors", [])
                        )
                    except (TypeError, ValueError):
                        details = []
                    quota = exc.code == 429 or any(
                        e.get("reason")
                        in (
                            "rateLimitExceeded",
                            "userRateLimitExceeded",
                            "quotaExceeded",
                            "dailyLimitExceeded",
                        )
                        for e in details
                    )
                    failure = "quota" if quota else "authentication"
                    if quota:
                        throttles.append(
                            config[account]["recorded_at"]
                            if archive is not None
                            else now()
                        )
                else:
                    failure = "cursor expired" if exc.code == 410 else "unavailable"
            except PermissionError:
                failure = "authentication"
            except (OSError, ValueError, KeyError, TypeError):
                failure = "invalid source"
            # Search is deliberately restricted to approved contacts. Whole-mailbox numerator stays unknown.
            status = (
                "Offline"
                if failure in ("authentication", "unavailable") and not pages
                else "Partial"
            )
            raw["coverage"].append(
                dict(
                    account=account,
                    scope=scope,
                    pages=pages,
                    last_success=last,
                    cursor=cursor,
                    failure=failure or "incomplete range",
                    status=status,
                    throttle=throttles,
                )
            )


def observe(folder):
    result = {
        "engine": "claude",
        "mode": "observed",
        "state": "Unknown",
        "last_verified_work": None,
    }
    if not folder:
        return result
    sessions = []
    for path in sorted(
        Path(folder).glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True
    )[:8]:
        recent = None
        try:
            with path.open("rb") as f:
                f.seek(max(0, path.stat().st_size - 512000))
                for line in f:
                    try:
                        r = json.loads(line)
                    except (ValueError, UnicodeError):
                        continue
                    ended = (
                        r.get("type") == "system" and r.get("subtype") == "session_end"
                    )
                    if not ended and r.get("type") not in ("user", "assistant"):
                        continue
                    if r.get("cwd") != os.environ.get(
                        "JOBS_DESKTOP", str(Path.home() / "Desktop/jobs")
                    ):
                        continue
                    t = datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00"))
                    if recent is None or t > recent[0]:
                        recent = (t, ended)
        except (KeyError, OSError, ValueError, TypeError):
            continue
        if recent:
            sessions.append(recent)
    if sessions:
        latest = max(t for t, _ in sessions)
        active = any(
            not ended and 0 <= (datetime.now(timezone.utc) - t).total_seconds() <= 300
            for t, ended in sessions
        )
        result.update(
            state="Observed recently"
            if active
            else "Ended"
            if all(ended for _, ended in sessions)
            else "Unknown",
            last_verified_work=latest.isoformat(),
        )
    return result
