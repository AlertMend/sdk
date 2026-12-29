from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest
from receiver import Receiver

APPS = Path(__file__).parent / "apps"
BIN = Path(sys.executable).parent
RUN = [str(BIN / "alertmend-run")]
PYTHON = [sys.executable]


def environment(extra):
    return {
        "PATH": f"{BIN}{os.pathsep}{os.environ['PATH']}",
        "HOME": os.environ["HOME"],
        "PYTHONUNBUFFERED": "1",
        **extra,
    }


def run(command, env, *, cwd=APPS, timeout=40):
    """Runs an app until it ends by itself."""
    began = time.monotonic()
    p = subprocess.run(
        [str(c) for c in command], cwd=cwd, env=environment(env), capture_output=True, text=True, timeout=timeout
    )
    return SimpleNamespace(code=p.returncode, out=p.stdout, err=p.stderr, seconds=time.monotonic() - began)


def serve(command, env, paths=("/orders/7",), *, cwd=APPS, stop=signal.SIGTERM):
    """Starts a server, calls it from here, stops it as Kubernetes would, and returns its output."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    command = [str(c).replace("{port}", str(port)) for c in command]
    p = subprocess.Popen(
        command,
        cwd=cwd,
        env=environment(env),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    status = []
    try:
        for _ in range(200):
            if p.poll() is not None:
                break
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        for path in paths:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=20) as r:
                    status.append(r.status)
            except urllib.error.HTTPError as e:
                status.append(e.code)
        p.send_signal(stop)
        out, _ = p.communicate(timeout=30)
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return SimpleNamespace(code=p.returncode, out=out, status=status)


@pytest.fixture
def receiver():
    r = Receiver()
    r.env = {"ALERTMEND_URL": r.url, "ALERTMEND_KEY": "test-key"}
    yield r
    r.close()


def has(program):
    return shutil.which(program, path=f"{BIN}") is not None
