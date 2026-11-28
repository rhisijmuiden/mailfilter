"""mailfilterctl setup: the first-time wizard of the web interface."""
import json

import pytest

from mailfilterctl import cli, setup
from mailfilterctl.util import CtlError


@pytest.fixture
def server(env, tmp_path, monkeypatch):
    etc = env / "etc/mailfilter"
    (etc / "mailfilter.env").write_text("MF_HOSTNAME=mailfilter.localdomain\nMF_ADMIN_EMAIL=admin@example.nl\n"
                                        "MF_PUBLIC_V4=192.168.1.50\nMF_WEB_MODE=internal\nMF_WEB_URL=https://mailfilter.localdomain:8443\n")
    (etc / setup.MARKER).write_text("")
    calls = tmp_path / "calls"
    script = tmp_path / "fake-install.sh"
    script.write_text(f'#!/bin/sh\necho "$@" >> {calls}\n')
    script.chmod(0o755)
    monkeypatch.setenv("MF_SETUP_CMD", str(script))
    return calls


def test_show(server):
    s = setup.show()
    assert s["pending"] is True and s["hostname"] == "mailfilter.localdomain" and s["ipv4"] == "192.168.1.50"


def test_validate():
    assert setup.validate({"hostname": "MF01.Example.nl.", "admin_email": "Me@Example.nl"}) == {
        "hostname": "mf01.example.nl", "admin_email": "me@example.nl"}
    for bad in ({"hostname": "mailfilter", "admin_email": "a@b.nl"}, {"hostname": "mf.localdomain", "admin_email": "a@b.nl"},
                {"hostname": "mf.example.nl", "admin_email": "nope"}, {"hostname": "mf.example.nl;rm -rf", "admin_email": "a@b.nl"},
                {"hostname": "-x.example.nl", "admin_email": "a@b.nl"}):
        with pytest.raises(CtlError):
            setup.validate(bad)


def test_server_runs_installer(server, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(json.dumps({"hostname": "mf01.example.nl", "admin_email": "it@example.nl"})))
    assert cli.main(["--json", "setup", "server", "--stdin"]) == 0
    job = json.loads(capsys.readouterr().out)
    assert job["state"] == "done"
    assert server.read_text().split() == ["--reconfigure", "--hostname", "mf01.example.nl", "--admin-email", "it@example.nl"]
    assert cli.main(["--json", "setup", "server", "hostname=bad"]) == 1


def test_install_shows_live_steps(server, tmp_path, capsys, monkeypatch):
    calls = server
    etc = calls.parent / "root/etc/mailfilter"
    (etc / setup.INSTALL_MARKER).write_text("")
    script = tmp_path / "fake-install.sh"
    script.write_text(f"""#!/bin/sh
echo "$@" >> {calls}
echo "MF_PROGRESS=$MF_PROGRESS" >> {calls}
echo "@@STEP@@ Installing packages (this takes a few minutes)"
echo "Setting up postfix (3.10.1-1) ..."
echo "@@OK@@ Packages installed"
echo "@@STEP@@ Mail server (Postfix)"
echo "@@WARN@@ Postfix uses a temporary self-signed certificate"
rm -f {etc / setup.INSTALL_MARKER}
""")
    script.chmod(0o755)
    monkeypatch.setenv("MF_SETUP_CMD", str(script))
    assert setup.show()["phase"] == "install"
    body = {"hostname": "mf01.example.nl", "admin_email": "it@example.nl",
            "web": {"mode": "internal", "port": 8443, "listen_v4": "192.168.1.50", "listen_v6": "none"}}
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(json.dumps(body)))
    assert cli.main(["--json", "setup", "install", "--stdin"]) == 0
    job = json.loads(capsys.readouterr().out)
    assert job["state"] == "done", job
    args, progress = calls.read_text().splitlines()
    assert args.split() == ["--non-interactive", "--hostname", "mf01.example.nl", "--admin-email", "it@example.nl",
                            "--web-mode", "internal", "--web-port", "8443", "--web-from", "-",
                            "--web-listen-v4", "192.168.1.50", "--web-listen-v6", "none"]
    assert progress == "MF_PROGRESS=1"
    steps = job["steps"]
    assert [s["params"]["title"] for s in steps] == ["Installing packages (this takes a few minutes)", "Mail server (Postfix)"]
    assert steps[0]["detail"] == "Packages installed"
    assert steps[1]["warnings"] == ["Postfix uses a temporary self-signed certificate"]
    from mailfilterctl import jobs
    assert "Setting up postfix" in jobs.log_text(job["id"])
    assert setup.show()["phase"] == "configure"


def test_install_refuses_bad_web_settings(server, capsys):
    body = {"hostname": "mf01.example.nl", "admin_email": "it@example.nl", "web": {"mode": "internal", "listen_v4": "2001:db8::1"}}
    with pytest.raises(CtlError):
        setup.validate_install(body)
    body["web"] = {"mode": "internal", "listen_v4": "none", "listen_v6": "none"}
    with pytest.raises(CtlError):
        setup.validate_install(body)


def test_finish_waits_for_the_install(server, capsys):
    etc = server.parent / "root/etc/mailfilter"
    (etc / setup.INSTALL_MARKER).write_text("")
    assert cli.main(["--json", "setup", "finish"]) == 1
    assert "Install the mail services first" in capsys.readouterr().out
    assert setup.show()["pending"] is True


def test_finish(server, tmp_path, capsys, monkeypatch):
    refresh = tmp_path / "refresh"
    script = tmp_path / "fake-web-access.sh"
    script.write_text(f'#!/bin/sh\necho "$@" > {refresh}\n')
    script.chmod(0o755)
    monkeypatch.setenv("MF_WEB_ACCESS_CMD", str(script))
    assert cli.main(["--json", "setup", "finish"]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "done"
    assert setup.show()["pending"] is False and setup.show()["phase"] == "done"
    assert refresh.read_text().split() == ["--refresh"]
    assert cli.main(["--json", "setup", "finish"]) == 0
