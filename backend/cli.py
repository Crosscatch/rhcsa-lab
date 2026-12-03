import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request

import libvirt

from .database.attempts import Attempts
from .virtualization.manager import Lab
from .virtualization.model import SERVERS
from .virtualization.provision import provision, remaining_mib
from .virtualization.state import State


def confirm(action):
    if not sys.stdin.isatty() or input(f"{action}. Type CONFIRM to proceed: ") != "CONFIRM":
        raise RuntimeError("Confirmation required. No changes made.")


def grade_attempt(state):
    token = (state.private / "session-token").read_text()
    origin = "http://127.0.0.1:8000"
    def api(path, post=False):
        req = urllib.request.Request(origin + "/api/" + path,
            data=b"{}" if post else None, headers={"Origin": origin, "Cookie": "rhcsa_session=" + token,
                                                   "Content-Type":"application/json"})
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.load(response)
    rows = api("dashboard")["attempts"]
    row = next((r for r in rows if r["state"] in ("active","grading","review")), None)
    if not row:
        raise RuntimeError("Start or resume an examination through ./lab.sh web first")
    path = "attempts/" + row["id"]
    if row["state"] == "active":
        confirm("Submit the current attempt, close consoles and begin reboot grading")
        api(path + "/submit", True)
    elif row["state"] == "review":
        api(path + "/retry", True)
    while (row := api(path)["attempt"])["state"] == "grading":
        time.sleep(2)
    print(json.dumps(row["report"] or {"error":row["error"]}, indent=2))


def reset_disks(lab, record, servers):
    path = lab.state.private / "attempts.sqlite3"
    db = Attempts(path) if path.exists() else None
    current = []
    if db:
        db.expire()
        current = db.rows("WHERE state IN ('active','preparing','grading','review')")
    active = current[0] if current else None
    if active and active["state"] != "active":
        raise RuntimeError("Finish preparation or grading review before replacing exam disks.")
    if active and json.loads(active["generation"]) != record["generation"] and record.get("reset_attempt") != active["id"]:
        raise RuntimeError("The active attempt belongs to a different set of disks.")
    confirm("Discard all writable disks for " + ", ".join(servers))
    if active:
        record["reset_attempt"] = active["id"]
        lab.state.write(record)
    lab.replace(record, servers)
    if active:
        db.update("UPDATE attempts SET generation=? WHERE id=?",
                  (json.dumps(record["generation"]), active["id"]))
        del record["reset_attempt"]
        lab.state.write(record)
    print("Disk reset complete. Boot the selected guests with ./lab.sh start.")


def main():
    parser = argparse.ArgumentParser(description="Manage the local RHCSA laboratory")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("provision").add_argument("--iso", type=Path, required=True)
    for name in ("start", "stop", "reboot", "reset", "console", "graphical"):
        sub.add_parser(name).add_argument("server", choices=SERVERS, nargs="?" if name in
                                          ("start", "stop", "reset") else None)
    for name in ("status", "doctor", "uninstall", "logs", "grade", "web", "url"):
        sub.add_parser(name)
    args = parser.parse_args()
    if os.geteuid() == 0:
        raise RuntimeError("Run lab management as your normal user")
    libvirt.registerErrorHandler(lambda *_: None, None)
    action = args.action
    state = State()
    if action == "web":
        import uvicorn
        uvicorn.run("backend.api.app:app", host="127.0.0.1", port=8000, access_log=False)
        return
    if action == "url":
        path = state.private / "session-token"
        if not path.is_file():
            raise RuntimeError("Start the application with ./lab.sh web first")
        print("http://127.0.0.1:8000/#token=" + path.read_text().strip())
        return
    if action == "grade":
        return grade_attempt(state)
    lab = Lab(state)
    if action == "doctor":
        print(f"System libvirt {lab.conn.getLibVersion()}, {remaining_mib()} MiB available RAM")
        if not Path("/dev/kvm").is_char_device():
            raise RuntimeError("KVM device unavailable")
        owned_net = lab.object(state.read(), lab.top.name, network=True) if state.file.exists() else None
        lab.check_conflicts(owned_net.bridgeName() if owned_net else None)
        print(f"Network {lab.top.subnet}. Available storage {shutil.disk_usage(state.root.parent).free // 2**30} GiB.")
        if state.file.exists():
            from .virtualization.provision import check_guest
            for server in SERVERS:
                dom = lab.object(state.read(), "rhcsa-lab-" + server)
                if dom is None:
                    print(f"{server}: provisioning incomplete")
                    continue
                if dom.isActive():
                    check_guest(dom, server, timeout=15)
                    print(f"{server}: QEMU Guest Agent and provisioning marker verified")
                else:
                    print(f"{server}: shut off, agent check requires a running guest")
        return
    with state.locked():
        if action == "provision":
            return provision(lab, args.iso.resolve())
        if not state.file.exists():
            if action == "status":
                print("Lab has not been provisioned.")
                return
            raise RuntimeError("Run ./install.sh with your RHEL DVD first")
        record = lab.begin()
        servers = [args.server] if getattr(args, "server", None) else list(SERVERS)
        if action == "status":
            for server in servers:
                dom = lab.object(record, "rhcsa-lab-" + server)
                print(server, ("running" if dom.isActive() else "shut off") if dom else "not defined")
        elif action == "start":
            needed = sum(lab.top.machines[s].ram for s in servers if not lab.domain(record, s).isActive())
            if needed and remaining_mib() < needed + 400:
                raise RuntimeError(f"Free {needed + 400} MiB before starting these guests")
            lab.start(record, servers)
        elif action == "stop":
            for s in servers:
                lab.shutdown(lab.domain(record, s))
        elif action == "reboot":
            lab.domain(record, args.server).reboot()
        elif action == "reset":
            reset_disks(lab, record, servers)
        elif action == "uninstall":
            confirm("Remove this installation's tracked lab VMs, network, disks and attempts")
            lab.uninstall(record)
        elif action in ("console", "graphical", "logs"):
            if action == "logs":
                cmd = ["journalctl", "--no-pager", "-n", "80", "-u", "virtqemud", "-u", "libvirtd"]
            else:
                dom = lab.domain(record, args.server)
                cmd = (["virsh", "-c", "qemu:///system", "console", dom.UUIDString()] if action == "console"
                       else ["virt-viewer", "--attach", "--connect", "qemu:///system", dom.UUIDString()])
    if action in ("console", "graphical", "logs"):
        subprocess.run(cmd, check=True)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f"Command failed: {exc.stderr or exc}")
    except (OSError, RuntimeError, ValueError, libvirt.libvirtError) as exc:
        sys.exit(str(exc))
