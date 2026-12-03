"""Reusable guest-state probes. Parameters originate in validated local exam files."""
import json
import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from backend.virtualization.guest import AgentError

Name = Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_-]{0,30}$")]
GuestPath = Annotated[str, Field(pattern=r"^/(?:[a-zA-Z0-9_.-]+/)*[a-zA-Z0-9_.-]+$")]


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Group(Params):
    group: Name
    gid: int


class Account(Params):
    user: Name
    uid: int
    shell: GuestPath
    home: GuestPath


class Membership(Params):
    user: Name
    group: Name


class Owner(Params):
    path: GuestPath
    owner: Name
    group: Name


class Mode(Params):
    path: GuestPath
    mode: Annotated[str, Field(pattern=r"^[0-7]{3,4}$")]


class Volume(Params):
    vg: Name
    lv: Name
    mib: Annotated[int, Field(gt=0)]
    device: GuestPath


class Mount(Params):
    path: GuestPath
    fstype: Name
    source: str


class Context(Params):
    path: GuestPath
    label: Name


class Export(Params):
    path: GuestPath
    options: list[Name]


class Content(Params):
    path: GuestPath
    text: str


REGISTRY = {}


def probe(name, schema):
    def register(fn):
        REGISTRY[name] = (schema, fn)
        return fn
    return register


async def output(ctx, argv, missing=(1,)):
    result = await ctx.exec(argv)
    if result.code == 0:
        return result.stdout.strip()
    if result.code in missing:
        return ""
    raise AgentError(f"{argv[0]} exited {result.code}: {result.stderr[:240]}")


@probe("group", Group)
async def group(ctx, p):
    line = await output(ctx, ["getent", "group", p.group], (2,))
    fields = line.split(":")
    return len(fields) >= 3 and fields[2] == str(p.gid), line


@probe("account", Account)
async def account(ctx, p):
    line = await output(ctx, ["getent", "passwd", p.user], (2,))
    fields = line.split(":")
    return len(fields) == 7 and (fields[2], fields[5], fields[6]) == (str(p.uid), p.home, p.shell), line


@probe("membership", Membership)
async def membership(ctx, p):
    groups = await output(ctx, ["id", "-Gn", p.user])
    return p.group in groups.split(), groups


@probe("directory_owner", Owner)
async def directory_owner(ctx, p):
    line = await output(ctx, ["stat", "-L", "-c", "%F|%U|%G", "--", p.path])
    return line == f"directory|{p.owner}|{p.group}", line


@probe("directory_mode", Mode)
async def directory_mode(ctx, p):
    line = await output(ctx, ["stat", "-L", "-c", "%F|%a", "--", p.path])
    return line == f"directory|{p.mode.lstrip('0')}", line


@probe("volume", Volume)
async def volume(ctx, p):
    raw = await output(ctx, ["lvs", "--segments", "--reportformat", "json", "--units", "m",
                             "--nosuffix", "-o", "vg_name,lv_name,lv_size,devices"], ())
    rows = json.loads(raw)["report"][0]["seg"]
    matches = [r for r in rows if (r["vg_name"], r["lv_name"]) == (p.vg, p.lv)]
    correct = bool(matches) and all(abs(float(r["lv_size"]) - p.mib) <= 4
              and all(re.fullmatch(re.escape(p.device) + r"\(\d+\)", d.strip())
                      for d in r["devices"].split(",")) for r in matches)
    return correct, str(matches)


@probe("mount", Mount)
async def mount(ctx, p):
    raw = await output(ctx, ["findmnt", "-J", "-M", p.path, "-o", "SOURCE,FSTYPE"])
    if not raw:
        return False, "No mount at the requested path"
    fs = json.loads(raw)["filesystems"][0]
    source = fs["source"]
    if p.source.startswith("/dev/"):
        actual = await output(ctx, ["readlink", "-e", source])
        expected = await output(ctx, ["readlink", "-e", p.source])
        matched = bool(actual and actual == expected)
    else:
        wanted_host, wanted_path = p.source.split(":", 1)
        host, _, path = source.partition(":")
        matched = host in {wanted_host, wanted_host.split(".")[0], ctx.ip(wanted_host.split(".")[0])} and path == wanted_path
    return matched and (fs["fstype"] == p.fstype or (p.fstype == "nfs" and fs["fstype"] == "nfs4")), str(fs)


@probe("selinux_context", Context)
async def selinux_context(ctx, p):
    line = await output(ctx, ["stat", "-c", "%C", "--", p.path])
    return line.split(":")[2:3] == [p.label], line


@probe("selinux_default", Context)
async def selinux_default(ctx, p):
    line = await output(ctx, ["matchpathcon", "-n", p.path])
    return line.split(":")[2:3] == [p.label], line


@probe("nfs_export", Export)
async def nfs_export(ctx, p):
    raw = await output(ctx, ["exportfs", "-s"], ())
    for line in raw.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] == p.path:
            client, _, options = fields[1].partition("(")
            if client == str(ctx.subnet) and set(p.options) <= set(options.rstrip(")").split(",")):
                return True, line
    return False, raw


@probe("file_content", Content)
async def file_content(ctx, p):
    line = await output(ctx, ["cat", "--", p.path])
    return line == p.text, line
