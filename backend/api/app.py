import asyncio
import contextlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager
from typing import Literal

import libvirt
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.database.attempts import Attempts, public
from backend.exam_engine.catalog import catalog
from backend.grading.engine import Guest, grade_exam, stage
from backend.terminal.bridge import bridge
from backend.virtualization.manager import Lab
from backend.virtualization.model import ROOT, SERVERS, Topology
from backend.virtualization.provision import check_guest
from backend.virtualization.state import State

ORIGIN = "http://127.0.0.1:8000"
COOKIE = "rhcsa_session"
sessions = {}


def safe_equal(value, expected):
    return hmac.compare_digest((value or "").encode(), expected.encode())


def finish(row):
    ident = row["id"]
    try:
        with state.locked():
            lab = Lab(state)
            try:
                record = lab.begin()
                if record["generation"] != json.loads(row["generation"]):
                    raise RuntimeError("Attempt disks have changed. Manual review required.")
                def save(value):
                    db.update("UPDATE attempts SET checkpoint=? WHERE id=?", (json.dumps(value), ident))
                result = asyncio.run(grade_exam(lab, record, exams[row["exam"]], json.loads(row["checkpoint"]), save))
                status = "review" if result["counts"].get("ERROR") else "finished"
                db.update("UPDATE attempts SET state=?,report=?,error=NULL WHERE id=?",
                          (status, json.dumps(result), ident))
            finally:
                lab.conn.close()
    except Exception as exc:
        db.update("UPDATE attempts SET state='review',error=? WHERE id=?", (str(exc), ident))


async def monitor():
    while True:
        db.expire()
        for row in db.rows("WHERE state='grading'"):
            if not any(key[0] == row["id"] for key in sessions):
                await asyncio.to_thread(finish, row)
        await asyncio.sleep(.4)


@asynccontextmanager
async def lifespan(app):
    global db, state, exams, token
    if os.getuid() == 0:
        raise RuntimeError("Use an unprivileged account")
    state = State()
    with state.locked():
        db = Attempts(state.private / "attempts.sqlite3")
        path = state.private / "session-token"
        if not path.exists():
            with path.open("x") as out:
                os.fchmod(out.fileno(), 0o600)
                out.write(secrets.token_urlsafe(32))
        token = path.read_text()
        db.update("UPDATE attempts SET state='error',error='Preparation interrupted. Start a fresh attempt.' WHERE state='preparing'", ())
    exams = catalog()
    print(f"Open {ORIGIN}/#token={token}", flush=True)
    worker = asyncio.create_task(monitor())
    try:
        yield
    finally:
        worker.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await worker


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def authenticate(req: Request, call_next):
    if req.headers.get("host") != "127.0.0.1:8000":
        return JSONResponse({"detail":"Invalid host"}, 403)
    if req.url.path.startswith("/api/"):
        if req.method != "GET" and req.headers.get("origin") != ORIGIN:
            return JSONResponse({"detail":"Invalid origin"}, 403)
        if req.url.path != "/api/session" and not safe_equal(req.cookies.get(COOKIE), token):
            return JSONResponse({"detail":"Open the private URL printed by ./lab.sh web"}, 401)
    response = await call_next(req)
    response.headers.update({"Cache-Control":"no-store", "Referrer-Policy":"no-referrer",
                             "X-Frame-Options":"DENY", "X-Content-Type-Options":"nosniff"})
    return response


class Login(BaseModel):
    token: str


@app.post("/api/session")
def login(data: Login):
    if not safe_equal(data.token, token):
        raise HTTPException(403, "Invalid session token")
    response = JSONResponse({"ok":True})
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict")
    return response


@app.get("/api/dashboard")
def dashboard():
    db.expire()
    statuses = {}
    try:
        lab = Lab(state)
        try:
            for server in SERVERS:
                dom = lab.object(state.read(), "rhcsa-lab-" + server) if state.file.exists() else None
                statuses[server] = ("running" if dom.isActive() else "shut off") if dom else "unprovisioned"
        finally:
            lab.conn.close()
    except Exception as exc:
        statuses = {s: f"Unavailable: {exc}" for s in SERVERS}
    return dict(exams=[dict(id=e.id, title=e.title, description=e.description, difficulty=e.difficulty,
                duration_minutes=e.duration_minutes, total_points=e.total_points, count=len(e.questions))
                for e in exams.values()], attempts=[public(r) for r in db.rows("ORDER BY rowid DESC")],
                servers=statuses, now=time.time())


def attempt(ident, active=False, practice=False):
    try:
        row = db.get(ident)
    except KeyError:
        raise HTTPException(404, "Unknown attempt")
    if active and row["state"] != "active":
        raise HTTPException(409, "Attempt is closed")
    if practice and row["mode"] != "practice":
        raise HTTPException(403, "Only available in practice mode")
    return row


class Start(BaseModel):
    exam: str
    mode: Literal["mock","practice"]
    confirm_reset: bool = False


@app.post("/api/attempts")
def start(req: Start):
    if not req.confirm_reset or req.exam not in exams:
        raise HTTPException(422, "A valid exam and explicit disk reset confirmation are required")
    try:
        ident = db.reserve(req.exam, req.mode)
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Resume the current attempt or complete its grading review")
    try:
        lab = Lab(state)
        try:
            with state.locked():
                record = lab.begin()
                if set(record["ready"]) != set(SERVERS):
                    raise RuntimeError("Provision both guests with ./install.sh first")
                if set(record.get("prepared", {})) != set(SERVERS):
                    raise RuntimeError("Finish template preparation with ./install.sh first")
                if exams[req.exam].setup and set(record.get("scenarios", {}).get(req.exam, {})) != set(SERVERS):
                    raise RuntimeError("Provision this exam scenario with ./install.sh first")
                record["selected_exam"] = req.exam
                lab.replace(record, SERVERS)
                lab.start(record, SERVERS)
                for s in SERVERS:
                    check_guest(lab.domain(record,s),s)
                db.activate(ident, exams[req.exam].duration_minutes if req.mode == "mock" else None, record["generation"])
        finally:
            lab.conn.close()
    except Exception as exc:
        db.update("UPDATE attempts SET state='error',error=? WHERE id=?", (str(exc),ident))
        raise HTTPException(503, str(exc))
    return public(db.get(ident))


@app.get("/api/attempts/{ident}")
def detail(ident: str):
    row = attempt(ident)
    exam = exams[row["exam"]]
    return dict(attempt=public(row), now=time.time(), questions=[dict(id=q.id,title=q.title,
        description=q.description,server=q.server,points=q.points,topic=q.topic,
        resettable=row["mode"] == "practice" and bool(q.reset_outputs),
        subtasks=[dict(id=t.id,description=t.description,points=t.points,server=t.server or q.server)
        for t in q.subtasks]) for q in exam.questions])


class Mark(BaseModel):
    completed: bool
    flagged: bool


def question(row, qid):
    for q in exams[row["exam"]].questions:
        if q.id == qid:
            return q
    raise HTTPException(404, "Unknown question")


@app.post("/api/attempts/{ident}/marks/{qid}")
def mark(ident: str, qid: str, data: Mark):
    question(attempt(ident, True), qid)
    try:
        db.mark(ident, qid, data.completed, data.flagged)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"ok":True}


@app.post("/api/attempts/{ident}/submit")
def submit(ident: str):
    attempt(ident, True)
    db.update("UPDATE attempts SET state='grading',ended=? WHERE id=? AND state='active'", (time.time(),ident))
    return public(db.get(ident))


@app.post("/api/attempts/{ident}/retry")
def retry(ident: str):
    if not db.update("UPDATE attempts SET state='grading',error=NULL WHERE id=? AND state='review'", (ident,)):
        raise HTTPException(409, "Only grading reviews can be retried")
    return {"ok":True}


@app.post("/api/attempts/{ident}/archive")
def archive_review(ident: str):
    if not db.update("UPDATE attempts SET state='incomplete' WHERE id=? AND state='review'", (ident,)):
        raise HTTPException(409, "Only attempts awaiting review can be archived")
    return public(db.get(ident))


@app.post("/api/attempts/{ident}/machines/{server}/reboot")
def reboot_guest(ident: str, server: Literal["servera", "serverb"]):
    with state.locked():
        row = attempt(ident, True)
        lab = Lab(state)
        try:
            record = state.read()
            if record["generation"] != json.loads(row["generation"]):
                raise HTTPException(409, "Attempt disks changed")
            dom = lab.domain(record, server)
            if not dom.isActive():
                raise HTTPException(409, "Guest is shut off")
            dom.reboot()
        except libvirt.libvirtError as exc:
            raise HTTPException(503, str(exc))
        finally:
            lab.conn.close()
    return {"state": "reboot requested"}


@app.post("/api/attempts/{ident}/credentials")
def credentials(ident: str):
    attempt(ident, True)
    return {"user":"root", "password":(state.private / "console-password").read_text().strip()}


class ConfirmReset(BaseModel):
    confirmed: Literal[True]


@app.post("/api/attempts/{ident}/practice/{qid}/reset")
def reset_question(ident: str, qid: str, confirmation: ConfirmReset):
    row = attempt(ident, True, True)
    q = question(row, qid)
    if not q.reset_outputs:
        raise HTTPException(409, "This question shares resources with other tasks.")
    with state.locked():
        row = attempt(ident, True, True)
        record = state.read()
        if record["generation"] != json.loads(row["generation"]):
            raise HTTPException(409, "Attempt disks changed")
        lab = Lab(state)
        try:
            result = asyncio.run(Guest(lab, record, q.server).exec(["/usr/bin/rm", "-f", "--", *q.reset_outputs]))
            if result.code:
                raise HTTPException(409, "Could not remove the question output files.")
        finally:
            lab.conn.close()
    return {"text": "Question output files removed."}


@app.post("/api/attempts/{ident}/practice/{qid}/{action}")
async def practice(ident: str, qid: str, action: Literal["hint","solution","check"], subtask: str | None=None):
    row = attempt(ident, True, True)
    q = question(row,qid)
    if action == "hint":
        return {"text":q.hint}
    if action == "solution":
        solution = (ROOT / "exams" / row["exam"] / "solutions" / (q.id+".md")).read_text()
        return {"text": solution.replace("192.168.100.0/24", str(Topology.load().subnet))}
    tasks = {t.id for t in q.subtasks}
    if subtask and subtask not in tasks:
        raise HTTPException(422,"Unknown subtask")
    lab = Lab(state)
    try:
        exam = exams[row["exam"]]
        all_tasks = {t.id:t for item in exam.questions for t in item.subtasks}
        selected = {subtask} if subtask else tasks.copy()
        for t in reversed(list(all_tasks.values())):
            if t.id in selected:
                selected.update(t.dependencies)
        results = await stage(exam,{s:Guest(lab,state.read(),s) for s in SERVERS},selected)
        return {"results":[r for k,r in results.items() if k in ({subtask} if subtask else tasks)]}
    finally:
        lab.conn.close()


@app.websocket("/api/attempts/{ident}/console/{server}/{port}")
async def console(ws: WebSocket, ident: str, server: str, port: int):
    key = (ident,server,port)
    if (ws.headers.get("host") != "127.0.0.1:8000" or ws.headers.get("origin") != ORIGIN
        or not safe_equal(ws.cookies.get(COOKIE), token) or server not in SERVERS or port not in (0,1)):
        return await ws.close(code=1008)
    try:
        row = attempt(ident, True)
    except HTTPException:
        return await ws.close(code=1008)
    if key in sessions:
        return await ws.close(code=1008)
    sessions[key] = True
    lab = None
    try:
        lab = Lab(state)
        record = state.read()
        if record["generation"] != json.loads(row["generation"]):
            return await ws.close(code=1008)
        dom = lab.domain(record,server)
        if not dom.isActive():
            return await ws.close(code=1013)
        await bridge(ws,dom,port,lambda: db.is_open(ident))
    except (OSError, RuntimeError, libvirt.libvirtError):
        with contextlib.suppress(RuntimeError):
            await ws.close(code=1013)
    finally:
        sessions.pop(key,None)
        if lab:
            lab.conn.close()


if (ROOT / "frontend/dist").is_dir():
    app.mount("/", StaticFiles(directory=ROOT / "frontend/dist",html=True))
