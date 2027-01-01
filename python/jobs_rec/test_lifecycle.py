import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from test_replay import ROOT, CLI


class Lifecycle(unittest.TestCase):
    def call(self, *args, ok=True):
        cmd = subprocess.run([CLI, *args], env=self.env, capture_output=True, text=True)
        if ok:
            self.assertEqual(0, cmd.returncode, cmd.stderr)
            return json.loads(cmd.stdout)
        self.assertNotEqual(0, cmd.returncode)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.snap = self.folder / "s.json"
        self.env = dict(
            os.environ,
            JOBS_DB=str(self.folder / "jobs.db"),
            JOBS_OWNER_ID="fixture-owner",
            JOBS_CLAUDE_DIR=str(self.folder / "observed"),
        )
        self.call(
            "snapshot",
            "--source",
            ROOT / "tests/fixtures/jobs-source.json",
            "--since",
            "2026-10-03",
            "--until",
            "2026-12-01",
            "--output",
            self.snap,
        )
        self.worker = [
            "supervise",
            "--job",
            "jobs-reconcile",
            "--mode",
            "read-only",
            "--ttl",
            "1",
            "--interval",
            "0.12",
        ]

    def poll(self, fn):
        for _ in range(90):
            value = fn()
            if value:
                return value
            time.sleep(0.04)
        self.fail("Timed out waiting for worker acknowledgment")

    @staticmethod
    def reap(child):
        if child.poll() is None:
            child.kill()
            child.communicate(timeout=5)

    def test_contention_checkpoint_restart_cancel(self):
        observed = Path(self.env["JOBS_CLAUDE_DIR"])
        observed.mkdir()
        transcript = observed / "fixture.jsonl"
        transcript.write_text(
            '{"type":"system","subtype":"session_end","cwd":"/fixture/jobs","timestamp":"2026-12-01T12:00:00Z"}\n'
        )
        self.env["JOBS_DESKTOP"] = "/fixture/jobs"
        baseline = transcript.read_bytes()
        p = subprocess.Popen(
            [CLI, *self.worker, "--input", self.snap],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.reap, p)
        rid = self.poll(
            lambda: next(
                (
                    r["id"]
                    for r in self.call("view")["runs"]
                    if r["state"] == "Running" and r["checkpoint"] > 0
                ),
                None,
            )
        )
        self.call(*self.worker, "--input", self.snap, ok=False)
        receipt = self.call(
            "control", "pause", "--run", rid, "--request", "first-pause"
        )
        self.assertIsNone(receipt["ack"])
        self.poll(
            lambda: self.call("control", "status", "--run", rid)["state"] == "Paused"
        )
        before = self.call("control", "status", "--run", rid)
        time.sleep(0.22)
        self.assertEqual(
            before["checkpoint"],
            self.call("control", "status", "--run", rid)["checkpoint"],
        )
        p.kill()
        p.communicate(timeout=4)  # This test owns this specific subprocess handle.
        time.sleep(1.15)
        self.assertEqual(
            "Unknown", self.call("control", "status", "--run", rid)["state"]
        )
        self.call("control", "resume", "--run", rid)
        q = subprocess.Popen(
            [CLI, *self.worker, "--run", rid],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.reap, q)
        self.poll(
            lambda: (
                self.call("control", "status", "--run", rid)["checkpoint"]
                > before["checkpoint"]
            )
        )
        self.call("control", "cancel", "--run", rid, "--request", "cancel-1")
        out, err = q.communicate(timeout=5)
        self.assertEqual(q.returncode, 0, err)
        self.assertEqual("Ended", json.loads(out)["state"])
        self.assertTrue(
            self.call("control", "cancel", "--run", rid, "--request", "cancel-1")["ack"]
        )
        self.assertEqual("Ended", self.call("view")["claude"]["state"])
        self.assertEqual(baseline, transcript.read_bytes())
        events = self.call("audit")
        self.assertEqual(4, sum(e["action"] == "acknowledged" for e in events))

    def test_owner_correction_resolves_queue_and_replays_receipt(self):
        run = self.call(
            "supervise",
            "--job",
            "jobs-reconcile",
            "--mode",
            "read-only",
            "--interval",
            "0",
            "--input",
            self.snap,
        )
        target = self.folder / "local-shadow"
        self.call(
            "publish",
            "--batch",
            run["batch"],
            "--verify-readback",
            "--shadow-directory",
            target,
        )
        before = self.call("view")
        role = next(
            o for o in before["view"]["opportunities"] if o["state"] == "Needs you"
        )
        payload = {
            "operation": "decision-receipt",
            "batch": before["batch"],
            "target": role["id"],
            "kind": "state",
            "value": "candidate withdrew",
            "reason": "Owner verified withdrawal",
        }

        def request(preview):
            return subprocess.run(
                [CLI, "review"],
                env=self.env,
                input=json.dumps(dict(payload, preview=preview)),
                capture_output=True,
                text=True,
            )

        self.assertNotEqual(0, request(False).returncode)
        self.assertIn("preview", json.loads(request(True).stdout))
        self.assertTrue(json.loads(request(False).stdout)["saved"])
        self.assertTrue(json.loads(request(False).stdout)["saved"])
        after = self.call("view")
        fixed = next(o for o in after["view"]["opportunities"] if o["id"] == role["id"])
        self.assertEqual(
            ("Closed", "candidate withdrew", None),
            (fixed["state"], fixed["reason"], fixed["action"]),
        )
        self.assertEqual(role["timeline"], fixed["timeline"][:-1])
        self.assertEqual(
            1, sum(r["action"] == "owner correction" for r in self.call("audit"))
        )
        self.assertEqual(
            "shadow verified",
            self.call(
                "publish",
                "--batch",
                after["batch"],
                "--verify-readback",
                "--shadow-directory",
                target,
            )["readback"],
        )

    def test_shadow_writer_fault_retains_verified_baseline(self):
        def run():
            return self.call(
                "supervise",
                "--job",
                "jobs-reconcile",
                "--mode",
                "read-only",
                "--input",
                self.snap,
                "--interval",
                "0",
            )["batch"]

        first = run()
        target = self.folder / "writer"

        def publish(b, path):
            return self.call(
                "publish", "--batch", b, "--verify-readback", "--shadow-directory", path
            )

        self.assertEqual("shadow verified", publish(first, target)["readback"])
        self.assertEqual(0, publish(first, target)["changed"])
        body = json.loads((ROOT / "tests/fixtures/jobs-source.json").read_text())
        body["opportunities"][0]["role"] = "Updated baseline role"
        new = self.folder / "s2.json"
        new.write_text(json.dumps(body))
        self.call(
            "snapshot",
            "--source",
            new,
            "--since",
            "2026-10-03",
            "--until",
            "2026-12-01",
            "--output",
            self.snap,
        )
        second = run()
        self.assertNotEqual(first, second)
        bad = self.folder / "broken"
        bad.touch()
        self.assertEqual("shadow unconfirmed", publish(second, bad)["readback"])
        (target / (second + ".json")).write_text("{}")
        self.assertEqual("shadow unconfirmed", publish(second, target)["readback"])
        self.assertEqual(first, self.call("view")["batch"])
        self.assertEqual(
            "outbox",
            self.call("publish", "--batch", second, "--verify-readback")["readback"],
        )
        new.write_text("{bad")
        self.call(
            "snapshot",
            "--source",
            new,
            "--since",
            "2026-10-03",
            "--until",
            "2026-12-01",
            "--output",
            self.snap,
            ok=False,
        )
        self.assertEqual(first, self.call("view")["batch"])
        self.env["JOBS_OWNER_ID"] = "wrong"
        self.call("view", ok=False)
