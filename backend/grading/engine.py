import asyncio
from collections import Counter, defaultdict
import time

from backend.virtualization.guest import AgentError, execute
from .checks import REGISTRY


class Guest:
    def __init__(self, lab, record, server):
        self.lab, self.record, self.server = lab, record, server
        self.subnet = lab.top.subnet

    async def exec(self, argv):
        return await execute(self.lab.domain(self.record, self.server), argv)

    def ip(self, server):
        return str(self.lab.top.machines[server].address)


class MaintenanceBoot(RuntimeError):
    """The guest reached systemd maintenance mode after a confirmed reboot."""


async def stage(exam, contexts, selected=None, unavailable=None, previous=None, after_reboot=False):
    evidence = dict(previous or {})
    results = {}
    unavailable = unavailable or {}
    for q in exam.questions:
        for t in q.subtasks:
            if selected is not None and t.id not in selected:
                continue
            server = t.server or q.server
            start = time.monotonic()
            actual = ""
            failed = [d for d in t.dependencies if evidence.get(d, {}).get("status") != "PASS"]
            if server in unavailable:
                problem = unavailable[server]
                status = "BLOCKED" if isinstance(problem, MaintenanceBoot) else "ERROR"
                reason = str(problem)
            elif failed:
                status, reason = "BLOCKED", "Prerequisite incomplete: " + ", ".join(failed)
            else:
                try:
                    model, fn = REGISTRY[(t.post_check if after_reboot else None) or t.check]
                    correct, actual = await fn(contexts[server], model.model_validate(t.parameters))
                    status = "PASS" if correct else "FAIL"
                    reason = "Required state verified." if correct else "Observed state differs from the requirement."
                except Exception as exc:
                    status, reason = "ERROR", f"Could not evaluate this requirement: {exc}"
            results[t.id] = dict(question=q.id, subtask=t.id, topic=q.topic, server=server,
                                 available=t.points, earned=t.points if status == "PASS" else 0,
                                 status=status, expected=t.description, actual=actual or "No matching state observed",
                                 explanation=reason, seconds=round(time.monotonic()-start, 3))
            evidence[t.id] = results[t.id]
    return results


def summarize(exam, pre, post):
    counts = Counter()
    topics, servers = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    details = []
    for key, first in pre.items():
        second = post.get(key)
        states = {first["status"], second["status"] if second else first["status"]}
        status = next(s for s in ("ERROR", "BLOCKED", "FAIL", "PASS") if s in states)
        earned = first["available"] if status == "PASS" else 0
        counts[status] += 1
        for bucket in (topics[first["topic"]], servers[first["server"]]):
            bucket[0] += earned
            bucket[1] += first["available"]
        details.append(dict(subtask=key, earned=earned, status=status, pre=first, post=second))
    score = sum(r["earned"] for r in details)
    return dict(earned=score, maximum=exam.total_points, percentage=round(100*score/exam.total_points, 1),
                outcome="Review required" if counts["ERROR"] else
                ("Practice pass" if score >= exam.passing_threshold else "Practice fail"),
                counts=dict(counts), topics=dict(topics), servers=dict(servers), details=details)


async def boot_id(guest):
    r = await guest.exec(["cat", "/proc/sys/kernel/random/boot_id"])
    if r.code or len(r.stdout.strip()) != 36:
        raise AgentError("Could not read the guest boot ID")
    return r.stdout.strip()


async def wait_boot(guest, before, timeout=150):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if await boot_id(guest) != before:
                state = await guest.exec(["systemctl", "is-system-running"])
                if state.stdout.strip() == "maintenance":
                    raise MaintenanceBoot("The guest booted into maintenance mode. Inspect its boot configuration through the console.")
                if state.stdout.strip() in ("running", "degraded"):
                    return
        except MaintenanceBoot:
            raise
        except Exception:
            pass
        await asyncio.sleep(1)
    raise AgentError("Boot ID did not change or guest agent unavailable. Inspect the console to diagnose boot failure.")


async def grade_exam(lab, record, exam, checkpoint, save):
    contexts = {s: Guest(lab, record, s) for s in lab.top.machines}
    # Persist transient evidence before the first reboot; resume a grading interruption.
    if "pre" not in checkpoint:
        checkpoint["pre"] = await stage(exam, contexts)
        save(checkpoint)
    else:
        pre = checkpoint["pre"]
        retry = {k for k,v in pre.items() if v["status"] in ("ERROR", "BLOCKED")
                 and v["server"] not in checkpoint.get("boots", {})}
        if retry:
            pre.update(await stage(exam, contexts, retry, previous=pre))
            save(checkpoint)
    pre = checkpoint["pre"]
    selected = {t.id for q in exam.questions for t in q.subtasks if t.persistent}
    errors = {r["server"]: "Reboot deferred until current-state evidence is available."
              for r in pre.values() if r["status"] == "ERROR"}
    boots = checkpoint.setdefault("boots", {})
    for server in sorted({pre[k]["server"] for k in selected}, reverse=True):
        if server in errors:
            continue
        guest = contexts[server]
        try:
            now = await boot_id(guest)
            if server not in boots:
                boots[server] = now
                save(checkpoint)
            if boots[server] == now:
                lab.domain(record, server).reboot()
            await wait_boot(guest, boots[server])
        except Exception as exc:
            errors[server] = exc
    post = await stage(exam, contexts, selected, errors, previous=pre, after_reboot=True)
    return summarize(exam, pre, post)

