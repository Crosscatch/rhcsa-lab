"""Prepare exam-specific disk layers while keeping published installation disks intact."""
import asyncio
import uuid
import xml.etree.ElementTree as ET

from .guest import execute
from .manager import run
from .model import ROOT, SERVERS, domain_xml, identity
from .provision import check_guest, publish


def build_scenario(lab, record, dvd, folder):
    name = folder.name
    scenarios = record.setdefault("scenarios", {})
    layers = scenarios.setdefault(name, {})
    for server in SERVERS:
        if server in layers:
            continue
        machine = lab.top.machines[server]
        domain_name = f"rhcsa-lab-{server}-scenario"
        ordinary = lab.object(record, f"rhcsa-lab-{server}")
        if (ordinary and ordinary.isActive()) or lab.object(record, domain_name):
            raise RuntimeError(f"Stop the active {server} before preparing its exam")
        token = uuid.uuid4().hex
        disks = []
        for i in range(len(machine.disks)):
            disk = lab.state.reserve(record, f"{server}-{token}-setup-{i}.qcow2")
            run("qemu-img","create","-f","qcow2","-F","qcow2","-b",lab.template(record,server,i),disk)
            disks.append(disk)
        xml = ET.fromstring(domain_xml(lab.top,record["owner"],machine,disks,dvd=dvd))
        xml.find("name").text = domain_name
        xml.find("uuid").text = identity(record["owner"],domain_name)
        dom = lab.conn.createXML(ET.tostring(xml,encoding="unicode"),0)
        print(f"Preparing {name} on {server}", flush=True)
        try:
            check_guest(dom,server)
            scripts = [(ROOT/"infrastructure/provisioning/offline-dvd.sh").read_text(),
                       (folder/"setup"/(server+".sh")).read_text()]
            script = "\n".join(scripts)
            cmd = ["systemd-run","--quiet","--wait","--pipe","--collect","--expand-environment=no","--unit=rhcsa-mock-setup","/bin/bash","-c",'bash -eu -o pipefail -c "$1" > /var/log/rhcsa-setup.log 2>&1 || { grep -Ei "error|denied|scriptlet|fatal" /var/log/rhcsa-setup.log | tail -20 >&2; tail -6 /var/log/rhcsa-setup.log >&2; exit 1; }',
                   "setup",script]
            result = asyncio.run(execute(dom,cmd,timeout=720))
            if result.code:
                raise RuntimeError(f"{server} scenario preparation failed: {result.stderr}")
            lab.shutdown(dom)
        finally:
            if lab.object(record,domain_name):
                dom.destroy()
        names = []
        for i, disk in enumerate(disks):
            final = lab.state.reserve(record,f"{server}-{token}-scenario-{i}.qcow2")
            publish(lab,record,disk,final)
            names.append(final.name)
        layers[server] = names
        lab.state.write(record)
        for disk in disks:
            disk.unlink()
            record["files"].remove(disk.name)
        lab.state.write(record)
