from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import pytest

from backend.api import app as module


def test_session_and_attempt_boundaries(tmp_path,monkeypatch):
    monkeypatch.setenv("RHCSA_STATE_DIR",str(tmp_path/"lab"))
    with TestClient(module.app,base_url=module.ORIGIN) as c:
        assert c.get("/api/dashboard").status_code==401
        origin={"Origin":module.ORIGIN}
        assert c.post("/api/session",json={"token":module.token}).status_code==403
        assert c.post("/api/session",headers=origin,json={"token":module.token}).status_code==200
        i=module.db.reserve("slice-01","mock")
        module.db.activate(i,180,{})
        r=c.get("/api/attempts/"+i)
        assert r.status_code==200
        assert "parameters" not in r.text and "hint" not in r.text
        assert c.post(f"/api/attempts/{i}/practice/Q01/solution",headers=origin).status_code==403
        assert c.post(f"/api/attempts/{i}/marks/Q01",headers=origin,json={"completed":True,"flagged":False}).status_code==200
        with pytest.raises(WebSocketDisconnect), c.websocket_connect(f"/api/attempts/{i}/console/servera/0",headers={"origin":"https://other.test"}): pass
        assert c.post("/api/attempts",headers=origin,json={"exam":"slice-01","mode":"mock"}).status_code==422
        assert c.get("/api/dashboard",headers={"host":"untrusted.test"}).status_code==403


def test_practice_reset_scope(tmp_path, monkeypatch):
    from backend.virtualization.guest import CommandResult

    calls = []

    class Lab:
        def __init__(self, state):
            self.top = type("Topology", (), {"subnet": "192.168.100.0/24"})()
            self.conn = type("Connection", (), {"close": lambda self: None})()

    async def record_command(self, argv):
        calls.append((self.server, argv))
        return CommandResult(0, "", "")

    monkeypatch.setenv("RHCSA_STATE_DIR", str(tmp_path / "lab"))
    monkeypatch.setattr(module, "Lab", Lab)
    monkeypatch.setattr(module.Guest, "exec", record_command)
    with TestClient(module.app, base_url=module.ORIGIN) as client:
        headers = {"Origin": module.ORIGIN}
        client.post("/api/session", headers=headers, json={"token": module.token}).raise_for_status()
        with module.state.locked():
            generation = module.state.begin("test")["generation"]
        ident = module.db.reserve("mock-01", "practice")
        module.db.activate(ident, None, generation)
        prefix = f"/api/attempts/{ident}/practice"
        assert client.post(prefix+"/Q08/reset", headers=headers, json={}).status_code == 422
        assert client.post(prefix+"/Q01/reset", headers=headers, json={"confirmed": True}).status_code == 409
        assert client.post(prefix+"/Q08/reset", headers=headers, json={"confirmed": True}).status_code == 200
        assert calls == [("servera", ["/usr/bin/rm", "-f", "--", "/var/tmp/alerts", "/var/tmp/transitions"])]
