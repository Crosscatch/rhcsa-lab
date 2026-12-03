"""Validated topology and libvirt XML for lab-owned resources."""
import ipaddress
import re
import tomllib
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVERS = ("servera", "serverb")
NS = "urn:rhcsa-mock-lab:ownership:1"


@dataclass(frozen=True)
class Machine:
    name: str
    address: ipaddress.IPv4Address
    cpu: int
    ram: int
    disks: tuple


@dataclass(frozen=True)
class Topology:
    name: str
    subnet: ipaddress.IPv4Network
    machines: dict

    @classmethod
    def load(cls, path=ROOT / "config/lab.toml"):
        data = tomllib.loads(path.read_text())
        net = ipaddress.IPv4Network(data["network"]["subnet"])
        name = data["network"]["name"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", name):
            raise ValueError("Invalid libvirt network name")
        machines = {}
        for server in SERVERS:
            item = data[server]
            cpu, ram, disks, offset = (item[key] for key in
                ("vcpus", "memory_mib", "disks_gib", "address_offset"))
            if not all(type(n) is int for n in (cpu, ram, offset, *disks)):
                raise ValueError("Resource allocations must be integers")
            if not (1 <= cpu <= 64 and 1024 <= ram <= 262144 and 1 < offset < net.num_addresses - 1):
                raise ValueError(f"Invalid resources or address for {server}")
            if len(disks) != (4 if server == "servera" else 2) or min(disks) < 1 or disks[0] < 8:
                raise ValueError(f"Invalid disk layout for {server}")
            machines[server] = Machine(server, net[offset], cpu, ram, tuple(disks))
        if machines["servera"].address == machines["serverb"].address:
            raise ValueError("Guest addresses must be unique")
        return cls(name, net, machines)


def identity(owner, name):
    return str(uuid.uuid5(uuid.UUID(owner), name))


def metadata(root, owner, name):
    ET.SubElement(root, "name").text = name
    ET.SubElement(root, "uuid").text = identity(owner, name)
    ET.SubElement(ET.SubElement(root, "metadata"), f"{{{NS}}}owner").text = owner


def owned(xml, owner, name):
    root = ET.fromstring(xml)
    return (root.findtext("name") == name and root.findtext("uuid") == identity(owner, name)
            and root.findtext(f"metadata/{{{NS}}}owner") == owner)


def network_xml(top, owner):
    root = ET.Element("network")
    metadata(root, owner, top.name)
    ET.SubElement(root, "dns", enable="no")
    ET.SubElement(root, "ip", address=str(top.subnet[1]), netmask=str(top.subnet.netmask))
    return ET.tostring(root, encoding="unicode")


def domain_xml(top, owner, machine, disks, installer=None, dvd=None):
    name = f"rhcsa-lab-{machine.name}" + ("-install" if installer else "")
    root = ET.Element("domain", type="kvm")
    metadata(root, owner, name)
    memory = max(3072, machine.ram) if installer else machine.ram
    ET.SubElement(root, "memory", unit="MiB").text = str(memory)
    ET.SubElement(root, "vcpu").text = str(machine.cpu)
    ET.SubElement(root, "cpu", mode="host-passthrough")
    os = ET.SubElement(root, "os")
    ET.SubElement(os, "type", arch="x86_64", machine="q35").text = "hvm"
    if installer:
        for tag in ("kernel", "initrd"):
            ET.SubElement(os, tag).text = str(installer[tag])
        ET.SubElement(os, "cmdline").text = (
            "inst.stage2=cdrom inst.repo=cdrom inst.ks=file:/ks.cfg "
            "inst.text inst.noninteractive inst.nosave=all console=ttyS0,115200n8")
    else:
        ET.SubElement(os, "boot", dev="hd")
    ET.SubElement(ET.SubElement(root, "features"), "acpi")
    ET.SubElement(root, "on_poweroff").text = "destroy"
    ET.SubElement(root, "on_reboot").text = "destroy" if installer else "restart"
    devices = ET.SubElement(root, "devices")
    for i, path in enumerate(disks):
        disk = ET.SubElement(devices, "disk", type="file", device="disk")
        ET.SubElement(disk, "driver", name="qemu", type="qcow2")
        ET.SubElement(disk, "source", file=str(path))
        ET.SubElement(disk, "target", dev="vd" + chr(97+i), bus="virtio")
    media = installer["dvd"] if installer else dvd
    if media:
        disk = ET.SubElement(devices, "disk", type="file", device="cdrom")
        ET.SubElement(disk, "driver", name="qemu", type="raw")
        source = ET.SubElement(disk, "source", file=str(media))
        ET.SubElement(source, "seclabel", model="dac", relabel="no")
        ET.SubElement(disk, "target", dev="sda", bus="sata")
        ET.SubElement(disk, "readonly")
    interface = ET.SubElement(devices, "interface", type="network")
    mac = uuid.UUID(identity(owner, machine.name)).bytes[-3:]
    ET.SubElement(interface, "mac", address="52:54:00:" + mac.hex(":"))
    ET.SubElement(interface, "source", network=top.name)
    ET.SubElement(interface, "model", type="virtio")
    for port in range(2):
        serial = ET.SubElement(devices, "serial", type="pty")
        ET.SubElement(serial, "target", port=str(port))
    channel = ET.SubElement(devices, "channel", type="unix")
    ET.SubElement(channel, "target", type="virtio", name="org.qemu.guest_agent.0")
    ET.SubElement(ET.SubElement(devices, "graphics", type="vnc"), "listen", type="none")
    return ET.tostring(root, encoding="unicode")
