"""Opt-in commissioning on disposable overlays. Never use a student's active disk."""
import asyncio
import os
import json
import re
from pathlib import Path
import subprocess
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET

import pytest

from backend.exam_engine.catalog import catalog
from backend.grading.engine import Guest, grade_exam, stage
from backend.terminal.bridge import bridge
from backend.virtualization.manager import Lab
from backend.virtualization.model import SERVERS, domain_xml, identity
from backend.virtualization.provision import check_guest
from backend.virtualization.guest import execute
from backend.virtualization.model import ROOT

pytestmark = pytest.mark.skipif(os.getenv("RHCSA_LIVE_TEST") != "1", reason="requires opt-in and two provisioned RHEL bases")


class TestLabView:
    __test__ = False

    def __init__(self, lab, domains):
        self.top, self.domains = lab.top, domains

    def domain(self, record, server):
        return self.domains[server]


async def serial_probe(domain):
    """Request a real tty login prompt. Leave authentication to the student."""
    class Client:
        def __init__(self):
            self.data = bytearray()
            self.prompt = asyncio.Event()
        async def accept(self): pass
        async def send_bytes(self, data):
            self.data.extend(data)
            if b"login:" in self.data:
                self.prompt.set()
        async def receive(self):
            await asyncio.sleep(.6)
            return {"type":"websocket.disconnect"} if self.prompt.is_set() else {"type":"websocket.receive","bytes":b"\r"}
        async def close(self,code): pass
    client = Client()
    await asyncio.wait_for(bridge(client, domain, 0, lambda: not client.prompt.is_set()), 40)
    assert client.prompt.is_set(), bytes(client.data[-180:])


def websocket_probe(view, work, monkeypatch):
    """Drive the production WebSocket route against a disposable real guest."""
    from fastapi.testclient import TestClient
    from backend.api import app as api
    from backend.virtualization.state import State

    isolated = State(Path(work) / "application")
    with isolated.locked():
        record = isolated.begin("test topology")
        record["generation"] = {s: dom.UUIDString() for s, dom in view.domains.items()}
        isolated.write(record)
    class ConnectionView(TestLabView):
        class Connection:
            def close(self):
                pass
        conn = Connection()

    with monkeypatch.context() as patch:
        patch.setenv("RHCSA_STATE_DIR", str(isolated.root))
        patch.setattr(api, "Lab", lambda state: ConnectionView(view, view.domains))
        with TestClient(api.app,base_url=api.ORIGIN) as client:
            origin = {"origin": api.ORIGIN}
            assert client.post("/api/session",json={"token":api.token},headers=origin).is_success
            ident = api.db.reserve("slice-01","mock")
            api.db.activate(ident,180,record["generation"])
            for server in SERVERS:
                with client.websocket_connect(f"ws://127.0.0.1:8000/api/attempts/{ident}/console/{server}/1",headers=origin) as ws:
                    buf = bytearray()
                    while b"login:" not in buf:
                        buf.extend(ws.receive_bytes())
                        if b"Escape character" in buf:
                            ws.send_bytes(b"\r")
                    assert b"login:" in buf
            assert client.get("/api/attempts/"+ident).json()["attempt"]["state"]=="active"


async def verify(view):
    exam=catalog()["slice-01"]
    contexts={s:Guest(view,{},s) for s in SERVERS}

    async def command(server,argv):
        r=await contexts[server].exec(argv)
        assert r.code==0, (server,argv[0],r.stderr)
        return r.stdout

    for s in SERVERS:
        await serial_probe(view.domains[s])
        disks=await command(s,["lsblk","-dn","-o","NAME"])
        assert sum(line.startswith("vd") for line in disks.splitlines())==len(view.top.machines[s].disks)
    pre=await stage(exam,contexts)
    assert all(r["status"] in ("FAIL","BLOCKED") for r in pre.values()), pre
    await command("servera",["groupadd","-g","4200","dispatch"])
    partial=await stage(exam,contexts)
    assert sum(r["earned"] for r in partial.values())==3, partial
    # These scripts target disposable guest filesystems only.
    for q in ("Q01","Q03","Q20","Q16"):
        from backend.virtualization.model import ROOT
        script=(ROOT/"exams/slice-01/solutions"/(q+".md")).read_text()
        if q=="Q01": script="\n".join(script.splitlines()[1:])
        await command("servera",["/bin/bash","-eu","-c",script])
    await command("serverb",["/bin/bash","-eu","-c",f"""
        install -d /srv/briefing
        echo 'Field briefing ready' > /srv/briefing/notice.txt
        chmod 0644 /srv/briefing/notice.txt
        echo '/srv/briefing {view.top.subnet}(ro,root_squash,sync)' > /etc/exports.d/briefing.exports
        systemctl enable --now nfs-server
        exportfs -ra
        firewall-cmd --permanent --add-service=nfs
        firewall-cmd --add-service=nfs
    """])
    await command("servera",["/bin/bash","-eu","-c","""
        mkdir -p /mnt/briefing
        echo 'serverb.lab.local:/srv/briefing /mnt/briefing nfs4 defaults,_netdev 0 0' >> /etc/fstab
        mount /mnt/briefing
    """])
    report=await grade_exam(view,{},exam,{},lambda _:None)
    failed=[r for r in report["details"] if r["status"]!="PASS"]
    assert report["earned"]==50 and not failed, failed
    for dom in view.domains.values():
        await serial_probe(dom)


async def verify_script_timeout(guest):
    from backend.grading.checks import REGISTRY

    schema, evaluate = REGISTRY["script_cases"]
    params = schema(args=["/usr/bin/sleep", json.dumps([[["30"], 0, "", ""]])],
                    expected="all cases passed")
    correct, actual = await evaluate(guest, params)
    assert not correct and actual == "script timed out", actual


async def verify_full(view, output):
    exam = catalog()["mock-01"]
    guests = {s: Guest(view, {}, s) for s in SERVERS}
    await verify_script_timeout(guests["servera"])
    baseline = await stage(exam, guests)
    initial_points = sum(r["earned"] for r in baseline.values())
    initial_errors = [r for r in baseline.values() if r["status"] == "ERROR"]
    output.write_text(json.dumps({"baseline":baseline}, indent=2))
    assert not initial_errors, [(r["subtask"],r["explanation"]) for r in initial_errors]
    assert initial_points == 0, [(k,v["actual"]) for k,v in baseline.items() if v["earned"]]
    solution_errors = []
    pubkey = ""
    for q in exam.questions:
        md = (ROOT / "exams/mock-01/solutions" / (q.id+".md")).read_text()
        blocks = re.findall(r"On (Server[ABab])[^\n]*\n\s*```bash\n(.*?)\n```",md,re.S)
        assert blocks, q.id
        for server, script in blocks:
            server = server.lower()
            script = script.replace("PUBLIC_KEY_FROM_SERVERA",pubkey).replace("192.168.100.0/24",str(view.top.subnet))
            result = await execute(view.domains[server], ["systemd-run", "--quiet", "--wait", "--pipe",
                "--collect", "--expand-environment=no", "/bin/bash", "-eu", "-o", "pipefail", "-c", script], timeout=120)
            if result.code:
                solution_errors.append((q.id,server,result.stderr[-1500:],result.stdout[-500:]))
                continue
            if q.id == "Q06" and server == "servera":
                pubkey = result.stdout.strip().splitlines()[-1]
                assert pubkey.startswith("ssh-ed25519 ")
        if q.id=="Q01":
            partial=await stage(exam,guests,{t.id for t in q.subtasks})
            output.write_text(json.dumps({"baseline":baseline,"partial":partial},indent=2))
    report=await grade_exam(view,{},exam,{},lambda _:None)
    output.write_text(json.dumps({"baseline":baseline,"partial":partial,"solution_errors":solution_errors,"solved":report},indent=2))
    assert not solution_errors, solution_errors
    assert sum(r["earned"] for r in partial.values()) == 10, partial
    assert report["earned"]==300, [(r["subtask"],r["status"],r["pre"]["actual"], (r["post"] or {}).get("actual")) for r in report["details"] if r["status"]!="PASS"]


@pytest.mark.parametrize("exam_name", ["slice-01","mock-01"])
def test_actual_guest_exam(monkeypatch, exam_name):
    lab=Lab()
    with lab.state.locked(), tempfile.TemporaryDirectory(prefix="integration-",dir=lab.state.images) as work:
        rec=lab.begin()
        assert set(rec["ready"])==set(SERVERS)
        if any(lab.domain(rec,s).isActive() for s in SERVERS):
            pytest.fail("Power off the ordinary lab before the disposable integration test")
        lab.network(rec)
        os.chmod(work,0o711)
        domains={}
        try:
            for s,m in lab.top.machines.items():
                disks=[]
                for i in range(len(m.disks)):
                    disk=Path(work)/f"{s}-{i}.qcow2"
                    base = lab.template(rec,s,i) if exam_name=="slice-01" else lab.state.path(rec["scenarios"][exam_name][s][i])
                    subprocess.run(["qemu-img","create","-f","qcow2","-F","qcow2","-b",base,disk],check=True)
                    disks.append(disk)
                xml=ET.fromstring(domain_xml(lab.top,rec["owner"],m,disks))
                name=f"rhcsa-verify-{s}-{uuid.uuid4().hex[:8]}"
                xml.find("name").text=name
                xml.find("uuid").text=identity(rec["owner"],name)
                domains[s]=lab.conn.createXML(ET.tostring(xml,encoding="unicode"),0)
                check_guest(domains[s],s)
            view = TestLabView(lab,domains)
            if exam_name=="slice-01":
                websocket_probe(view, work, monkeypatch)
                asyncio.run(verify(view))
            else:
                asyncio.run(verify_full(view,lab.state.private/"last-verification-mock-01.json"))
        finally:
            for dom in domains.values():
                if dom.isActive(): dom.destroy()
            lab.conn.close()
