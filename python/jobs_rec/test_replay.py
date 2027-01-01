import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "bin/jobs-rec"


class Replay(unittest.TestCase):
    def test_replay_keeps_roles_separate_and_holds_out_of_booked(self):
        with tempfile.TemporaryDirectory() as directory:
            snap = Path(directory) / "snapshot.json"
            subprocess.run(
                [
                    CLI,
                    "snapshot",
                    "--since",
                    "2026-10-03",
                    "--until",
                    "2026-12-01",
                    "--source",
                    ROOT / "tests/fixtures/jobs-source.json",
                    "--output",
                    snap,
                ],
                check=True,
            )
            args = [CLI, "reconcile", "--input", snap, "--mode", "dry-run"]
            first = subprocess.check_output(args)
            self.assertEqual(first, subprocess.check_output(args))
            view = json.loads(first)
            self.assertEqual(3, len(view["opportunities"]))
            self.assertEqual(1, view["metrics"]["submitted"])
            self.assertEqual(0, view["metrics"]["interview booked"])
            self.assertEqual(2, len(view["communications"]))
            self.assertIsNone(view["metrics"]["advanced_percent"])


    def test_cli_keeps_ambiguous_items_when_codex_output_is_not_an_object(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            fixture = json.loads((ROOT / "tests/fixtures/jobs-source.json").read_text())
            fixture["communications"][0]["postings"] = []
            source = folder / "source.json"
            source.write_text(json.dumps(fixture))
            snapshot = folder / "snapshot.json"
            advice = folder / "advice.json"
            binary = folder / "codex-fixture"
            env = dict(os.environ, JOBS_OWNER_ID="fixture-owner", JOBS_CODEX=str(binary))
            subprocess.run(
                [
                    CLI,
                    "snapshot",
                    "--since",
                    "2026-10-03",
                    "--until",
                    "2026-12-01",
                    "--source",
                    source,
                    "--output",
                    snapshot,
                ],
                check=True,
                capture_output=True,
                env=env,
            )
            for events, result, expected in (
                ([None, {"type": "turn.completed"}], {}, "unavailable"),
                ([{"type": "turn.completed"}], [[]], "unavailable"),
                (
                    [{"type": "turn.completed"}],
                    {"classification": "insufficient evidence", "confidence": "low"},
                    "validated",
                ),
            ):
                with self.subTest(events=events, result=result):
                    binary.write_text(
                        "#!/usr/bin/env python3\nimport pathlib, sys\n"
                        "sys.stdin.read()\n"
                        f"pathlib.Path(sys.argv[sys.argv.index('-o') + 1]).write_text({json.dumps(result)!r})\n"
                        f"print({chr(10).join(json.dumps(event) for event in events)!r})\n"
                    )
                    binary.chmod(0o700)
                    view = json.loads(
                        subprocess.check_output(
                            [
                                CLI, "reconcile", "--input", snapshot, "--mode",
                                "dry-run", "--advice-output", advice,
                            ],
                            env=env,
                        )
                    )
                    self.assertEqual(1, len(view["reviews"]))
                    self.assertEqual("Needs review", view["reviews"][0]["state"])
                    [judgment] = json.loads(advice.read_text())
                    self.assertEqual(expected, judgment["adapter"])
                    self.assertEqual(
                        result if expected == "validated" else None, judgment["proposal"]
                    )


if __name__ == "__main__":
    unittest.main()
