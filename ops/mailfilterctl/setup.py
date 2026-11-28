"""First-time setup in the web interface (Proxmox LXC template and a fresh `install.sh`).

The installer without options (or the template's first boot) only installs the software,
the database and the web interface, and opens the setup wizard on http://<server>:8080/
(login admin / Mailfilter). Two marker files in /etc/mailfilter keep track:

* ``setup-install-pending``: the mail services are not set up yet. ``setup install``
  runs the full installer with what the wizard chose (server name, web access) as a
  background job with live progress, then removes it.
* ``setup-wizard-pending``: the wizard is open (port 8080 stays reachable).
  ``setup finish`` removes it, closes port 8080 and the first password.
"""
import os
import re
import subprocess

from . import paths, web
from .util import CtlError, run, stream
from .web import _env

MARKER = "setup-wizard-pending"
INSTALL_MARKER = "setup-install-pending"
FQDN = re.compile(r"^(?=.{4,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")
EMAIL = re.compile(r"^[^@\s\"'<>]{1,64}@[a-z0-9.-]+\.[a-z]{2,}$")


def container() -> str:
    """'lxc', 'docker', ... or '' on a real or virtual machine."""
    try:
        p = subprocess.run(["systemd-detect-virt", "--container"], capture_output=True, text=True, timeout=5)
        name = p.stdout.strip()
        return "" if p.returncode != 0 or name == "none" else name
    except (OSError, subprocess.TimeoutExpired):
        return ""


def show() -> dict:
    e = _env()
    pending = (paths.etc() / MARKER).exists()
    install = (paths.etc() / INSTALL_MARKER).exists()
    return {
        "pending": pending,
        # install: mail services not set up yet; configure: set up, wizard still open; done
        "phase": "install" if install else ("configure" if pending else "done"),
        "hostname": e.get("MF_HOSTNAME", ""),
        "admin_email": e.get("MF_ADMIN_EMAIL", ""),
        "ipv4": e.get("MF_PUBLIC_V4", ""),
        "ipv6": e.get("MF_PUBLIC_V6", ""),
        "web_url": e.get("MF_WEB_URL", ""),
        "web_mode": e.get("MF_WEB_MODE", "public"),
        "web": web.show(),
        "container": container(),
    }


def validate(params: dict) -> dict:
    host = str(params.get("hostname") or "").strip().lower().rstrip(".")
    email = str(params.get("admin_email") or "").strip().lower()
    if not FQDN.match(host):
        raise CtlError(f"Use a full host name such as mailfilter01.example.nl, not '{host}'")
    if host.endswith((".localdomain", ".local", ".localhost")):
        raise CtlError("Use the real host name that the internet will see, not a .local name")
    if not EMAIL.match(email):
        raise CtlError(f"Not a valid e-mail address: {email}")
    return {"hostname": host, "admin_email": email}


def validate_install(params: dict) -> dict:
    out = validate(params)
    out["web"] = web.validate(params.get("web") or {"mode": "internal"})
    return out


def _installer(args: list[str]) -> list[str]:
    if os.environ.get("MF_SETUP_CMD"):
        return os.environ["MF_SETUP_CMD"].split() + args
    return ["bash", str(paths.source() / "install" / "install.sh"), *args]


def _run_installer(args: list[str], log, step, detail=None, timeout: int = 3600) -> None:
    """Runs the installer with live progress: its steps become the job's steps,
    and every line goes into the job log (shown live on the setup page)."""
    def on_line(line: str) -> None:
        for marker, kind in (("@@STEP@@ ", "step"), ("@@OK@@ ", "ok"), ("@@INFO@@ ", "info"),
                             ("@@WARN@@ ", "warn"), ("@@FAIL@@ ", "fail")):
            if line.startswith(marker):
                text = line[len(marker):]
                if kind == "step":
                    if step:
                        step(text, "install", title=text)
                    else:
                        log(f"== {text}")
                    return
                log({"ok": "  ✓ ", "info": "    ", "warn": "  ! ", "fail": "  ✗ "}[kind] + text)
                if detail and kind in ("ok", "info", "warn"):
                    detail(text, warn=kind == "warn")
                return
        log(f"    {line}")

    log(f"$ {' '.join(_installer(args))}")
    stream(_installer(args), on_line, timeout=timeout, env={**os.environ, "MF_PROGRESS": "1", "TERM": "dumb"})


def install(params: dict, log=print, step=None, detail=None) -> dict:
    """The full install with what the wizard chose: mail services, resolver, certificates,
    firewall and the chosen web access. Port 8080 stays open until ``setup finish``."""
    p = validate_install(params)
    args = ["--non-interactive", "--hostname", p["hostname"], "--admin-email", p["admin_email"],
            "--web-mode", *web.command(p["web"])[3:]]
    _run_installer(args, log, step, detail)
    return {"message": f"Installed as {p['hostname']}", **show()}


def apply(params: dict, log=print, step=None) -> dict:
    """Re-runs the installer with a new server name and admin address (after the setup)."""
    p = validate(params)
    if step:
        step(f"Setting the server name to {p['hostname']}", "setup_server")
    args = ["--reconfigure", "--hostname", p["hostname"], "--admin-email", p["admin_email"]]
    run(_installer(args), timeout=3600, log=log)
    return {"message": f"Server name: {p['hostname']}", **show()}


def finish(log=print) -> dict:
    """Closes the wizard: port 8080 closes and the first password is removed from disk
    and from the console of the Proxmox template."""
    if (paths.etc() / INSTALL_MARKER).exists():
        raise CtlError("Install the mail services first (the Install step of the setup wizard)")
    for name in (MARKER, "initial-admin-password", "initial-admin-login"):
        try:
            (paths.etc() / name).unlink()
        except FileNotFoundError:
            pass
    issue = paths.source() / "appliance" / "issue.sh"
    if (paths.etc() / "appliance").exists() and issue.exists():
        run(["bash", str(issue)], check=False, timeout=30)
    # Caddy and the firewall again, without the wizard's port 8080. A few seconds later, so
    # the browser that asked (on port 8080) still gets its answer before Caddy restarts.
    if os.environ.get("MF_WEB_ACCESS_CMD"):
        run(os.environ["MF_WEB_ACCESS_CMD"].split() + ["--refresh"], timeout=300, log=log, check=False)
    else:
        run(["systemd-run", "--quiet", "--collect", "--on-active=5", "--unit=mailfilter-setup-close",
             "bash", str(paths.source() / "install" / "web-access.sh"), "--refresh"], timeout=30, log=log, check=False)
    return {"message": "Setup finished", **show()}
