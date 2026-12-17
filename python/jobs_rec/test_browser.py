"""Run with a Python installation with Playwright and Chromium available."""

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from playwright.sync_api import sync_playwright, expect
from test_replay import ROOT, CLI


class JobsBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        folder = Path(cls.temp.name)
        cls.key = secrets.token_hex(32)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        cls.origin = "http://127.0.0.1:" + str(port)
        env = dict(
            os.environ,
            JOBS_DB=str(folder / "jobs.sqlite"),
            JOBS_SNAPSHOT=str(folder / "s.json"),
            JOBS_OWNER_ID="test-owner",
            DASHBOARD_OWNER_ID="test-owner",
            DASHBOARD_AUTH_MODULE=str(ROOT / "tests/fixtures/jobs-session.mjs"),
            DASHBOARD_DB_PATH=str(folder / "dash.sqlite"),
            PORT=str(port),
            DASHBOARD_PUBLIC_ORIGIN=cls.origin,
            JOBS_TEST_KEY=cls.key,
            JOBS_UNIT_INTERVAL="0.09",
            JOBS_CLAUDE_DIR=str(folder / "no-observer"),
        )
        raw = json.loads((ROOT / "tests/fixtures/jobs-source.json").read_text())
        raw["coverage"][-1]["last_success"] = "2024-01-01T12:00:00Z"
        # Enough non-sensitive rows to exercise real scroll restoration on all three viewports.
        for i in range(30):
            raw["opportunities"].append(
                dict(
                    raw["opportunities"][2],
                    record="extra" + str(i),
                    url="https://jobs.lever.co/example/" + str(2000 + i),
                    role="Role " + str(i),
                    company="Example " + str(i),
                )
            )
        source = folder / "fixture.json"
        source.write_text(json.dumps(raw))

        def cli(*a):
            return json.loads(subprocess.check_output([CLI, *a], env=env))

        cli(
            "snapshot",
            "--since",
            "2026-10-03",
            "--until",
            "2026-12-01",
            "--source",
            source,
            "--output",
            env["JOBS_SNAPSHOT"],
        )
        r = cli(
            "supervise",
            "--job",
            "jobs-reconcile",
            "--mode",
            "read-only",
            "--interval",
            "0",
        )
        assert (
            cli(
                "publish",
                "--verify-readback",
                "--batch",
                r["batch"],
                "--shadow-directory",
                folder / "writer",
            )["readback"]
            == "shadow verified"
        )
        cls.server = subprocess.Popen(
            ["node", "server/start.mjs"],
            cwd=ROOT,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        cls.addClassCleanup(cls.stop_server)
        for _ in range(120):
            try:
                with urlopen(cls.origin, timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise RuntimeError("Dashboard did not start")

    @classmethod
    def stop_server(cls):
        cls.server.terminate()
        cls.server.wait(timeout=8)

    def cookie(self, owner):
        payload = (
            base64.urlsafe_b64encode(
                json.dumps(
                    dict(id=owner, expires=int(time.time() * 1000) + 600000)
                ).encode()
            )
            .rstrip(b"=")
            .decode()
        )
        return (
            payload
            + "."
            + hmac.new(self.key.encode(), payload.encode(), hashlib.sha256).hexdigest()
        )

    def test_isolation(self):
        routes = [
            "/jobs",
            "/jobs/opportunities",
            "/jobs/correspondence",
            "/jobs/runs",
            "/jobs/workspace.js",
            "/jobs/workspace.css",
            "/api/jobs",
            "/api/jobs/audit",
            "/jobs/log",
            "/jobs/search-index.json",
            "/api/jobs/review",
            "/api/jobs/control",
            "/jobs/cache",
            "/api/jobs/evidence/" + ("1" * 64),
        ]
        private_names = b"Example Studio"
        for owner, expected in [(None, 401), ("other-owner", 403)]:
            headers = {"cookie": "jobs_session=" + self.cookie(owner)} if owner else {}
            for route in routes:
                for method in ["GET", "HEAD", "POST"]:
                    with self.assertRaises(HTTPError) as ex:
                        urlopen(
                            Request(self.origin + route, headers=headers, method=method)
                        )
                    self.assertEqual(expected, ex.exception.code, (route, method))
                    self.assertEqual(b"", ex.exception.read())
                    self.assertEqual(
                        "private, no-store, max-age=0",
                        ex.exception.headers["Cache-Control"],
                    )
                    self.assertEqual("no-cache", ex.exception.headers["Pragma"])
                    self.assertEqual(
                        "noindex, nofollow", ex.exception.headers["X-Robots-Tag"]
                    )
                    ex.exception.close()
            for route in [
                "/",
                "/main.js",
                "/main.css",
                "/sitemap.xml",
                "/robots.txt",
                "/private-data/jobs.sqlite",
                "/server/jobs/workspace.mjs",
                "/api/work",
            ]:
                try:
                    r = urlopen(Request(self.origin + route, headers=headers))
                except HTTPError as e:
                    r = e
                with r:
                    self.assertNotIn(private_names, r.read())
        req = Request(
            self.origin + "/api/jobs/control",
            method="POST",
            data=b"{}",
            headers={
                "cookie": "jobs_session=" + self.cookie("test-owner"),
                "Content-Type": "application/json",
                "Origin": "https://example.invalid",
                "X-Jobs-Request": "1",
            },
        )
        with self.assertRaises(HTTPError) as ex:
            urlopen(req)
        self.assertEqual(403, ex.exception.code)
        ex.exception.close()

    def layout(self, page):
        # A visible heading does not prove the navigation has applied its CSS.
        # Wait on the actual theme, then inspect computed targets and contrast.
        expect(page.locator("html")).to_have_css("background-color", "rgb(0, 0, 0)")
        bad = page.evaluate(r"""() => {
          const issues=[];
          if(document.documentElement.scrollWidth>innerWidth)issues.push('Clipped layout');
          const scope=document.querySelector('dialog[open]') || document.body;
          const color=s=>s.match(/[\d.]+/g).map(Number);
          const luminance=rgb=>rgb.slice(0,3).map(x=>{x/=255;return x<=.04045?x/12.92:((x+.055)/1.055)**2.4}).reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);
          for(const e of scope.querySelectorAll('a,button,input,select,textarea,h1,h2,h3,p,span,dt,dd,b,small,label')){
            if(!e.checkVisibility() || e.disabled)continue;
            const r=e.getBoundingClientRect();
            if(e.matches('a,button,input,select,textarea') && (r.height<43.9||r.width<43.9))issues.push('Target '+e.textContent.slice(0,32));
            if(!e.textContent.trim())continue;
            let bg=[0,0,0];
            for(let n=e;n;n=n.parentElement){
              const v=color(getComputedStyle(n).backgroundColor);
              if(v.length===3||v[3]===1){bg=v;break}
            }
            const fg=luminance(color(getComputedStyle(e).color)),back=luminance(bg);
            if((Math.max(fg,back)+.05)/(Math.min(fg,back)+.05)<4.5)issues.push('Contrast '+e.textContent.slice(0,30));
          }
          return issues;
        }""")
        self.assertEqual([], bad)

    def test_workspace(self):
        evidence = os.environ.get("JOBS_BROWSER_EVIDENCE")
        if evidence:
            Path(evidence).mkdir(parents=True, exist_ok=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for width, height in [(1440, 900), (820, 1024), (390, 844)]:
                ctx = browser.new_context(
                    viewport={"width": width, "height": height}, reduced_motion="reduce"
                )
                ctx.add_cookies(
                    [
                        dict(
                            name="jobs_session",
                            value=self.cookie("test-owner"),
                            url=self.origin,
                            httpOnly=True,
                            sameSite="Strict",
                        )
                    ]
                )
                page = ctx.new_page()
                errors = []
                outside = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                responses = []
                def record_response(response):
                    if response.url.startswith(self.origin + "/"):
                        path = response.url.removeprefix(self.origin).partition("?")[0]
                        responses.append((path, response.status))

                page.on("response", record_response)
                page.on(
                    "request",
                    lambda r: (
                        outside.append(r.url)
                        if not r.url.startswith(self.origin + "/")
                        else None
                    ),
                )
                page.goto(self.origin + "/jobs")
                expect(
                    page.get_by_role("heading", name="Needs you", exact=True)
                ).to_be_visible()
                self.layout(page)
                page.keyboard.press("Tab")
                self.assertEqual(
                    "3px",
                    page.evaluate(
                        "getComputedStyle(document.activeElement).outlineWidth"
                    ),
                )
                if evidence:
                    page.screenshot(
                        path=str(Path(evidence) / ("desk-" + str(width) + ".png"))
                    )
                coverage = page.get_by_role("button", name="Coverage · Gaps")
                coverage.focus()
                page.keyboard.press("Enter")
                for state in ("Offline", "Partial", "Stale", "Unknown"):
                    expect(page.get_by_role("dialog")).to_contain_text(state)
                page.get_by_role("button", name="Back", exact=True).click()
                expect(coverage).to_be_focused()
                if width < 760:
                    banner = page.get_by_role("button", name="Source gap", exact=False)
                    banner.focus()
                    page.keyboard.press("Enter")
                    expect(page.get_by_role("dialog")).to_contain_text("Offline")
                    page.keyboard.press("Escape")
                    expect(banner).to_be_focused()
                page.get_by_role("link", name="Jobs", exact=True).click()
                page.get_by_label("State", exact=True).select_option("needs-you")
                self.assertIn("state=needs-you", page.url)
                page.reload()
                expect(page.get_by_label("State", exact=True)).to_have_value(
                    "needs-you"
                )
                button = page.get_by_role("button", name="Details", exact=True).nth(15)
                button.scroll_into_view_if_needed()
                before = page.evaluate("scrollY")
                button.focus()
                page.keyboard.press("Enter")
                expect(page.get_by_role("dialog")).to_be_visible()
                if width < 760:
                    self.assertEqual(
                        width, round(page.get_by_role("dialog").bounding_box()["width"])
                    )
                self.layout(page)
                if evidence:
                    page.screenshot(
                        path=str(Path(evidence) / ("sheet-" + str(width) + ".png"))
                    )
                page.keyboard.press("Escape")
                expect(page.get_by_role("dialog")).not_to_be_visible()
                expect(page.get_by_label("State", exact=True)).to_have_value(
                    "needs-you"
                )
                expect(button).to_be_focused()
                self.assertAlmostEqual(before, page.evaluate("scrollY"), delta=2)
                self.assertTrue(
                    page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                )
                boxes = page.locator(
                    "a:visible,button:visible,select:visible"
                ).evaluate_all(
                    "(xs)=>xs.map(x=>[x.textContent,x.getBoundingClientRect().width,x.getBoundingClientRect().height])"
                )
                self.assertFalse(
                    [(t, w, h) for t, w, h in boxes if w < 43.9 or h < 43.9]
                )
                page.get_by_role(
                    "link",
                    name="Threads" if width < 760 else "Correspondence",
                    exact=True,
                ).click()
                page.get_by_role("button", name="Thread", exact=True).first.click()
                dialog = page.get_by_role("dialog")
                expect(
                    dialog.get_by_role("link", name="Open original message")
                ).to_be_visible()
                dialog.get_by_role("button", name="Review match / split").first.click()
                dialog.get_by_label("Reason", exact=True).fill("Fictional match review")
                dialog.get_by_role("button", name="Preview correction").click()
                expect(
                    dialog.get_by_role("button", name="Save correction")
                ).to_be_visible()
                if width == 390:
                    dialog.get_by_role("button", name="Save correction").click()
                    expect(page.get_by_role("status")).to_have_text("Correction saved")
                dialog.get_by_role("button", name="Back", exact=True).click()
                page.get_by_role("link", name="Runs", exact=True).click()
                try:
                    expect(
                        page.get_by_role("heading", name="Existing Claude")
                    ).to_be_visible()
                except AssertionError as error:
                    raise AssertionError(
                        f"Runs did not render at {width}px; "
                        f"latest responses={responses[-12:]}; script errors={errors}"
                    ) from error
                expect(
                    page.get_by_text("Publish transport unavailable", exact=True)
                ).to_be_visible()
                self.layout(page)
                def read_audit():
                    audit = ctx.request.get(self.origin + "/api/jobs/audit")
                    self.assertEqual(audit.status, 200)
                    return audit.json()

                before_read = read_audit()
                page.reload()
                expect(page.get_by_text("Publish transport unavailable", exact=True)).to_be_visible()
                page.get_by_role("button", name="View audit").click()
                expect(page.get_by_role("dialog")).to_contain_text("staged")
                page.get_by_role("button", name="Back", exact=True).click()
                self.assertEqual(
                    read_audit(), before_read,
                    "Refreshing Runs or reading audit must not start or publish work",
                )
                if width == 390:
                    page.get_by_role("button", name="Run now").click()
                    expect(
                        page.get_by_role("button", name="Pause", exact=True)
                    ).to_be_enabled(timeout=8000)
                    page.get_by_role("button", name="Pause", exact=True).click()
                    expect(
                        page.get_by_role("button", name="Resume", exact=True)
                    ).to_be_enabled(timeout=8000)
                    page.reload()
                    expect(
                        page.get_by_role("button", name="Resume", exact=True)
                    ).to_be_enabled()
                    page.get_by_role("button", name="Resume", exact=True).click()
                    expect(
                        page.get_by_role("button", name="Pause", exact=True)
                    ).to_be_enabled(timeout=8000)
                    page.get_by_role("button", name="Cancel", exact=True).click()
                    expect(page.locator("main")).to_contain_text("Ended", timeout=8000)
                page.get_by_role("link", name="Overview").click()
                expect(page).to_have_url(self.origin + "/#overview")
                expect(
                    page.get_by_role("navigation", name="Main navigation")
                ).to_be_attached()
                page.get_by_role("link", name="Jobs workspace").click()
                expect(page.get_by_role("heading", name="Action desk")).to_be_visible()
                self.assertFalse(errors)
                self.assertFalse(outside)
                ctx.close()
            browser.close()


if __name__ == "__main__":
    unittest.main()
