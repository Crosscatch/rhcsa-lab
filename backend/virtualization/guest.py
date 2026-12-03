"""Bounded, structured QGA calls. Only host-owned checks supply argv."""
import asyncio
import base64
import json
import math
import time
from dataclasses import dataclass

import libvirt_qemu


class AgentError(RuntimeError):
    pass


@dataclass
class CommandResult:
    code: int
    stdout: str
    stderr: str


def request(domain, command, arguments=None, timeout=5):
    payload = {"execute": command}
    if arguments is not None:
        payload["arguments"] = arguments
    try:
        raw = libvirt_qemu.qemuAgentCommand(domain, json.dumps(payload), timeout, 0)
        reply = json.loads(raw)
        if "error" in reply:
            raise AgentError(str(reply["error"]))
        return reply["return"]
    except Exception as exc:
        raise AgentError(f"{command}: {exc}") from exc


async def execute(domain, argv, timeout=12, launcher="/usr/local/libexec/rhcsa-lab/guest-timeout"):
    # Guest timeout also stops processes if the host stops polling.
    deadline = time.monotonic() + timeout + 4
    args = {"path": launcher, "arg": ["-k", "1", str(timeout), *argv],
            "capture-output": True}
    proc = await asyncio.to_thread(request, domain, "guest-exec", args)
    while (left := deadline - time.monotonic()) > 0:
        status = await asyncio.to_thread(request, domain, "guest-exec-status",
                                        {"pid": proc["pid"]}, min(5, math.ceil(left)))
        if status["exited"]:
            if any(status.get(k) for k in ("out-truncated", "err-truncated")):
                raise AgentError("Guest output exceeded the transport limit")
            def decode(key):
                return base64.b64decode(status.get(key, ""), validate=True).decode(errors="replace")
            if "exitcode" not in status:
                raise AgentError(f"Guest probe terminated by signal {status.get('signal')}")
            if status["exitcode"] in (124, 137):
                raise AgentError("Guest probe exceeded the execution deadline")
            return CommandResult(status["exitcode"], decode("out-data"), decode("err-data"))
        await asyncio.sleep(.15)
    raise AgentError("Guest agent polling deadline expired")
