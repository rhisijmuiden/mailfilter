"""Command line interface. Add --json to any command for machine-readable output (used by the web app)."""
import argparse
import json
import os
import sys

from . import archive, backup, events, firewall, jobs, remote, setup, snmp, system, tasks, web
from . import queue as queue_mod
from .util import CtlError, human_size


def _job_update(job: jobs.Job) -> dict:
    p = job.params
    return system.apply(p.get("branch"), backup=p.get("backup", True), log=job.log, step=job.step)


def _job_backup(job: jobs.Job) -> dict:
    p = job.params
    result = backup.create(p.get("type", "auto"), label=p.get("label", ""), log=job.log, step=job.step)
    if remote.config()["enabled"]:
        # A failing remote copy must not turn a good local backup into a failed job:
        # report it in the result and as its own event (alerts listen to remote.failed).
        bid = result["backup"]["id"]
        try:
            r = remote.sync(log=job.log, step=job.step)
            result["remote"] = {"ok": True, **r}
            events.emit("remote.succeeded", True, r["message"], log=job.log, backup=bid)
        except CtlError as e:
            job.log(f"Remote copy failed: {e}")
            job.step(f"Remote copy failed: {e}", "remote_failed", error=str(e))
            result["remote"] = {"ok": False, "error": str(e)}
            result["message"] += "; remote copy failed"
            events.emit("remote.failed", False, str(e), log=job.log, backup=bid)
    return result


def _job_restore(job: jobs.Job) -> dict:
    p = job.params
    fn = remote.restore_from_remote if p.get("remote") else backup.restore
    return fn(p["id"], components=p.get("components"), safety_backup=p.get("safety_backup", True),
              log=job.log, step=job.step)


def _job_remote_sync(job: jobs.Job) -> dict:
    return remote.sync(log=job.log, step=job.step)


def _job_web(job: jobs.Job) -> dict:
    return web.apply(job.params, log=job.log, step=job.step)


def _job_setup(job: jobs.Job) -> dict:
    return setup.apply(job.params, log=job.log, step=job.step)


def _job_setup_install(job: jobs.Job) -> dict:
    return setup.install(job.params, log=job.log, step=job.step, detail=job.detail)


def _job_setup_finish(job: jobs.Job) -> dict:
    return setup.finish(log=job.log)


def _job_snmp(job: jobs.Job) -> dict:
    return snmp.apply(log=job.log, step=job.step)


def _job_firewall(job: jobs.Job) -> dict:
    return firewall.apply(job.params, log=job.log, step=job.step)


def _job_firewall_rollback(job: jobs.Job) -> dict:
    return firewall.rollback(log=job.log, step=job.step)


jobs.HANDLERS.update(update=_job_update, backup=_job_backup, restore=_job_restore, remote_sync=_job_remote_sync,
                     web=_job_web, setup=_job_setup, setup_install=_job_setup_install,
                     setup_finish=_job_setup_finish, task=tasks.handle,
                     firewall=_job_firewall, firewall_rollback=_job_firewall_rollback, snmp=_job_snmp,
                     os_refresh=lambda job: tasks.refresh(log=job.log, step=job.step))


def _launch(kind: str, params: dict, wait: bool) -> dict:
    if wait:
        os.environ["MF_JOB_ECHO"] = "1"
        job = jobs.create(kind, params)
        return jobs.run_job(job["id"])
    return jobs.start(kind, params)


def _print_human(data) -> None:
    if isinstance(data, dict) and "backups" in data and "config" in data:
        for b in data["backups"]:
            print(f"{b['id']}  {b['type']:<11}  {b['created']}  {b['size_human']:>9}  {b.get('label', '')}")
        print(f"\n{len(data['backups'])} backup(s), {human_size(data['total_size'])}, "
              f"{human_size(data['disk_free'])} free in {data['config']['location']}")
        return
    if isinstance(data, dict) and "messages" in data and "total" in data:
        for m in data["messages"]:
            print(f"{m['queue_id']:<14} {m['queue'] or '':<9} {m['sender'] or '<>'} -> {', '.join(m['recipients'])}"
                  + (f"\n{'':<25}{m['reason']}" if m["reason"] else ""))
        print(f"\n{data['total']} message(s)")
        return
    if isinstance(data, dict) and data.get("state") in ("queued", "running", "done", "failed"):
        print(f"Job {data['id']} ({data['kind']}): {data['state']}. {data.get('message', '')}".rstrip())
        return
    if isinstance(data, dict) and "message" in data and len(data) <= 3:
        print(data["message"])
        return
    print(json.dumps(data, indent=2))


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="mailfilterctl", description="RHIS Mailfilter system tasks")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("info", help="version and system information")
    sub.add_parser("version", help="print the version")

    up = sub.add_parser("update", help="check for and install updates").add_subparsers(dest="action", required=True)
    up.add_parser("check", help="look for a newer version on GitHub")
    ap_apply = up.add_parser("apply", help="install the newest version (makes a backup first)")
    ap_apply.add_argument("--branch", choices=sorted(system.BRANCHES), help="switch to this branch")
    ap_apply.add_argument("--no-backup", action="store_true")
    ap_apply.add_argument("--wait", action="store_true", help="run in the foreground")

    bk = sub.add_parser("backup", help="local backups").add_subparsers(dest="action", required=True)
    bk.add_parser("list")
    c = bk.add_parser("create")
    c.add_argument("--type", choices=["auto", "full", "incremental"], default="auto")
    c.add_argument("--label", default="")
    c.add_argument("--wait", action="store_true")
    v = bk.add_parser("verify")
    v.add_argument("id")
    d = bk.add_parser("delete", help="delete a full backup and its incrementals")
    d.add_argument("chain")
    cfg = bk.add_parser("config", help="show or change settings: backup config time=03:00 keep_full=6")
    cfg.add_argument("set", nargs="*", metavar="KEY=VALUE")
    bk.add_parser("schedule", help="(re)write the backup timer from the saved settings")

    rm = sub.add_parser("remote", help="copies of the backups on an FTP, FTPS or SCP server").add_subparsers(
        dest="action", required=True)
    sh = rm.add_parser("show", help="settings (without secrets)")
    sh.add_argument("--reveal", action="store_true", help="also show the encryption passphrase")
    st = rm.add_parser("set", help="change settings: remote set protocol=scp host=backup.example.org ...")
    st.add_argument("set", nargs="*", metavar="KEY=VALUE")
    st.add_argument("--stdin", action="store_true", help="read the settings as JSON from stdin (for secrets)")
    rm.add_parser("test", help="test the connection (stores the SSH host key on first use)")
    rm.add_parser("forget-hostkey", help="forget the stored SSH host key")
    rm.add_parser("list", help="backups on the remote location")
    sy = rm.add_parser("sync", help="upload missing backups now and remove old ones remotely")
    sy.add_argument("--wait", action="store_true")

    ar = sub.add_parser("archive", help="mail archive on disk").add_subparsers(dest="action", required=True)
    ar.add_parser("lock", help="make finished days unchangeable (chattr +i)")
    pu = ar.add_parser("purge", help="remove a domain's retention month after it is over")
    pu.add_argument("domain")
    pu.add_argument("month", help="YYYY-MM")

    wb = sub.add_parser("web", help="how the web interface is reached").add_subparsers(dest="action", required=True)
    wb.add_parser("show", help="current mode, port and address")
    ws = wb.add_parser("set", help="switch: web set mode=proxy port=8080 trusted_proxies='10.0.0.5' url=https://...")
    ws.add_argument("set", nargs="*", metavar="KEY=VALUE")
    ws.add_argument("--stdin", action="store_true", help="read the settings as JSON from stdin")
    ws.add_argument("--wait", action="store_true")

    su = sub.add_parser("setup", help="first-time setup wizard of the web interface").add_subparsers(
        dest="action", required=True)
    su.add_parser("show", help="whether the wizard is still open, server name and addresses")
    ss = su.add_parser("server", help="set the server name and admin address: setup server hostname=... admin_email=...")
    ss.add_argument("set", nargs="*", metavar="KEY=VALUE")
    ss.add_argument("--stdin", action="store_true", help="read the settings as JSON from stdin")
    ss.add_argument("--wait", action="store_true")
    si = su.add_parser("install", help="the full install with the wizard's choices (JSON on stdin: hostname, admin_email, web)")
    si.add_argument("--stdin", action="store_true", help="read the settings as JSON from stdin")
    si.add_argument("--wait", action="store_true")
    # A job, because it changes /etc (the web interface itself runs with a read-only /etc)
    sf = su.add_parser("finish", help="close the wizard")
    sf.add_argument("--wait", action="store_true")
    sn = sub.add_parser("snmp", help="SNMP monitoring (snmpd)").add_subparsers(dest="action", required=True)
    sn.add_parser("status", help="whether snmpd runs, and the settings without secrets")
    sns = sn.add_parser("set", help="new settings as JSON on stdin (with secrets); applied by a background job")
    sns.add_argument("--stdin", action="store_true", required=True)
    sns.add_argument("--wait", action="store_true")
    sn.add_parser("reapply", help="write snmpd.conf again from the saved settings (installer)")
    fw = sub.add_parser("firewall", help="firewall (nftables) and automatic bans (fail2ban)").add_subparsers(
        dest="action", required=True)
    fw.add_parser("show", help="settings, services with their ports, status")
    fr = fw.add_parser("reload", help="write the rules again from firewall.json and the ports on this server")
    fr.add_argument("--seed-management", action="append", default=[], metavar="NET",
                    help="management network for a first install (only used when firewall.json does not exist yet)")
    fr.add_argument("--keep-ip", help="with --seed-management: also allow this address (the installer's SSH session)")
    fa = fw.add_parser("apply", help="new settings as JSON on stdin (undone after 3 minutes unless confirmed)")
    fa.add_argument("--stdin", action="store_true", required=True)
    fa.add_argument("--wait", action="store_true")
    fw.add_parser("confirm", help="keep the last change")
    fb = fw.add_parser("rollback", help="undo the last unconfirmed change")
    fb.add_argument("--timer", action="store_true", help=argparse.SUPPRESS)
    fb.add_argument("--wait", action="store_true")
    fw.add_parser("reset", help="rescue: open the web interface and SSH to everyone again")
    frg = fw.add_parser("register", help="open the port(s) of a module: firewall register snmp --port 161/udp --label SNMP")
    frg.add_argument("key")
    frg.add_argument("--port", action="append", default=[], required=True)
    frg.add_argument("--label", default="")
    frg.add_argument("--default", default="management", choices=list(firewall.MODES))
    fu = fw.add_parser("unregister", help="close the port(s) of a module again")
    fu.add_argument("key")
    fw.add_parser("bans", help="addresses banned now (fail2ban and CrowdSec)")
    fn = fw.add_parser("unban", help="lift a ban")
    fn.add_argument("ip")

    tk = sub.add_parser("task", help="scheduled tasks: app update, OS updates, dist-upgrade").add_subparsers(
        dest="action", required=True)
    tk.add_parser("list", help="tasks with their schedule, next and last run")
    tset = tk.add_parser("set", help="change a task: task set os_update enabled=true time=03:30 frequency=daily")
    tset.add_argument("name", choices=tasks.TASKS)
    tset.add_argument("set", nargs="*", metavar="KEY=VALUE")
    tset.add_argument("--stdin", action="store_true", help="read the settings as JSON from stdin")
    trun = tk.add_parser("run", help="run a task now")
    trun.add_argument("name", choices=tasks.TASKS)
    trun.add_argument("--by", default="", help="who started it (shown in the history)")
    trun.add_argument("--wait", action="store_true")
    th = tk.add_parser("history", help="recent runs, newest first")
    th.add_argument("--task", choices=tasks.TASKS)
    th.add_argument("--limit", type=int, default=50)
    tk.add_parser("tick", help="start the tasks that are due (run every minute by mailfilter-tasks.timer)")
    osp = sub.add_parser("os", help="operating system packages (Debian)").add_subparsers(dest="action", required=True)
    ost = osp.add_parser("status", help="package updates waiting, from the last package list")
    ost.add_argument("--packages", action="store_true", help="also list the packages")
    osr = osp.add_parser("refresh", help="download the newest package lists (apt-get update)")
    osr.add_argument("--wait", action="store_true")
    qu = sub.add_parser("queue", help="mail queue: list, delete or retry delayed mail (never the quarantine)").add_subparsers(
        dest="action", required=True)

    def _qfilters(p, queue=True, default="all"):
        if queue:
            p.add_argument("--queue", choices=queue_mod.QUEUES, default=default)
        p.add_argument("--domain", default="", help="sender or recipient domain")
        p.add_argument("--sender", default="", help="part of the sender address")
        p.add_argument("--recipient", default="", help="part of a recipient address")

    _qfilters(qu.add_parser("list", help="messages waiting in the queue"))
    qdd = qu.add_parser("delete-deferred", help="delete ALL delayed (deferred) messages at once")
    qdd.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    qd = qu.add_parser("delete", help="delete the messages that match: queue delete --domain example.nl")
    _qfilters(qd, default="deferred")
    qd.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    _qfilters(qu.add_parser("retry", help="try delayed messages again now (all, or those that match)"), queue=False)
    ev = sub.add_parser("events", help="recent system events (for alerts)")
    ev.add_argument("--limit", type=int, default=50)

    rs = sub.add_parser("restore", help="restore a backup (makes a safety backup first)")
    rs.add_argument("id")
    rs.add_argument("--only", help="comma separated: files,database,redis")
    rs.add_argument("--no-safety-backup", action="store_true")
    rs.add_argument("--from-remote", action="store_true", help="download it from the remote location first")
    rs.add_argument("--wait", action="store_true")

    jb = sub.add_parser("job", help="background tasks").add_subparsers(dest="action", required=True)
    jb.add_parser("list")
    js = jb.add_parser("status")
    js.add_argument("id")
    jl = jb.add_parser("log")
    jl.add_argument("id")
    jr = jb.add_parser("run", help=argparse.SUPPRESS)
    jr.add_argument("id")
    return ap


def dispatch(a) -> object:
    if a.cmd == "info":
        return system.info()
    if a.cmd == "version":
        return system.version_info()
    if a.cmd == "update":
        if a.action == "check":
            return system.check()
        return _launch("update", {"branch": a.branch, "backup": not a.no_backup}, a.wait)
    if a.cmd == "backup":
        if a.action == "list":
            return backup.summary()
        if a.action == "create":
            return _launch("backup", {"type": a.type, "label": a.label[:100]}, a.wait)
        if a.action == "verify":
            return backup.verify(a.id, log=lambda *_: None)
        if a.action == "delete":
            return backup.delete(a.chain)
        if a.action == "schedule":
            backup.set_config({})
            return {"message": "Backup schedule applied"}
        if a.action == "config":
            if not a.set:
                return backup.config()
            changes = {}
            for kv in a.set:
                if "=" not in kv:
                    raise CtlError(f"Use KEY=VALUE, not {kv}")
                k, v = kv.split("=", 1)
                changes[k] = v
            return backup.set_config(changes)
    if a.cmd == "remote":
        return _remote(a)
    if a.cmd == "archive":
        if a.action == "lock":
            return archive.lock()
        return archive.purge(a.domain.lower(), a.month)
    if a.cmd == "web":
        if a.action == "show":
            return web.show()
        if a.stdin:
            try:
                params = json.loads(sys.stdin.read() or "{}")
            except ValueError:
                raise CtlError("Settings on stdin are not valid JSON") from None
        else:
            params = {}
            for kv in a.set:
                if "=" not in kv:
                    raise CtlError(f"Use KEY=VALUE, not {kv}")
                k, v = kv.split("=", 1)
                params[k] = v
        return _launch("web", web.validate(params), a.wait)
    if a.cmd == "setup":
        if a.action == "show":
            return setup.show()
        if a.action == "finish":
            return _launch("setup_finish", {}, a.wait)
        if a.action == "install":
            a.set = []
            return _launch("setup_install", setup.validate_install(_params(a)), a.wait)
        return _launch("setup", setup.validate(_params(a)), a.wait)
    if a.cmd == "snmp":
        if a.action == "status":
            return snmp.status()
        if a.action == "reapply":
            return snmp.reapply(log=lambda m: print(m, file=sys.stderr))
        snmp.stage(_params(a))
        return _launch("snmp", {}, a.wait)
    if a.cmd == "firewall":
        return _firewall(a)
    if a.cmd == "task":
        return _task(a)
    if a.cmd == "os":
        if a.action == "status":
            return tasks.os_status(packages=a.packages)
        return _launch("os_refresh", {}, a.wait)
    if a.cmd == "queue":
        if a.action == "list":
            return queue_mod.list_queue(a.queue, a.domain, a.sender, a.recipient)
        if a.action == "delete-deferred":
            return queue_mod.delete("deferred", yes=a.yes)
        if a.action == "delete":
            if a.queue == "all" and not (a.domain or a.sender or a.recipient):
                raise CtlError("Give a filter (--domain, --sender, --recipient) or a single --queue")
            return queue_mod.delete(a.queue, a.domain, a.sender, a.recipient, yes=a.yes)
        return queue_mod.retry(a.domain, a.sender, a.recipient)
    if a.cmd == "events":
        return {"events": events.recent(max(1, min(a.limit, 500)))}
    if a.cmd == "restore":
        comps = [c.strip() for c in a.only.split(",")] if a.only else None
        if a.from_remote:
            if not backup.BACKUP_ID.match(a.id):
                raise CtlError(f"Not a valid backup id: {a.id}")
        else:
            backup._resolve(a.id)  # fail fast on a wrong id, before starting a job
        params = {"id": a.id, "components": comps, "safety_backup": not a.no_safety_backup}
        if a.from_remote:
            params["remote"] = True
        return _launch("restore", params, a.wait)
    if a.cmd == "job":
        if a.action == "list":
            return {"jobs": jobs.list_jobs()}
        if a.action == "status":
            return jobs.get(a.id)
        if a.action == "log":
            return {"id": a.id, "log": jobs.log_text(a.id)}
        if a.action == "run":
            return jobs.run_job(a.id)
    raise CtlError("Unknown command")


def _params(a) -> dict:
    """KEY=VALUE arguments, or a JSON object on stdin with --stdin."""
    if a.stdin:
        try:
            params = json.loads(sys.stdin.read() or "{}")
        except ValueError:
            raise CtlError("Settings on stdin are not valid JSON") from None
        if not isinstance(params, dict):
            raise CtlError("Settings on stdin must be a JSON object")
        return params
    params = {}
    for kv in a.set:
        if "=" not in kv:
            raise CtlError(f"Use KEY=VALUE, not {kv}")
        k, v = kv.split("=", 1)
        params[k] = v
    return params


def _firewall(a) -> object:
    act = a.action
    if act == "show":
        return firewall.show()
    if act == "reload":
        return firewall.reload(seed_management=a.seed_management, keep_ip=a.keep_ip)
    if act == "apply":
        params = _params(a)
        cfg = firewall.validate(params.get("config"))
        client_ip = params.get("client_ip")
        accept = bool(params.get("accept_lockout"))
        problems = firewall.lockout_problems(cfg, firewall.context(), client_ip)
        if problems and not accept:
            raise CtlError(" ".join(problems))
        return _launch("firewall", {"config": cfg, "client_ip": client_ip, "accept_lockout": accept}, a.wait)
    if act == "confirm":
        return firewall.confirm()
    if act == "rollback":
        if a.timer:
            out = firewall.rollback(log=print)
            if out["message"] != "Nothing to undo":
                events.emit("firewall.rolled_back", True, "An unconfirmed firewall change was undone after 3 minutes")
            return out
        return _launch("firewall_rollback", {}, a.wait)
    if act == "reset":
        return firewall.reset()
    if act == "register":
        return firewall.register(a.key, a.port, a.label, a.default)
    if act == "unregister":
        return firewall.unregister(a.key)
    if act == "bans":
        return firewall.bans()
    if act == "unban":
        return firewall.unban(a.ip)
    raise CtlError("Unknown command")


def _task(a) -> object:
    if a.action == "list":
        return tasks.list_tasks()
    if a.action == "set":
        return tasks.set_task(a.name, _params(a))
    if a.action == "run":
        if a.wait:
            os.environ["MF_JOB_ECHO"] = "1"
            job = jobs.create("task", {"task": a.name, "trigger": "manual", "by": a.by[:200]})
            return jobs.run_job(job["id"])
        return tasks.run_now(a.name, by=a.by)
    if a.action == "history":
        return {"runs": tasks.history(max(1, min(a.limit, 200)), a.task)}
    if a.action == "tick":
        return tasks.tick()
    raise CtlError("Unknown command")


def _remote(a) -> object:
    if a.action == "show":
        return remote.show(reveal=a.reveal)
    if a.action == "set":
        changes = {}
        if a.stdin:
            try:
                changes = json.loads(sys.stdin.read() or "{}")
            except ValueError as e:
                raise CtlError("Settings on stdin must be JSON") from e
            if not isinstance(changes, dict):
                raise CtlError("Settings on stdin must be a JSON object")
        for kv in a.set:
            if "=" not in kv:
                raise CtlError(f"Use KEY=VALUE, not {kv}")
            k, v = kv.split("=", 1)
            changes[k] = v.lower() in ("1", "true", "yes", "on") if k in ("enabled", "verify_tls", "encrypt") else v
        unknown = set(changes) - set(remote.DEFAULT) - {"password", "passphrase"}
        if unknown:
            raise CtlError(f"Unknown remote setting: {', '.join(sorted(unknown))}")
        return remote.set_config(changes)
    if a.action == "test":
        return remote.test(log=lambda *_: None)
    if a.action == "forget-hostkey":
        return remote.forget_host_key()
    if a.action == "list":
        return {"backups": remote.list_remote()}
    if a.action == "sync":
        if not remote.config()["enabled"]:
            raise CtlError("The remote location is switched off")
        return _launch("remote_sync", {}, a.wait)
    raise CtlError("Unknown command")


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    try:
        data = dispatch(a)
    except CtlError as e:
        if a.json:
            print(json.dumps({"error": str(e)}))
        else:
            print(f"mailfilterctl: {e}", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps(data, indent=2, default=str))
    elif a.cmd == "job" and a.action == "log":
        print(data["log"])
    else:
        _print_human(data)
    if isinstance(data, dict) and data.get("state") == "failed":
        return 1
    return 0
