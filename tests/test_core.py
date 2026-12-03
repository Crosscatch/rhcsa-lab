import asyncio
import base64
import json
import shutil
import sqlite3
import subprocess
import uuid
import xml.etree.ElementTree as ET

import pytest
import yaml

from backend.database.attempts import Attempts
from backend.exam_engine.catalog import catalog, load_exam
from backend.grading.engine import stage, summarize, wait_boot
from backend.virtualization import guest
from backend.virtualization.manager import Lab
from backend.virtualization.model import ROOT, Topology, domain_xml, network_xml, owned
from backend.virtualization.state import State


@pytest.mark.parametrize("mutation", ["points","unknown","duplicate","dependency","parameter","path","yaml_key"])
def test_validation(tmp_path, mutation):
    folder = tmp_path / "slice-01"
    shutil.copytree(ROOT / "exams/slice-01", folder)
    p = folder / "questions/q01.yaml"
    q = yaml.safe_load(p.read_text())
    t = q["subtasks"][0]
    if mutation == "points": t["points"] += 1
    if mutation == "unknown": t["check"] = "run_shell"
    if mutation == "duplicate": t["id"] = q["subtasks"][1]["id"]
    if mutation == "dependency": t["dependencies"] = ["absent"]
    if mutation == "parameter": t["parameters"]["group"] = "x; id"
    p.write_text(yaml.safe_dump(q))
    if mutation == "path":
        meta = folder / "exam.yaml"
        meta.write_text(meta.read_text().replace("q01.yaml","../q01.yaml"))
    if mutation == "yaml_key": p.write_text(p.read_text()+"title: Duplicate\n")
    with pytest.raises(ValueError): load_exam(folder)


def test_timer_marks_and_reopen(tmp_path,monkeypatch):
    now = [1000.]
    monkeypatch.setattr("backend.database.attempts.time.time",lambda:now[0])
    p=tmp_path/"attempts.db"
    db=Attempts(p)
    i=db.reserve("slice-01","mock")
    db.activate(i,3,{})
    db.mark(i,"Q01",True,False)
    assert Attempts(p).get(i)["deadline"]==1180
    with pytest.raises(sqlite3.IntegrityError): db.reserve("slice-01","practice")
    now[0]=1190
    assert db.get(i)["ended"]==1180
    assert db.get(i)["state"]=="grading"
    assert db.get(i)["report"] is None
    with pytest.raises(ValueError): db.mark(i,"Q01",False,True)


def test_qga_polling(monkeypatch):
    replies=iter([{"pid":9},{"exited":False},{"exited":True,"exitcode":1,
        "out-data":base64.b64encode(b"observed").decode(),"err-data":base64.b64encode(b"reason").decode()}])
    monkeypatch.setattr(guest,"request",lambda *args:next(replies))
    result=asyncio.run(guest.execute(None,["true"]))
    assert result==guest.CommandResult(1,"observed","reason")


@pytest.mark.parametrize("bad",[{"exitcode":124},{"exitcode":0,"out-truncated":True},{"signal":9}])
def test_guest_failures(monkeypatch,bad):
    replies=iter([{"pid":1},{"exited":True,**bad}])
    monkeypatch.setattr(guest,"request",lambda *args:next(replies))
    with pytest.raises(guest.AgentError): asyncio.run(guest.execute(None,["true"]))


def test_ownership_and_isolation():
    owner=str(uuid.uuid4())
    top=Topology.load()
    network=network_xml(top,owner)
    assert owned(network,owner,top.name)
    assert not owned(network,str(uuid.uuid4()),top.name)
    assert ET.fromstring(network).find("forward") is None
    for server,m in top.machines.items():
        xml=ET.fromstring(domain_xml(top,owner,m,[f"/example/disk{i}" for i in range(len(m.disks))]))
        assert len(xml.findall("devices/disk"))==len(m.disks)
        assert len(xml.findall("devices/serial"))==2
        assert xml.find("devices/filesystem") is None
        assert xml.find("devices/graphics/listen").get("type")=="none"


def test_state_and_all_disk_overlays(tmp_path):
    if not shutil.which("qemu-img"): pytest.skip("qemu-img is required")
    state=State(tmp_path/"state")
    lab=Lab(state,conn=object())
    with state.locked():
        rec=lab.begin()
        foreign=state.images/"foreign"
        foreign.write_text("mine")
        with pytest.raises(RuntimeError): state.reserve(rec,"foreign")
        with pytest.raises(ValueError): state.reserve(rec,"../escape")
        for server,m in lab.top.machines.items():
            for i in range(len(m.disks)):
                base=state.reserve(rec,lab.base(server,i).name)
                subprocess.run(["qemu-img","create","-f","qcow2",base,"1M"],check=True)
            old=lab.overlays(rec,server,"old")
            new=lab.overlays(rec,server,"new")
            assert len(set(old+new))==len(m.disks)*2
            assert lab.overlays(rec,server,"new")==new


def test_persistence_requires_changed_boot():
    class Guest:
        async def exec(self,argv): return guest.CommandResult(0,"a"*36,"")
    with pytest.raises(guest.AgentError): asyncio.run(wait_boot(Guest(),"a"*36,timeout=0))


def test_scoring_partial_and_infrastructure():
    exam=catalog()["slice-01"]
    class Fake:
        async def exec(self,argv):
            if argv[0]=="getent" and argv[1]=="group": return guest.CommandResult(0,"dispatch:x:4200:","")
            if argv[0]=="id": raise guest.AgentError("Agent unavailable")
            return guest.CommandResult(2,"","")
    q=exam.questions[0]
    subset=exam.model_copy(update={"questions":[q],"total_points":10})
    pre=asyncio.run(stage(subset,{"servera":Fake()}))
    report=summarize(subset,pre,{})
    assert report["earned"]==3 and report["outcome"]=="Review required"
    assert report["counts"]=={"PASS":1,"FAIL":1,"ERROR":1}
    post={k:{**v,"status":"FAIL"} for k,v in pre.items()}
    assert summarize(subset,pre,post)["earned"]==0


def test_full_reset_and_cli_provision_reuse(tmp_path, monkeypatch):
    """Use libvirt's test driver to exercise management and real QCOW2 generation."""
    import libvirt
    from backend.virtualization import provision as provisioning
    from backend.virtualization import prepare as preparation
    state = State(tmp_path / "owned")
    lab = Lab(state, libvirt.open("test:///default"))
    monkeypatch.setattr(lab, "check_conflicts", lambda bridge=None: None)
    monkeypatch.setattr(libvirt.virNetwork, "bridgeName", lambda _: "test-bridge")
    monkeypatch.setattr(provisioning, "dvd_info", lambda dvd: "test fixture")
    monkeypatch.setattr(preparation, "prepare", lambda *args: None)
    monkeypatch.setattr("backend.virtualization.scenarios.build_scenario", lambda *args: None)
    with state.locked():
        record = lab.begin()
        for server, machine in lab.top.machines.items():
            for i in range(len(machine.disks)):
                base = state.reserve(record, lab.base(server, i).name)
                subprocess.run(["qemu-img","create","-f","qcow2",base,"1M"],check=True)
            record["ready"].append(server)
        state.write(record)
        provisioning.provision(lab, tmp_path / "unused")
        initial = state.read()
        provisioning.provision(lab, tmp_path / "unused")
        assert state.read() == initial
        lab.start(initial, ["servera"])
        assert lab.domain(initial,"servera").isActive()
        lab.shutdown(lab.domain(initial,"servera"))
        original_generations = initial["generation"].copy()
        lab.replace(initial, ["servera"])
        current = state.read()
        assert current["generation"]["servera"] != original_generations["servera"]
        assert current["generation"]["serverb"] == original_generations["serverb"]
        assert all(lab.base("servera",i).exists() for i in range(4))
        assert lab.conn.lookupByName("test").name() == "test"
        lab.uninstall(current)
        assert lab.conn.lookupByName("test").name() == "test"


def test_guest_maintenance_identified_after_reboot():
    from backend.grading.engine import MaintenanceBoot

    class Guest:
        async def exec(self, argv):
            value = "b"*36 if argv[0] == "cat" else "maintenance"
            return guest.CommandResult(0, value, "")

    with pytest.raises(MaintenanceBoot, match="maintenance mode"):
        asyncio.run(wait_boot(Guest(), "a"*36))


def test_cli_reset_preserves_active_attempt(tmp_path, monkeypatch):
    from backend import cli
    from backend.database.attempts import Attempts

    state = State(tmp_path / "lab")
    with state.locked():
        record = state.begin("test")
        record["generation"] = {"servera": "old", "serverb": "retained"}
        state.write(record)
        db = Attempts(state.private / "attempts.sqlite3")
        ident = db.reserve("mock-01", "mock")
        db.activate(ident, 180, record["generation"])
        deadline = db.get(ident)["deadline"]

        class Lab:
            def replace(self, record, servers):
                assert servers == ["servera"]
                record["generation"]["servera"] = "fresh"
                state.write(record)

        lab = Lab()
        lab.state = state
        monkeypatch.setattr(cli, "confirm", lambda action: None)
        cli.reset_disks(lab, record, ["servera"])
        after = db.get(ident)
        assert json.loads(after["generation"]) == {"servera": "fresh", "serverb": "retained"}
        assert after["state"] == "active" and after["deadline"] == deadline
