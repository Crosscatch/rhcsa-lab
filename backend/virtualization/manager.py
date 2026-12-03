"""Ownership-checked libvirt operations and recoverable overlay replacement."""
import hashlib
import ipaddress
import json
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET

import libvirt

from .model import ROOT, SERVERS, Topology, domain_xml, network_xml, owned
from .state import State


def run(*argv):
    return subprocess.run(list(map(str, argv)), check=True, capture_output=True, text=True).stdout


def lookup(fn, name, missing):
    try:
        return fn(name)
    except libvirt.libvirtError as exc:
        if exc.get_error_code() != missing:
            raise
        return None


class Lab:
    def __init__(self, state=None, conn=None, config=None):
        self.state = state or State()
        self.config = config or ROOT / "config/lab.toml"
        self.top = Topology.load(self.config)
        self.conn = conn or libvirt.open("qemu:///system")

    def begin(self):
        return self.state.begin(hashlib.sha256(self.config.read_bytes()).hexdigest())

    def object(self, record, name, network=False):
        if network:
            obj = lookup(self.conn.networkLookupByName, name, libvirt.VIR_ERR_NO_NETWORK)
        else:
            obj = lookup(self.conn.lookupByName, name, libvirt.VIR_ERR_NO_DOMAIN)
        if obj is None:
            return None
        try:
            xml = obj.XMLDesc(0)
        except libvirt.libvirtError as exc:
            if exc.get_error_code() == (libvirt.VIR_ERR_NO_NETWORK if network else libvirt.VIR_ERR_NO_DOMAIN):
                return None
            raise
        if not owned(xml, record["owner"], name):
            raise RuntimeError(f"Refusing to manage an unrelated libvirt object: {name}")
        return obj

    def domain(self, record, server):
        if server not in SERVERS:
            raise ValueError("Unknown server")
        dom = self.object(record, "rhcsa-lab-" + server)
        if dom is None:
            raise RuntimeError(f"{server} has not been provisioned")
        return dom

    def check_conflicts(self, own_bridge=None):
        for net in self.conn.listAllNetworks():
            if net.name() == self.top.name:
                continue
            xml = ET.fromstring(net.XMLDesc(0))
            for item in xml.findall("ip"):
                if item.get("family", "ipv4") != "ipv4":
                    continue
                address = item.attrib["address"]
                prefix = item.get("prefix") or item.get("netmask") or 24
                if self.top.subnet.overlaps(ipaddress.ip_network(f"{address}/{prefix}", strict=False)):
                    raise RuntimeError(f"Lab subnet overlaps libvirt network {net.name()}")
        for route in json.loads(run("ip", "-j", "-4", "route", "show", "table", "all")):
            dest = route.get("dst", "default")
            if dest == "default" or route.get("dev") == own_bridge:
                continue
            if self.top.subnet.overlaps(ipaddress.ip_network(dest, strict=False)):
                raise RuntimeError(f"Lab subnet overlaps host route {dest}")

    def network(self, record):
        net = self.object(record, self.top.name, network=True)
        self.check_conflicts(net.bridgeName() if net and net.isActive() else None)
        if net is None:
            net = self.conn.networkDefineXML(network_xml(self.top, record["owner"]))
        xml = ET.fromstring(net.XMLDesc(0))
        if xml.find("forward") is not None or xml.find("ip").get("address") != str(self.top.subnet[1]):
            raise RuntimeError("The lab network configuration has drifted")
        if not net.isActive():
            net.create()
        return net

    def shutdown(self, dom, timeout=90):
        if dom.isActive():
            dom.shutdown()
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                try:
                    if not dom.isActive():
                        return
                except libvirt.libvirtError as exc:
                    if exc.get_error_code() == libvirt.VIR_ERR_NO_DOMAIN:
                        return
                    raise
                time.sleep(.5)
            raise RuntimeError(f"{dom.name()} did not shut down. Inspect its console.")

    def base(self, server, i):
        return self.state.path(f"{server}-base-{i}.qcow2")

    def template(self, record, server, i):
        if i == 0 and server in record.get("prepared", {}):
            return self.state.path(record["prepared"][server])
        return self.base(server, i)

    def overlays(self, record, server, gen):
        paths = []
        for i in range(len(self.top.machines[server].disks)):
            path = self.state.reserve(record, f"{server}-{gen}-{i}.qcow2")
            scenario = record.get("scenarios", {}).get(record.get("selected_exam"), {})
            base = (self.state.path(scenario[server][i]) if server in scenario
                    else self.template(record, server, i))
            if not path.exists():
                run("qemu-img", "create", "-f", "qcow2", "-F", "qcow2", "-b", base, path)
            info = json.loads(run("qemu-img", "info", "--output=json", path))
            if info.get("format") != "qcow2" or info.get("full-backing-filename") != str(base):
                raise RuntimeError(f"Unexpected overlay backing file for {path}")
            paths.append(path)
        return paths

    def replace(self, record, servers):
        # Persist the entire requested reset before changing either definition.
        if not record["pending"]:
            record["pending"] = {s: uuid.uuid4().hex for s in servers}
            self.state.write(record)
        for server, gen in list(record["pending"].items()):
            machine = self.top.machines[server]
            dom = self.object(record, "rhcsa-lab-" + server)
            if dom:
                self.shutdown(dom)
            paths = self.overlays(record, server, gen)
            self.conn.defineXML(domain_xml(self.top, record["owner"], machine, paths))
            old = record["generation"].get(server)
            record["generation"][server] = gen
            del record["pending"][server]
            self.state.write(record)
            if old and old != gen:
                for i in range(len(paths)):
                    name = f"{server}-{old}-{i}.qcow2"
                    if name in record["files"]:
                        self.state.path(name).unlink(missing_ok=True)
                        record["files"].remove(name)
                self.state.write(record)

    def start(self, record, servers):
        if record["pending"]:
            raise RuntimeError("An interrupted overlay replacement needs to finish. Run install.sh again.")
        self.network(record)
        for server in servers:
            dom = self.domain(record, server)
            if not dom.isActive():
                dom.create()

    def uninstall(self, record):
        objects = [self.object(record, f"rhcsa-lab-{s}{suffix}")
                   for s in SERVERS for suffix in ("", "-install", "-prepare", "-scenario")]
        net = self.object(record, self.top.name, network=True)
        for dom in filter(None, objects):
            persistent = dom.isPersistent()
            self.shutdown(dom)
            if persistent:
                dom.undefine()
        if net:
            if any(ET.fromstring(dom.XMLDesc(0)).find(
                    f"./devices/interface/source[@network='{self.top.name}']") is not None
                   for dom in self.conn.listAllDomains()):
                raise RuntimeError("Another domain references the lab network")
            if net.isActive():
                net.destroy()
            net.undefine()
        for name in record["files"]:
            self.state.path(name).unlink(missing_ok=True)
        for name in ("console-password", "attempts.sqlite3", "session-token"):
            (self.state.private / name).unlink(missing_ok=True)
        self.state.file.unlink()
