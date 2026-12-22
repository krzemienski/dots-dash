"""Inspect already-rendered LinkedIn message-list metadata without navigating or opening threads."""

from urllib.parse import urlsplit
from model import require, token
from snapshot import now


def collect_visible(raw, config):
    endpoint = urlsplit(config["endpoint"])
    require(
        endpoint.scheme == "http"
        and endpoint.hostname in ("127.0.0.1", "::1")
        and endpoint.port
        and endpoint.path in ("", "/")
        and not endpoint.username
        and not endpoint.query
        and not endpoint.fragment,
        "Loopback browser required",
    )
    member = token(config["member_slug"])
    scopes = {
        "Inbox": "/messaging/",
        "InMail": "/messaging/inmail/",
        "Archive": "/messaging/archived/",
        "Outgoing": "/messaging/sent/",
    }
    # Only explicitly scoped recruiting thread IDs qualify. Never retain message text or names.
    approved = {token(k): v for k, v in config["recruiting_threads"].items()}
    observed = {}
    try:
        from playwright.sync_api import sync_playwright, Error
    except ImportError:
        Error = OSError
        sync_playwright = None
    if sync_playwright:
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.connect_over_cdp(config["endpoint"], timeout=3000)
                for context in browser.contexts:
                    for page in context.pages:
                        u = urlsplit(page.url)
                        if (u.scheme, u.netloc) != ("https", "www.linkedin.com"):
                            continue
                        scope = next(
                            (k for k, v in scopes.items() if u.path == v), None
                        )
                        if not scope:
                            continue
                        # Account identity must be verifiable in the existing global navigation.
                        # Read-only DOM evaluation causes no navigation, clicks or provider writes.
                        rows = page.evaluate(
                            """member => {
                          const nav=document.querySelector('header, #global-nav');
                          if(!nav || ![...nav.querySelectorAll('a[href]')].some(a=>new URL(a.href).pathname==='/in/'+member+'/'))return null;
                          return [...document.querySelectorAll('li')].flatMap(li=>{
                            const a=li.querySelector('a[href*="/messaging/thread/"]'),time=li.querySelector('time[datetime]');
                            if(!a||!time)return [];
                            const m=new URL(a.href).pathname.match(/^\\/messaging\\/thread\\/([^/]+)\\/?$/);
                            return m?[{thread:m[1],at:time.dateTime}]:[];
                          })
                        }""",
                            member,
                        )
                        if rows is None:
                            continue
                        observed[scope] = now()
                        for item in rows:
                            ref = approved.get(item["thread"])
                            if not ref:
                                continue
                            # A thread-list timestamp without a verified message ID cannot establish direction.
                            if ref.get("at") != item["at"] or not ref.get(
                                "provider_id"
                            ):
                                continue
                            raw["communications"].append(
                                dict(
                                    account="LinkedIn",
                                    thread_id=item["thread"],
                                    provider_id=ref["provider_id"],
                                    at=item["at"],
                                    recruiting=True,
                                    direction=ref["direction"],
                                    classification="direct",
                                    postings=ref.get("postings", []),
                                )
                            )
        except (OSError, Error):
            pass
    for scope in scopes:
        ok = scope in observed
        raw["coverage"].append(
            dict(
                account="LinkedIn",
                scope=scope,
                status="Partial" if ok else "Offline",
                pages=int(ok),
                last_success=observed.get(scope),
                failure="incomplete range" if ok else "unavailable",
            )
        )
