"""Open the Herdr session popup from a plugin action."""

from __future__ import annotations

import os
import subprocess
import sys


def main() -> int:
    herdr = os.environ.get("HERDR_BIN_PATH") or "herdr"
    try:
        result = subprocess.run(
            [
                herdr,
                "plugin",
                "pane",
                "open",
                "--plugin",
                "herdr.session",
                "--entrypoint",
                "menu",
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except OSError as exc:
        sys.stderr.write(f"herdr session menu: cannot run {herdr}: {exc}\n")
        return 1
    except subprocess.TimeoutExpired:
        sys.stderr.write("herdr session menu: timed out opening popup\n")
        return 1
    if result.returncode != 0:
        sys.stderr.write(result.stderr or result.stdout or "cannot open popup\n")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
