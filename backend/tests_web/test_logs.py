"""System > Logs: reads the journal through journalctl (a fake one here)."""

from __future__ import annotations

import json
import stat

import pytest

LINES = [
    {"__CURSOR": "s=1;i=1", "__REALTIME_TIMESTAMP": "1764331200000000", "PRIORITY": "3",
     "_SYSTEMD_UNIT": "mailfilter-web.service", "SYSLOG_IDENTIFIER": "uvicorn", "_PID": "42", "MESSAGE": "Traceback: boom"},
    {"__CURSOR": "s=1;i=2", "__REALTIME_TIMESTAMP": "1764331201000000", "PRIORITY": "4",
     "_SYSTEMD_UNIT": "postfix@-.service", "SYSLOG_IDENTIFIER": "postfix/smtpd", "_PID": "7",
     "MESSAGE": [119, 97, 114, 110]},  # binary message: "warn"
    {"__CURSOR": "s=1;i=3", "__REALTIME_TIMESTAMP": "1764331202000000", "PRIORITY": "4",
     "_SYSTEMD_UNIT": "mailfilter-backup.service", "SYSLOG_IDENTIFIER": "mailfilterctl", "MESSAGE": "remote slow"},
]


@pytest.fixture
def journal(tmp_path, monkeypatch):
    out = tmp_path / "out.json"
    out.write_text("\n".join(json.dumps(l) for l in LINES) + "\n")
    args = tmp_path / "args"
    fake = tmp_path / "journalctl"
    fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {args}\ncat {out}\n')
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("MF_JOURNALCTL", str(fake))
    return lambda: args.read_text().splitlines()


def test_admin_reads_logs(admin, journal):
    r = admin.get("/api/logs?level=warning&since=1h&source=web&source=postfix&q=a.b")
    assert r.status_code == 200, r.text
    body = r.json()
    assert [e["source"] for e in body["items"]] == ["web", "postfix", "app"]
    assert body["items"][0]["level"] == "error"
    assert body["items"][1]["message"] == "warn"
    assert body["cursor"] == "s=1;i=3"
    args = journal()
    assert args[args.index("-p") + 1] == "0..4"
    assert "postfix@*.service" in args and "rspamd.service" not in args
    assert args[args.index("--grep") + 1] == r"a\.b"


def test_live_tail_and_older(admin, journal):
    assert admin.get("/api/logs?after=s%3D1%3Bi%3D3").status_code == 200
    args = journal()
    assert args[args.index("--after-cursor") + 1] == "s=1;i=3" and "--since" not in args
    assert admin.get("/api/logs?before=1764331200000000").status_code == 200
    args = journal()
    assert args[args.index("--until") + 1] == "@1764331199.999999"


def test_download(admin, journal):
    r = admin.get("/api/logs/download?level=error")
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    assert "ERROR   uvicorn[42]: Traceback: boom" in r.text


def test_bad_input_and_customers(admin, customer, journal):
    assert admin.get("/api/logs?level=nope").status_code == 422
    assert admin.get("/api/logs?source=nope").status_code == 422
    assert admin.get("/api/logs?after=x%20y").status_code == 422
    assert customer.get("/api/logs").status_code == 403
