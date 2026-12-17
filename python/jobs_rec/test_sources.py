import json
import unittest
import test_lifecycle
from test_replay import ROOT


class Faults(unittest.TestCase):
    setUp = test_lifecycle.Lifecycle.setUp
    call = test_lifecycle.Lifecycle.call

    def test_recorded_provider_quota_preserves_pages_and_excludes_otp_drafts(self):
        source = self.folder / "source.json"
        source.write_text(
            json.dumps(
                {
                    "version": 1,
                    "opportunities": [],
                    "communications": [],
                    "coverage": [],
                    "bindings": {},
                }
            )
        )
        base = "/gmail/v1/users/me"
        responses = []

        def record(scope, path, response, cursor=None, status=200):
            responses.append(
                dict(
                    account="Personal Gmail",
                    scope=scope,
                    path=path,
                    cursor=cursor,
                    status=status,
                    response=response,
                )
            )

        for scope in ["Inbox", "Sent", "Archive"]:
            record(scope, base + "/profile", {"emailAddress": "owner@example.test"})
            if scope != "Archive":
                record(scope, base + "/messages", {})
        record(
            "Archive",
            base + "/messages",
            {
                "messages": [{"id": x} for x in ["msg1", "msg2", "msg3"]],
                "nextPageToken": "page2",
            },
        )
        for mid, subject, labels in [
            ("msg1", "Engineering interview", []),
            ("msg2", "Interview verification code", []),
            ("msg3", "Interview schedule", ["DRAFT"]),
        ]:
            record(
                "Archive",
                base + "/messages/" + mid,
                {
                    "id": mid,
                    "threadId": "thread-1",
                    "labelIds": labels,
                    "internalDate": "1795000000000",
                    "payload": {"headers": [{"name": "Subject", "value": subject}]},
                },
            )
        record(
            "Archive",
            base + "/messages",
            {"error": {"errors": [{"reason": "userRateLimitExceeded"}]}},
            "page2",
            403,
        )
        config = self.folder / "pages.json"
        config.write_text(
            json.dumps(
                {
                    "since": "2026-10-03",
                    "until": "2026-12-01",
                    "accounts": {
                        "Personal Gmail": {
                            "email": "owner@example.test",
                            "recorded_at": "2026-11-30T14:00:00Z",
                            "recruiter_addresses": ["talent@example.test"],
                        }
                    },
                    "responses": responses,
                }
            )
        )
        self.call(
            "snapshot",
            "--source",
            source,
            "--provider-pages",
            config,
            "--since",
            "2026-10-03",
            "--until",
            "2026-12-01",
            "--output",
            self.snap,
        )
        s = json.loads(self.snap.read_bytes())
        self.assertFalse(
            any(
                x in self.snap.read_text()
                for x in [
                    "verification code",
                    "Engineering interview",
                    "Interview schedule",
                    "msg2",
                    "msg3",
                ]
            )
        )
        cov = [e["data"] for e in s["events"] if e["kind"] == "coverage"]
        archive = next(
            c
            for c in cov
            if c["scope"] == "Archive" and c["account"] == "Personal Gmail"
        )
        self.assertEqual(
            ("Partial", "quota", "page2", 1),
            (
                archive["status"],
                archive["failure"],
                archive["cursor"],
                archive["pages"],
            ),
        )
        self.assertEqual(1, len(archive["throttle"]))
        self.assertTrue(
            all(c["status"] == "Offline" for c in cov if c["account"] == "LinkedIn")
        )
        self.assertTrue(
            all(
                c["status"] == "Unknown"
                for c in cov
                if c["account"] == "WithAgents Gmail"
            )
        )
        comm = [e["data"] for e in s["events"] if e["kind"] == "communication"]
        self.assertEqual(["msg1"], [c["provider_id"] for c in comm])
        self.assertIn("/u/owner@example.test/", comm[0]["link"])
        before = self.snap.read_bytes()
        source.write_text('{"version":1,"coverage":[{"status":"Covered"}]}')
        self.call(
            "snapshot",
            "--source",
            source,
            "--since",
            "2026-10-03",
            "--until",
            "2026-12-01",
            "--output",
            self.snap,
            ok=False,
        )
        self.assertEqual(before, self.snap.read_bytes())

    def test_verified_milestones_conflicts_and_exact_closure(self):
        raw = json.loads((ROOT / "tests/fixtures/jobs-source.json").read_text())
        role = raw["opportunities"][0]
        message = raw["communications"][0]
        for i, signal in enumerate(["employer acknowledged", "advanced", "advanced"]):
            raw["communications"].append(
                dict(
                    message,
                    provider_id="fact" + str(i),
                    thread_id="receipt",
                    postings=[role["url"]],
                    signal=signal,
                    at="2026-11-0" + str(i + 1) + "T12:00:00Z",
                )
            )
        raw["communications"].append(
            dict(message, provider_id="digest", digest=True, signal="advanced")
        )
        source = self.folder / "signals.json"
        source.write_text(json.dumps(raw))
        self.call(
            "snapshot",
            "--source",
            source,
            "--since",
            "2026-10-03",
            "--until",
            "2026-12-01",
            "--output",
            self.snap,
        )
        v = self.call("reconcile", "--input", self.snap, "--mode", "dry-run")
        o = next(x for x in v["opportunities"] if x["role"] == "Platform Engineer")
        self.assertEqual(("Closed", "candidate withdrew"), (o["state"], o["reason"]))
        self.assertEqual(
            ["submitted", "employer acknowledged", "advanced", "advanced", "closed"],
            [e["signal"] for e in o["timeline"]],
        )
        self.assertEqual(1, v["metrics"]["advanced"])
        self.assertEqual(1, v["metrics"]["employer acknowledged"])
        self.assertIsNone(v["metrics"]["advanced_percent"])
        digest = next(c for c in v["communications"] if c["provider_id"] == "digest")
        self.assertEqual(
            ("notification_only", None), (digest["classification"], digest["signal"])
        )
