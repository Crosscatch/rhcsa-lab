"""Publish a guest-configured layer above each untouched installation base."""
import base64
import os
import pty
import select
import subprocess
import time
import tty
import uuid
import xml.etree.ElementTree as ET

from .manager import run
from .model import ROOT, SERVERS, domain_xml, identity
from .provision import check_guest, password, publish


def expect(fd, phrase, timeout):
    deadline = time.monotonic() + timeout
    buffer = b""
    while (left := deadline-time.monotonic()) > 0:
        if select.select([fd], [], [], min(left, 1))[0]:
            buf = os.read(fd, 8192)
            if not buf:
                break
            buffer = (buffer + buf)[-16384:]
            if phrase in buffer:
                return
    raise RuntimeError("Guest template serial initialization timed out")


def configure_serial(domain, secret, script):
    master, slave = pty.openpty()
    tty.setraw(slave)
    child = subprocess.Popen(["virsh","-c","qemu:///system","console",domain.UUIDString(),"serial1","--safe"],
                             stdin=slave,stdout=slave,stderr=slave)
    os.close(slave)
    try:
        expect(master,b"Escape character",10)
        os.write(master,b"\r")
        expect(master,b"login:",30)
        os.write(master,b"root\r")
        expect(master,b"Password:",12)
        os.write(master,secret.encode()+b"\r")
        expect(master,b"#",30)
        # Disable echo before sending an encoded script so its sentinel cannot match input.
        os.write(master,b"stty -echo\r")
        expect(master,b"#",10)
        encoded = base64.b64encode(script).decode()
        marker = uuid.uuid4().hex
        # Split input to respect the guest tty's canonical line limit.
        os.write(master,b"work=$(mktemp)\r")
        for start in range(0,len(encoded),512):
            chunk=encoded[start:start+512]
            os.write(master,f"echo '{chunk}' >> \"$work\"\r".encode())
        os.write(master, (f'base64 -d "$work" | /bin/bash -e && echo {marker}; '
                          'rm -f "$work"; stty echo\r').encode())
        expect(master,marker.encode(),180)
        os.write(master,b"exit\r")
    finally:
        os.close(master)
        child.terminate()
        child.wait(timeout=10)


def prepare(lab, record):
    prepared=record.setdefault("prepared",{})
    for server in SERVERS:
        if server in prepared:
            continue
        machine=lab.top.machines[server]
        name=f"rhcsa-lab-{server}-prepare"
        if lab.object(record,name):
            raise RuntimeError(f"Template preparation guest {name} is active. Shut it down before retrying.")
        existing=lab.object(record,f"rhcsa-lab-{server}")
        if existing and existing.isActive():
            raise RuntimeError("Stop the active lab before building a new template")
        stage=lab.state.reserve(record,f"{server}-template-{uuid.uuid4().hex}.qcow2")
        run("qemu-img","create","-f","qcow2","-F","qcow2","-b",lab.base(server,0),stage)
        xml=ET.fromstring(domain_xml(lab.top,record["owner"],machine,[stage]))
        xml.find("name").text=name
        xml.find("uuid").text=identity(record["owner"],name)
        dom=lab.conn.createXML(ET.tostring(xml,encoding="unicode"),0)
        try:
            check_guest(dom,server)
            configure_serial(dom,password(lab.state),(ROOT/"infrastructure/provisioning/first-boot.sh").read_bytes())
            check_guest(dom,server,launcher="/usr/local/libexec/rhcsa-lab/guest-timeout")
            lab.shutdown(dom)
        finally:
            if lab.object(record,name):
                dom.destroy()
        final=lab.state.reserve(record,f"{server}-prepared-{uuid.uuid4().hex}.qcow2")
        publish(lab,record,stage,final)
        stage.unlink()
        record["files"].remove(stage.name)
        prepared[server]=final.name
        lab.state.write(record)
