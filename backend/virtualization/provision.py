"""Offline installation on one newly created system disk at a time."""
import asyncio
import configparser
import hashlib
import gzip
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from .guest import AgentError, execute
from .manager import run
from .model import ROOT, SERVERS, domain_xml


def dvd_info(path):
    if not path.is_absolute() or not path.is_file():
        raise ValueError("Supply a readable, regular RHEL 10 x86_64 DVD ISO file")
    with tempfile.TemporaryDirectory() as temp:
        dest = Path(temp) / "treeinfo"
        run("xorriso", "-osirrox", "on", "-indev", path, "-extract", "/.treeinfo", dest)
        info = configparser.ConfigParser(interpolation=None)
        info.read(dest)
        if (info.get("release", "short", fallback="") != "RHEL" or
                not re.fullmatch(r"10(?:\.\d+)*", info.get("release", "version", fallback="")) or
                info.get("tree", "arch", fallback="") != "x86_64" or
                not all(info.has_section("variant-" + v) for v in ("AppStream", "BaseOS"))):
            raise ValueError("Expected a full RHEL 10 x86_64 DVD with AppStream and BaseOS")
        for repo in ("AppStream", "BaseOS"):
            run("xorriso", "-osirrox", "on", "-indev", path, "-extract",
                f"/{repo}/repodata/repomd.xml", Path(temp) / repo)
        return info.get("release", "version")


def password(state):
    path = state.private / "console-password"
    if not path.exists():
        with path.open("x") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(secrets.token_urlsafe(18) + "\n")
    return path.read_text().strip()


def kickstart(lab, server):
    hashed = subprocess.run(["openssl", "passwd", "-6", "-stdin"],
                            input=password(lab.state) + "\n", text=True,
                            capture_output=True, check=True).stdout.strip()
    values = dict(PASSWORD_HASH=hashed, IP=lab.top.machines[server].address, HOST=server,
                  NETMASK=lab.top.subnet.netmask, A=lab.top.machines["servera"].address,
                  B=lab.top.machines["serverb"].address)
    template = (ROOT / "infrastructure/kickstart/base.ks").read_text()
    return re.sub(r"@([A-Z_]+)@", lambda m: str(values[m[1]]), template)


def remaining_mib():
    line = next(line for line in Path("/proc/meminfo").read_text().splitlines()
                if line.startswith("MemAvailable:"))
    return int(line.split()[1]) // 1024


def install_guest(lab, record, server, dvd):
    machine = lab.top.machines[server]
    if remaining_mib() < max(3072, machine.ram) + 400:
        raise RuntimeError(f"Free more host memory before installing {server} (3 GiB installer plus headroom)")
    name = f"rhcsa-lab-{server}-install"
    # A fresh work disk keeps incomplete installations separate from published bases.
    builds = record.setdefault("builds", {})
    recipes = record.setdefault("recipes", {})
    recipe = hashlib.sha256((ROOT / "infrastructure/kickstart/base.ks").read_bytes()).hexdigest()
    token = builds.get(server)
    if recipes.get(server) != recipe:
        if lab.object(record, name):
            raise RuntimeError("The Kickstart changed during installation. Wait for the installer to finish.")
        token = None
    if token is None:
        token = uuid.uuid4().hex
        work = lab.state.reserve(record, f"{server}-{token}-install.qcow2")
        run("qemu-img", "create", "-f", "qcow2", work, f"{machine.disks[0]}G")
        files = {}
        for key, src in (("kernel", "vmlinuz"), ("initrd", "initrd.img")):
            dest = lab.state.reserve(record, f"{token}-{src}")
            run("xorriso", "-osirrox", "on", "-indev", dvd, "-extract", "/images/pxeboot/" + src, dest)
            dest.chmod(0o644)
            files[key] = dest
        # One optical device gives Anaconda an unambiguous local package source.
        with tempfile.TemporaryDirectory(dir=lab.state.private) as temp:
            ks = Path(temp) / "ks.cfg"
            ks.write_text(kickstart(lab, server))
            archive = subprocess.run(["cpio", "--create", "--format=newc", "--owner=0:0"],
                                     cwd=temp, input=b"ks.cfg\n", capture_output=True, check=True)
            with files["initrd"].open("ab") as initrd:
                initrd.write(gzip.compress(archive.stdout))
        files["dvd"] = dvd
        print(f"Installing {server}. Follow with virsh -c qemu:///system console {name}", flush=True)
        lab.conn.createXML(domain_xml(lab.top, record["owner"], machine, [work], files), 0)
        recipes[server] = recipe
        builds[server] = token
        lab.state.write(record)
    work = lab.state.path(f"{server}-{token}-install.qcow2")
    deadline = time.monotonic() + 2700
    while lab.object(record, name) is not None:
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Installation timed out. Inspect {name} without starting another installer.")
        time.sleep(3)
    # Verify installation on a disposable overlay before publishing the primary base.
    probe = lab.state.reserve(record, f"{server}-{uuid.uuid4().hex}-probe.qcow2")
    run("qemu-img", "create", "-f", "qcow2", "-F", "qcow2", "-b", work, probe)
    if lab.object(record, f"rhcsa-lab-{server}"):
        raise RuntimeError(f"Cannot commission {server} while its final domain exists")
    dom = lab.conn.createXML(domain_xml(lab.top, record["owner"], machine, [probe]), 0)
    try:
        check_guest(dom, server)
    finally:
        if dom.isActive():
            dom.destroy()  # Only the transient verification overlay is discarded.
    for index, size in enumerate(machine.disks):
        base = lab.state.reserve(record, lab.base(server, index).name)
        if not base.exists():
            if index == 0:
                publish(lab, record, work, base)
            else:
                run("qemu-img", "create", "-f", "qcow2", base, f"{size}G")
                base.chmod(0o444)
        if base.stat().st_mode & 0o222:
            raise RuntimeError(f"Incomplete base publication: {base}")
    del builds[server]
    record["ready"].append(server)
    lab.state.write(record)
    for path in (work, probe, *(lab.state.path(f"{token}-{suffix}") for suffix in ("vmlinuz", "initrd.img"))):
        path.unlink()
        record["files"].remove(path.name)
    lab.state.write(record)


def publish(lab, record, source, destination):
    # System libvirt can return a stopped disk owned by the QEMU service account.
    # Make a user-owned sparse copy before atomic, exclusive publication.
    temp = lab.state.reserve(record, f"publish-{uuid.uuid4().hex}.qcow2")
    run("cp", "--reflink=auto", "--sparse=always", "--", source, temp)
    temp.chmod(0o444)
    os.link(temp, destination)
    temp.unlink()
    record["files"].remove(temp.name)
    lab.state.write(record)


def check_guest(dom, server, timeout=150, launcher="/usr/bin/timeout"):
    deadline = time.monotonic() + timeout
    last = "Guest has not booted"
    while time.monotonic() < deadline:
        try:
            result = asyncio.run(execute(dom, ["/usr/bin/cat", "/etc/rhcsa-lab/provisioned"], launcher=launcher))
            if result.code or result.stdout.strip() != server:
                raise RuntimeError(f"{server} did not complete its Kickstart post-installation")
            return
        except AgentError as exc:
            last = str(exc)
            time.sleep(2)
    raise RuntimeError(f"{server}: guest readiness timeout ({last})")


def provision(lab, dvd):
    version = dvd_info(dvd)
    print(f"Validated RHEL {version} DVD.", flush=True)
    record = lab.begin()
    for server in SERVERS:
        for suffix in ("", "-install"):
            lab.object(record, f"rhcsa-lab-{server}{suffix}")
    lab.network(record)
    for server in SERVERS:
        if server not in record["ready"]:
            if shutil.disk_usage(lab.state.images).free < 8 * 2**30:
                raise RuntimeError("At least 8 GiB of free image storage is needed to install a guest")
            install_guest(lab, record, server, dvd)
    from .prepare import prepare
    prepare(lab, record)
    from backend.exam_engine.catalog import catalog
    from .scenarios import build_scenario
    for exam in catalog().values():
        if exam.setup:
            build_scenario(lab,record,dvd,ROOT/"exams"/exam.id)
    if record["pending"]:
        lab.replace(record, list(record["pending"]))
    missing = [server for server in SERVERS if server not in record["generation"]]
    if missing:
        lab.replace(record, missing)
    print("Both guests are provisioned. Use ./lab.sh start to boot the lab.")
