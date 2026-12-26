"""Read by every Python process that alertmend-run starts, and by the ones those start in turn."""

import os
import sys


def _start():
    # A helper process of multiprocessing that never runs the app's code.
    if any("multiprocessing.resource_tracker" in a for a in getattr(sys, "orig_argv", [])):
        return
    try:
        import alertmend  # noqa: F401
    except ImportError as e:
        # Other Pythons that the app starts (a system script) do not have the package, which is fine.
        if os.environ.get("ALERTMEND_RUN_PID") == str(os.getpid()):
            sys.stderr.write(f"[alertmend] Not started: install alertmend for {sys.executable} as well ({e}).\n")
    except Exception as e:
        sys.stderr.write(f"[alertmend] Not started: {e}\n")


def _next_sitecustomize():
    """This file hides a sitecustomize.py that the Python installation may have of its own."""
    here = os.path.dirname(os.path.abspath(__file__))
    ours = sys.modules.pop("sitecustomize", None)
    path = list(sys.path)
    sys.path[:] = [p for p in path if os.path.abspath(p) != here]
    try:
        import sitecustomize  # noqa: F401
    except ImportError as e:
        if e.name != "sitecustomize":
            raise
        if ours is not None:
            sys.modules["sitecustomize"] = ours


# The installation's own first: it may add the folder that alertmend is installed in.
try:
    _next_sitecustomize()
finally:
    _start()
