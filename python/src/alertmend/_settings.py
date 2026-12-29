"""Reads the ALERTMEND_* settings, and OpenTelemetry's own OTEL_* ones where those are not set, so the
settings AlertMend's "Connect an app" shows work as they are. The same rules as the Node.js package
(node/lib/settings.js). No OpenTelemetry code here, so it can say what is wrong in any setup."""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit

_SEND = {"both": ("traces", "logs"), "traces": ("traces",), "logs": ("logs",)}


@dataclass
class Settings:
    ok: bool
    #: Why it does not start. Empty when it was turned off on purpose, which needs no message.
    reason: str = ""
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    traces: bool = False
    logs: bool = False
    print_logs: bool = True
    service: str = ""
    version: str = ""
    environment: str = ""
    debug: bool = False


def _off(value: str) -> bool:
    return value.lower() in ("false", "0", "off", "no")


def _on(value: str) -> bool:
    return value.lower() in ("true", "1", "on", "yes")


def is_local(url: str) -> bool:
    """Loopback only: a key sent over plain http to any other host can be read on the way."""
    host = (urlsplit(url).hostname or "").lower()
    return (
        host == "localhost"
        or host.endswith(".localhost")
        or host == "::1"
        or re.fullmatch(r"127\.\d+\.\d+\.\d+", host) is not None
    )


def base_url(value: str) -> str:
    """http(s) base address without a trailing slash or a /v1/traces style path; '' when unusable."""
    try:
        u = urlsplit(value.strip())
        if u.scheme not in ("http", "https") or not u.hostname:
            return ""
        u.port  # noqa: B018  raises for a port that is not a number
    except ValueError:
        return ""
    path = re.sub(r"/v1/(traces|logs|metrics)$", "", u.path.rstrip("/"))
    return f"{u.scheme}://{u.netloc}{path}"


def parse_list(value: str) -> dict[str, str]:
    """OpenTelemetry's list form: `a=1,b=2`, values possibly percent-encoded."""
    out = {}
    for part in value.split(","):
        key, eq, val = part.partition("=")
        if eq and key.strip():
            out[key.strip()] = unquote(val.strip())
    return out


def app_project(start: Path) -> tuple[str, str]:
    """Name and version from the app's own pyproject.toml: the one nearest to where it starts."""
    try:
        import tomllib
    except ImportError:  # Python 3.10
        import tomli as tomllib  # type: ignore[no-redef]
    for folder in [start, *start.parents][:12]:
        try:
            data = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for part in (data.get("project"), (data.get("tool") or {}).get("poetry")):
            if isinstance(part, dict) and (part.get("name") or part.get("version")):
                return str(part.get("name") or "").strip(), str(part.get("version") or "").strip()
    return "", ""


def _app_dir() -> Path:
    """The folder of `python shop/app.py`; for gunicorn and the like, the folder it is started in."""
    cwd = Path.cwd()
    entry = sys.argv[0] if getattr(sys, "argv", None) else ""
    if entry.endswith(".py"):
        script = (cwd / entry).resolve()
        if script.is_file() and "site-packages" not in script.parts:
            return script.parent
    return cwd


def read_settings(env: Mapping[str, str] | None = None, app_dir: Path | None = None) -> Settings:
    source = os.environ if env is None else env

    def get(name: str) -> str:
        return (source.get(name) or "").strip()

    if _off(get("ALERTMEND_ENABLED")):
        return Settings(ok=False)

    # Through AlertMend's agent (or an OpenTelemetry collector) next to the app, which holds the key
    # itself; otherwise straight to AlertMend with a key.
    via_agent = bool(get("ALERTMEND_AGENT_URL"))
    if via_agent:
        name = "ALERTMEND_AGENT_URL"
    elif get("ALERTMEND_URL") or not get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        name = "ALERTMEND_URL"
    else:
        name = "OTEL_EXPORTER_OTLP_ENDPOINT"
    url = base_url(get(name))
    if not url:
        return Settings(
            ok=False,
            reason=f"{name} is not a valid http or https address." if get(name) else "ALERTMEND_URL is not set.",
        )

    key = re.sub(r"^Bearer\s+", "", get("ALERTMEND_KEY"), flags=re.IGNORECASE)
    if re.search(r"\s", key):
        return Settings(ok=False, reason="ALERTMEND_KEY has a space or line break in it.")
    headers = {} if via_agent else parse_list(get("OTEL_EXPORTER_OTLP_HEADERS"))
    if key:
        headers = {k: v for k, v in headers.items() if k.lower() != "authorization"}
        headers["Authorization"] = f"Bearer {key}"
    # An OTEL_* address may well be a collector that needs no key; AlertMend's own always does.
    has_key = any(h.lower() == "authorization" for h in headers)
    if name == "ALERTMEND_URL" and not has_key:
        return Settings(ok=False, reason="ALERTMEND_KEY is not set.")
    if has_key and url.startswith("http:") and not is_local(url) and not _on(get("ALERTMEND_ALLOW_INSECURE")):
        return Settings(
            ok=False,
            reason=f"{name} uses http, which would send the key unencrypted. "
            "Use https, or set ALERTMEND_ALLOW_INSECURE=true if this network is trusted.",
        )

    # The agent already collects what the app prints, so logs sent from here as well would be stored twice.
    wanted = get("ALERTMEND_SEND").lower()
    if wanted and wanted not in _SEND:
        return Settings(ok=False, reason="ALERTMEND_SEND must be both, traces or logs.")
    send = _SEND[wanted or ("traces" if via_agent else "both")]
    if not wanted:
        send = tuple(s for s in send if get(f"OTEL_{s.upper()}_EXPORTER").lower() != "none")
        if not send:
            return Settings(
                ok=False,
                reason="OTEL_TRACES_EXPORTER and OTEL_LOGS_EXPORTER are both none, so there is nothing to send.",
            )

    resource = parse_list(get("OTEL_RESOURCE_ATTRIBUTES"))
    project_name, project_version = app_project(app_dir or _app_dir())
    return Settings(
        ok=True,
        url=url,
        headers=headers,
        traces="traces" in send,
        logs="logs" in send,
        print_logs=not _off(get("ALERTMEND_CONSOLE_LOGS")),
        service=get("ALERTMEND_SERVICE")
        or get("OTEL_SERVICE_NAME")
        or resource.get("service.name")
        or project_name
        or "python-app",
        version=get("ALERTMEND_VERSION") or resource.get("service.version") or project_version,
        environment=get("ALERTMEND_ENV")
        or resource.get("deployment.environment")
        or resource.get("deployment.environment.name")
        or "production",
        debug=bool(get("ALERTMEND_DEBUG")) and not _off(get("ALERTMEND_DEBUG")),
    )
