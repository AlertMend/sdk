from __future__ import annotations

from pathlib import Path

import pytest

from alertmend._settings import base_url, read_settings

APPS = Path(__file__).parent / "apps"
OK = {"ALERTMEND_URL": "https://gw.example.com", "ALERTMEND_KEY": "k1"}
# The block AlertMend's "Connect an app" screen gives, as it is.
SCREEN = {
    "OTEL_EXPORTER_OTLP_ENDPOINT": "https://gw.example.com",
    "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
    "OTEL_EXPORTER_OTLP_HEADERS": "Authorization=Bearer k1",
    "OTEL_SERVICE_NAME": "a-1",
    "OTEL_RESOURCE_ATTRIBUTES": "deployment.environment=staging,alertmend.app=a-1",
    "OTEL_TRACES_EXPORTER": "otlp",
    "OTEL_LOGS_EXPORTER": "otlp",
    "OTEL_METRICS_EXPORTER": "none",
}


def read(env, folder=APPS):
    return read_settings(env, folder)


def test_a_key_and_an_address_are_enough():
    s = read(OK)
    assert (s.ok, s.url, s.headers, s.traces, s.logs) == (
        True,
        "https://gw.example.com",
        {"Authorization": "Bearer k1"},
        True,
        True,
    )
    assert (s.service, s.version, s.environment) == ("checkout", "2.3.1", "production")


def test_name_without_a_pyproject_and_from_poetry(tmp_path):
    assert read(OK, tmp_path).service == "python-app"
    (tmp_path / "pyproject.toml").write_text('[tool.poetry]\nname = "billing"\nversion = "4"\n')
    (tmp_path / "src").mkdir()
    assert (read(OK, tmp_path / "src").service, read(OK, tmp_path / "src").version) == ("billing", "4")
    (tmp_path / "src" / "pyproject.toml").write_text("not toml [")
    assert read(OK, tmp_path / "src").service == "billing"


@pytest.mark.parametrize(
    "env, why",
    [
        ({}, "ALERTMEND_URL is not set"),
        ({"ALERTMEND_URL": "gw.example.com", "ALERTMEND_KEY": "k"}, "not a valid http or https address"),
        ({"ALERTMEND_URL": "http://h:port", "ALERTMEND_KEY": "k"}, "not a valid http or https address"),
        ({"ALERTMEND_URL": OK["ALERTMEND_URL"]}, "ALERTMEND_KEY is not set"),
        ({**OK, "ALERTMEND_KEY": "sec ret"}, "space or line break"),
        ({**OK, "ALERTMEND_SEND": "metrics"}, "both, traces or logs"),
        ({**SCREEN, "OTEL_TRACES_EXPORTER": "none", "OTEL_LOGS_EXPORTER": "none"}, "nothing to send"),
        ({**OK, "ALERTMEND_ENABLED": "false"}, ""),
    ],
)
def test_what_is_wrong_is_named_without_the_key(env, why):
    s = read(env)
    assert not s.ok
    assert why in s.reason if why else s.reason == ""
    assert "sec" not in s.reason


def test_traces_or_logs_alone():
    assert [(s.traces, s.logs) for s in (read({**OK, "ALERTMEND_SEND": x}) for x in ("traces", "Logs"))] == [
        (True, False),
        (False, True),
    ]


def test_through_the_agent_no_key_is_needed_and_logs_stay_off():
    agent = {"ALERTMEND_AGENT_URL": "http://localhost:4318"}
    s = read(agent)
    assert (s.ok, s.url, s.traces, s.logs, s.headers) == (True, "http://localhost:4318", True, False, {})
    assert read({**agent, "ALERTMEND_SEND": "both"}).logs
    # A key meant for AlertMend directly is not handed to the agent.
    assert read({**SCREEN, **agent}).headers == {}


def test_the_settings_of_the_connect_an_app_screen_work_as_they_are():
    s = read(SCREEN)
    assert (s.ok, s.url, s.headers, s.traces, s.logs, s.service, s.environment) == (
        True,
        "https://gw.example.com",
        {"Authorization": "Bearer k1"},
        True,
        True,
        "a-1",
        "staging",
    )
    assert read({**SCREEN, "OTEL_EXPORTER_OTLP_HEADERS": "Authorization=Bearer%20k1"}).headers == {
        "Authorization": "Bearer k1"
    }


def test_alertmend_settings_win():
    s = read(
        {
            **SCREEN,
            "ALERTMEND_URL": "https://other.example.com",
            "ALERTMEND_KEY": "k2",
            "ALERTMEND_SEND": "logs",
            "ALERTMEND_ENV": "qa",
            "ALERTMEND_SERVICE": "pay",
            "ALERTMEND_VERSION": "9",
        }
    )
    assert (s.url, s.headers, s.traces, s.service, s.version, s.environment) == (
        "https://other.example.com",
        {"Authorization": "Bearer k2"},
        False,
        "pay",
        "9",
        "qa",
    )
    assert read({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector:4318"}).ok
    assert not read({"ALERTMEND_URL": "https://gw.example.com"}).ok


def test_addresses_are_tidied():
    assert [
        base_url(x)
        for x in (
            "https://gw.example.com/",
            " http://1.2.3.4:14318/v1/traces ",
            "https://x.example.com/otlp/",
            "ftp://x",
            "",
        )
    ] == ["https://gw.example.com", "http://1.2.3.4:14318", "https://x.example.com/otlp", "", ""]
    assert read({**OK, "ALERTMEND_KEY": "Bearer k1"}).headers == {"Authorization": "Bearer k1"}


def test_the_same_settings_as_the_node_module():
    folder = Path(__file__).parents[2]
    names = [
        {w.strip("`") for w in (folder / f / "README.md").read_text().split() if w.startswith("`ALERTMEND_")}
        for f in ("node", "python")
    ]
    assert names[0] == names[1]


def test_a_key_is_never_sent_over_plain_http_except_locally_or_when_allowed():
    s = read({"ALERTMEND_URL": "http://gw.example.com", "ALERTMEND_KEY": "k1"})
    assert not s.ok and "ALERTMEND_URL uses http" in s.reason and "k1" not in s.reason
    assert (
        "OTEL_EXPORTER_OTLP_ENDPOINT uses http"
        in read(
            {
                "OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector:4318",
                "OTEL_EXPORTER_OTLP_HEADERS": "Authorization=Bearer k1",
            }
        ).reason
    )
    for url in ("http://localhost:4318", "http://127.0.0.1:4318", "http://[::1]:4318", "http://otel.localhost"):
        assert read({"ALERTMEND_URL": url, "ALERTMEND_KEY": "k1"}).ok, url
    assert read(
        {"ALERTMEND_URL": "http://gw.example.com", "ALERTMEND_KEY": "k1", "ALERTMEND_ALLOW_INSECURE": "true"}
    ).ok
    assert read({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector:4318"}).ok
