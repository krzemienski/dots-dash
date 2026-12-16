"""Only fixed enums and ordinal IDs cross the model boundary."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from model import dump

LABELS = ["possible match", "conflicting evidence", "insufficient evidence"]
SCHEMA = {
    "type": "object",
    "required": ["classification", "confidence"],
    "additionalProperties": False,
    "properties": {
        "classification": {"type": "string", "enum": LABELS},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
    },
}


def suggest(view, binary, model):
    pending = [
        c
        for c in view["communications"]
        if c["opportunity"] is None
        and c["classification"]
        in ("direct", "calendar_confirmed", "calendar_hold_or_proposed")
    ]
    groups = {}
    threads = {}
    for row in view["communications"]:
        thread = threads.setdefault(
            (row["account"], row["thread_id"]),
            {"keys": set(), "directions": set(), "signals": set()},
        )
        thread["keys"].update(tuple(k) for k in row["keys"])
        thread["directions"].add(row["direction"])
        thread["signals"].update(h["signal"] for h in row["history"] if h["signal"])
    for c in pending:
        # Never serialize original IDs, role titles, URLs, headers, bodies or free text.
        thread = threads[(c["account"], c["thread_id"])]
        shape = (
            c["direction"],
            c["classification"],
            min(2, len(thread["keys"])),
            len(thread["directions"]) > 1,
            tuple(sorted(thread["signals"])),
        )
        groups.setdefault(shape, []).append(c["id"])
    reviews = []
    for (direction, kind, count, replied, signals), ids in sorted(groups.items()):
        proposal = None
        with tempfile.TemporaryDirectory(prefix="jobs-classifier-") as tmp:
            folder = Path(tmp)
            schema = folder / "schema.json"
            schema.write_text(dump(SCHEMA))
            output = folder / "result.json"
            flags = [
                binary,
                "-a",
                "never",
                "exec",
                "--ignore-user-config",
                "--ignore-rules",
                "--ephemeral",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "-C",
                tmp,
                "--json",
                "--output-schema",
                str(schema),
                "-o",
                str(output),
                "-m",
                model,
                "-c",
                'web_search="disabled"',
                "-c",
                'shell_environment_policy.inherit="none"',
            ]
            for feature in (
                "shell_tool",
                "unified_exec",
                "apps",
                "plugins",
                "hooks",
                "computer_use",
                "multi_agent",
                "multi_agent_v2",
                "in_app_browser",
                "image_generation",
            ):
                flags += ["--disable", feature]
            # Keep observations out of argv and logs. CLI uses its existing login.
            prompt = (
                "Classify this ambiguous recruiting metadata. Do not use tools. Reply using the schema. "
                + dump(
                    {
                        "direction": direction,
                        "classification": kind,
                        "candidate_count_capped_at_two": count,
                        "both_directions_observed": replied,
                        "verified_signal_types": signals,
                    }
                )
            )
            try:
                proc = subprocess.run(
                    flags + ["-"],
                    input=prompt,
                    cwd=folder,
                    text=True,
                    capture_output=True,
                    timeout=45,
                    env={
                        k: os.environ[k]
                        for k in ("HOME", "PATH", "LANG", "TMPDIR", "SSL_CERT_FILE")
                        if k in os.environ
                    },
                )
                events = [
                    json.loads(line)
                    for line in proc.stdout.splitlines()
                    if line.strip()
                ]
                if (
                    proc.returncode == 0
                    and all(isinstance(e, dict) for e in events)
                    and any(e.get("type") == "turn.completed" for e in events)
                ):
                    r = json.loads(output.read_text())
                    if (
                        isinstance(r, dict)
                        and set(r) == set(SCHEMA["required"])
                        and r["classification"] in LABELS
                        and r["confidence"] in ("low", "medium", "high")
                    ):
                        proposal = r
            except (ValueError, OSError, subprocess.TimeoutExpired):
                pass
        reviews.extend(
            {
                "communication": i,
                "state": "Needs review",
                "proposal": proposal,
                "model": model,
                "adapter": "validated" if proposal else "unavailable",
            }
            for i in ids
        )
    return sorted(reviews, key=lambda r: r["communication"])
