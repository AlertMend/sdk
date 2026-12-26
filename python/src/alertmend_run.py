"""alertmend-run: starts a Python app with AlertMend in it, without a change to its code.

`alertmend-run gunicorn shop.wsgi` puts a folder with a sitecustomize.py first on PYTHONPATH, which every
Python process reads as it starts, and then becomes the given command. Kept outside the alertmend package,
because importing that starts it, and this process is not the app.
"""

from __future__ import annotations

import os
import shutil
import sys

USAGE = "Usage: alertmend-run <command that starts your app>\nExample: alertmend-run python app.py"


def main() -> int:
    command = sys.argv[1:]
    if not command or command[0] in ("-h", "--help"):
        print(USAGE, file=sys.stdout if command else sys.stderr)
        return 0 if command else 2
    program = shutil.which(command[0])
    if not program:
        print(f"[alertmend] Command not found: {command[0]}", file=sys.stderr)
        return 127
    autoload = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alertmend", "autoload")
    others = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p and p != autoload]
    os.environ["PYTHONPATH"] = os.pathsep.join([autoload, *others])
    # The same process goes on as the app, so sitecustomize.py knows whether it is the app itself that starts.
    os.environ["ALERTMEND_RUN_PID"] = str(os.getpid())
    if os.name == "nt":
        import subprocess

        return subprocess.call([program, *command[1:]])
    os.execv(program, command)
    return 0


if __name__ == "__main__":
    sys.exit(main())
