import json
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


if __name__ == "__main__":
    unittest.main()
