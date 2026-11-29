import json
from pathlib import Path

import pytest

from mailfilterctl import cli

FAKE = Path(__file__).resolve().parents[2] / "backend/tests_web/fakes/fake-queuectl"


def q(qid, name, sender, rcpt, reason=None):
    return {"queue_name": name, "queue_id": qid, "arrival_time": 1, "message_size": 10, "sender": sender,
            "recipients": [{"address": rcpt, "delay_reason": reason}]}


@pytest.fixture
def mailq(tmp_path, monkeypatch):
    state = tmp_path / "q.json"
    state.write_text(json.dumps({"hold": ["HLD999"], "messages": {}, "queue": [
        q("DEF001", "deferred", "info@klant.nl", "a@gmail.com", "timed out"),
        q("DEF002", "deferred", "shop@rhis.nl", "b@gmail.com", "451 try later"),
        q("ACT003", "active", "shop@rhis.nl", "c@gmail.com"),
    ]}))
    monkeypatch.setenv("FAKE_QUEUE", str(state))
    monkeypatch.setenv("MF_QUEUE_HELPER", str(FAKE))
    return state


def last(state):
    return json.loads(state.read_text())["log"][-1]


def test_list(mailq, capsys):
    assert cli.main(["--json", "queue", "list", "--queue", "deferred"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["total"] == 2 and out["messages"][0]["reason"] == "timed out"
    assert cli.main(["queue", "list"]) == 0
    assert "3 message(s)" in capsys.readouterr().out


def test_delete_deferred_needs_yes_without_terminal(mailq, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert cli.main(["queue", "delete-deferred"]) == 1
    assert "--yes" in capsys.readouterr().err
    assert cli.main(["--json", "queue", "delete-deferred", "--yes"]) == 0
    assert json.loads(capsys.readouterr().out)["deleted"] == 2
    assert last(mailq)[0] == "delete-all-deferred"
    assert json.loads(mailq.read_text())["hold"] == ["HLD999"]


def test_delete_filtered_and_retry(mailq, capsys):
    assert cli.main(["queue", "delete", "--domain", "klant.nl", "--yes"]) == 0
    assert last(mailq) == ["delete-queued", ["DEF001"]]
    assert cli.main(["queue", "delete", "--queue", "all"]) == 1
    assert cli.main(["queue", "retry", "--sender", "shop@"]) == 0
    assert last(mailq) == ["retry", ["DEF002"]]
    assert cli.main(["queue", "retry"]) == 0
    assert last(mailq)[0] == "flush"
