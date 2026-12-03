import asyncio
import json

import pytest

from backend.exam_engine.catalog import catalog
from backend.grading.checks import REGISTRY
from backend.virtualization.guest import AgentError, CommandResult

SAMPLES={
    "group":"dispatch:x:4200:",
    "account":"analyst:x:4210:4210::/home/analyst:/bin/bash",
    "membership":"analyst dispatch",
    "directory_owner":"directory|root|wheel",
    "directory_mode":"directory|770",
    "volume":json.dumps({"report":[{"seg":[dict(vg_name="dispatchvg",lv_name="records",lv_size="512.00",devices="/dev/vdc(0)")]}]}),
    "mount":json.dumps({"filesystems":[{"source":"/dev/dm-0","fstype":"xfs"}]}),
    "selinux_context":"unconfined_u:object_r:httpd_sys_content_t:s0",
    "selinux_default":"system_u:object_r:httpd_sys_content_t:s0",
    "nfs_export":"/srv/briefing  192.168.100.0/24(ro,root_squash,sync)",
    "file_content":"Field briefing ready"
}
WRONG={"volume":SAMPLES["volume"].replace("512.00","480.00"),"mount":SAMPLES["mount"].replace("xfs","ext4")}

PARTIAL = {
    "group": "dispatch:x:4201:",
    "account": SAMPLES["account"].replace("/bin/bash", "/bin/sh"),
    "membership": "analyst dispatcher",
    "directory_owner": "directory|root|users",
    "directory_mode": "directory|750",
    "volume": WRONG["volume"],
    "mount": WRONG["mount"],
    "selinux_context": "unconfined_u:object_r:default_t:s0",
    "selinux_default": "system_u:object_r:default_t:s0",
    "nfs_export": SAMPLES["nfs_export"].replace("root_squash", "no_root_squash"),
    "file_content": "Field briefing",
}


@pytest.mark.parametrize("name",sorted(SAMPLES))
@pytest.mark.parametrize("case",["correct","incorrect","partial","unavailable"])
def test_checks(name,case):
    task=next(t for q in catalog()["slice-01"].questions for t in q.subtasks if t.check==name)
    class Context:
        subnet="192.168.100.0/24"
        async def exec(self,argv):
            if case=="unavailable": raise AgentError("Unreachable")
            if argv[0]=="readlink": return CommandResult(0,"/dev/dm-0","")
            value = {"correct": SAMPLES[name], "partial": PARTIAL[name],
                     "incorrect": WRONG.get(name, "other")}[case]
            return CommandResult(0,value,"")
    schema,fn=REGISTRY[name]
    if case=="unavailable":
        with pytest.raises(AgentError): asyncio.run(fn(Context(),schema(**task.parameters)))
    else:
        assert asyncio.run(fn(Context(),schema(**task.parameters)))[0]==(case=="correct")


def observation_cases():
    tasks = {}
    for exam in catalog().values():
        for question in exam.questions:
            for t in question.subtasks:
                if "expected" in t.parameters:
                    tasks[t.check] = t
                    if t.post_check:
                        tasks[t.post_check] = t
    return tasks


@pytest.mark.parametrize("name,task",list(observation_cases().items()),ids=lambda v:v if isinstance(v,str) else v.id)
@pytest.mark.parametrize("outcome",["correct","incorrect","partial","unavailable"])
def test_observation_adapter(name, task, outcome):
    class Guest:
        def ip(self, server):
            return {"servera":"192.168.100.10","serverb":"192.168.100.20"}[server]
        async def exec(self,argv):
            assert argv[0]=="/bin/bash"
            if outcome=="unavailable": raise AgentError("offline")
            expected=task.parameters["expected"]
            observed={"correct":expected, "incorrect":"unmatched", "partial":expected[:-1]}[outcome]
            return CommandResult(0,observed,"")
    schema,fn=REGISTRY[name]
    if outcome=="unavailable":
        with pytest.raises(AgentError): asyncio.run(fn(Guest(),schema(**task.parameters)))
    else:
        assert asyncio.run(fn(Guest(),schema(**task.parameters)))[0]==(outcome=="correct")
