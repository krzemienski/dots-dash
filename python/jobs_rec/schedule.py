import os
from pathlib import Path
import subprocess


def status():
    executable = "/bin/launchctl"
    if not Path(executable).is_file():
        return "off"
    try:
        result = subprocess.run(
            [executable, "print", f"gui/{os.getuid()}/local.dots-dash.jobs-reconcile"],
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "Unknown"
    if result.returncode == 0:
        return "enabled"
    return "off" if "Could not find service" in result.stderr else "Unknown"
