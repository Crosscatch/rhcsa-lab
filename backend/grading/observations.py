"""Host-selected state queries. Positional parameters are passed as guest argv."""
from typing import Annotated

from pydantic import Field, create_model

from .checks import Params, REGISTRY
from backend.virtualization.guest import AgentError


def observation(name, arguments, script):
    schema = create_model(name + "Parameters", __base__=Params,
        args=(Annotated[list[str], Field(min_length=arguments,max_length=arguments)], ...),
        expected=(str, ...))
    async def evaluate(ctx, p):
        argv = [ctx.ip(arg[1:]) if arg in ("@servera","@serverb") else arg for arg in p.args]
        result = await ctx.exec(["/bin/bash","-o","pipefail","-c",script,"probe",*argv])
        if result.code in (126,127):
            raise AgentError(f"Required guest utility unavailable: {result.stderr[:300]}")
        value = result.stdout.rstrip("\n")
        return result.code == 0 and value == p.expected, (value or result.stderr.strip() or "Absent")[:1000]
    REGISTRY[name] = (schema, evaluate)


observation("password_matches", 2, r"""
python3 - "$1" "$2" <<'PYTHON'
import ctypes, ctypes.util, subprocess, sys
row=subprocess.run(["getent","shadow",sys.argv[1]],capture_output=True,text=True)
if row.returncode: sys.exit(1)
hashed=row.stdout.split(":")[1].encode()
crypt=ctypes.CDLL(ctypes.util.find_library("crypt") or "libcrypt.so.2").crypt
crypt.restype=ctypes.c_char_p
print("verified" if crypt(sys.argv[2].encode(),hashed)==hashed else "different password")
PYTHON
""")
observation("shadow_aging", 1, '''getent shadow "$1" | awk -F: '{print $4,$5,$6,$8}' ''')
observation("login_defaults", 0, r"""
awk '$1=="PASS_MAX_DAYS"{max=$2} $1=="PASS_MIN_DAYS"{min=$2} END{print min,max}' /etc/login.defs
""")
observation("password_quality", 0, r"""
python3 - <<'PYTHON'
import pwquality
settings=pwquality.PWQSettings()
settings.read_config()
print(settings.minlen)
PYTHON
""")
observation("file_metadata",1,'''stat -Lc '%U %G %a' -- "$1"''')
observation("acl_entry",3,r"""
getfacl -cp -- "$1" | awk -F: -v name="$2" -v need="$3" '
  $1=="user" && $2==name && substr($3,1,3)==need {found=1}
  END {exit !found}' || exit 1
for entry in 0:r 1:w 2:x; do
  index=${entry%:*}
  flag=${entry#*:}
  if runuser -u "$2" -- test "-$flag" "$1"; then actual=$flag; else actual=-; fi
  [[ "${3:index:1}" == "$actual" ]] || exit 1
done
echo present
""")
observation("sudo_group",2,r"""
visudo -c >/dev/null && id -nG "$1" | tr ' ' '\n' | grep -Fx "$2" >/dev/null &&
sudo -U "$1" -l -- /usr/bin/id >/dev/null && sudo -U "$1" -l -- /usr/bin/ls >/dev/null && echo authorized
""")
observation("sudo_limited",1,r"""
visudo -c >/dev/null || exit 1
runuser -u "$1" -- sudo -n /usr/bin/systemctl is-active sshd >/dev/null || exit 1
if sudo -l -U "$1" /usr/bin/systemctl restart sshd >/dev/null 2>&1 || sudo -l -U "$1" /bin/sh >/dev/null 2>&1; then echo excessive; else echo restricted; fi
""")
observation("ssh_login",2,r"""runuser -u "$1" -- ssh -o BatchMode=yes -o PasswordAuthentication=no -o ConnectTimeout=4 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null "$1@$2" id -un""")
observation("ssh_policy",1,r"""/usr/sbin/sshd -T -C "user=$1,host=serverb.lab.local,addr=127.0.0.1" | awk '$1=="permitrootlogin"{root=$2} $1=="passwordauthentication"{pass=$2} END{print root,pass}'""")
observation("archive_entries",3,r"""
python3 - "$@" <<'PYTHON'
import sys,tarfile
from pathlib import Path
p,codec,root=sys.argv[1:]
try:
 with tarfile.open(p,"r:"+codec) as archive:
  members={m.name.removeprefix("./"):m for m in archive if m.isfile()}
  files=sorted(Path(root).glob("*"))
  good=set(members)=={f.name for f in files}
  good=good and all(members[f.name].size==f.stat().st_size and archive.extractfile(members[f.name]).read(65536)==f.read_bytes() for f in files)
  print("complete" if good else "different contents")
except (OSError,tarfile.TarError): print("missing or unreadable archive")
PYTHON
""")
observation("tree_copy",2,r"""diff -qr -- "$1" "$2" >/dev/null && echo identical""")
observation("find_copy",1,r"""
if [[ $(find "$1" -maxdepth 1 -type f -printf '%f\n' | sort) == $'north\nsouth' ]] &&
 cmp -s /opt/field/catalog/one/north "$1/north" && cmp -s /opt/field/catalog/two/south "$1/south"; then echo complete; fi
""")
observation("link_type",3,r"""
case "$1" in
 symbolic) [[ -L "$2" && "$2" -ef "$3" ]] && echo linked ;;
 hard) [[ ! -L "$2" && -f "$2" && "$2" -ef "$3" ]] && echo linked ;;
esac
""")
observation("script_cases",2,r"""
python3 - "$@" <<'PYTHON'
import json,os,signal,subprocess,sys,tempfile
path,cases=sys.argv[1:]
if not os.path.isfile(path) or not os.access(path,os.X_OK): print("missing executable"); sys.exit()
for argv,code,out,err in json.loads(cases):
 with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
  proc=subprocess.Popen(["runuser","-u","nobody","--","prlimit","--cpu=2","--as=134217728","--fsize=65536","--nproc=32","--",path,*argv],stdout=stdout,stderr=stderr,start_new_session=True,cwd="/tmp")
  try: proc.wait(timeout=2)
  except subprocess.TimeoutExpired:
   os.killpg(proc.pid,signal.SIGKILL); proc.wait(); print("script timed out"); break
  stdout.seek(0);stderr.seek(0)
  if (proc.returncode,stdout.read(65537),stderr.read(65537)) != (code,out.encode(),err.encode()):
   print("unexpected exit status or output for "+repr(argv));break
else: print("all cases passed")
PYTHON
""")
observation("repo_package",2,r"""dnf -q --disablerepo='*' --enablerepo="$1" repoquery --available --qf '%{name}' "$2" | sort -u""")
observation("rpm_installed",1,r"""rpm -q "$1" >/dev/null && echo installed || echo absent""")
observation("flatpak_remote",1,r"""flatpak remotes --system --columns=name,url | awk -v name="$1" '$1==name{print $2}' | sed 's:/$::'""")
observation("flatpak_state",1,r"""flatpak info --system "$1" >/dev/null 2>&1 && echo installed || echo absent""")
observation("enforcing",0,"getenforce")
observation("saved_context",2,r"""expected=$(ps -C "$1" -o label= | head -1 | xargs); [[ -n "$expected" && "$(cat "$2")" == "$expected" ]] && echo matches""")
observation("selinux_port",1,r"""semanage port -l | awk -v port="$1" '$2=="tcp"{for(i=3;i<=NF;i++){gsub(/,/,"",$i); n=split($i,a,"-"); if (port+0>=a[1]+0 && port+0<=a[n]+0 && $1=="http_port_t"){print $1;exit}}}'""")
observation("http_read",3,r"""curl --noproxy '*' -fsS --max-time 4 "http://$1:$2/$3" """)
observation("selinux_boolean",1,r"""getsebool "$1" | awk '{print $NF}'""")
observation("partition",2,r"""lsblk -dn -o PTTYPE "$1" | tr -d ' '; lsblk -bn -o SIZE "$2" | awk '{print int($1/1048576+0.5)}'""")
observation("fs_mount",3,r"""[[ $(findmnt -n -M "$1" -o FSTYPE) == "$2" && $(readlink -f "$(findmnt -n -M "$1" -o SOURCE)") == $(readlink -f "$3") ]] && echo mounted""")
observation("fstab_stable",1,r"""findmnt --fstab -n -M "$1" -o SOURCE | awk '/^(UUID|LABEL)=/{print "stable"}'""")
observation("lv_capacity",2,r"""lvs --noheadings --units m --nosuffix -o lv_size "$1" | awk -v n="$2" '{print ($1>=n-4 && $1<=n+4)?"within tolerance":$1}'""")
observation("filesystem_capacity",2,r"""df -BM --output=size "$1" | tail -1 | awk -v n="$2" '{print ($1+0>=n)?"sufficient":$1}'""")
observation("swap_on",1,r"""swapon --noheadings --show=NAME | while read -r dev; do [[ $(readlink -f "$dev") == $(readlink -f "$1") ]] && echo active; done; true""")
observation("autofs_read",2,r"""cat "$1/region" && findmnt -n -M "$1" -o FSTYPE | grep -Eq '^nfs4?$' && findmnt -n -M "$1" -o SOURCE | grep -Fq ":$2" && echo mounted""")
observation("unit_state",1,r"""systemctl is-active "$1"; systemctl is-enabled "$1" """)
observation("system_target",0,"systemctl get-default")
observation("at_job",1,r"""for job in $(atq | awk '{print $1}'); do at -c "$job" | tail -8 | grep -Fq "$1" && { echo queued; exit 0; }; done; test -f /var/tmp/field-once && echo executed""")
observation("journal_store",0,r"""find /var/log/journal -type f -name '*.journal' -print -quit 2>/dev/null | grep -q . && echo persistent""")
observation("journal_export",1,r"""grep -q 'shipment 451 ready' "$1" && ! grep -q 'kernel:' "$1" && echo found""")
observation("time_settings",1,r"""timedatectl show -p Timezone --value; chronyc -n sources | awk -v host="$1" '$2==host{print "source"}'""")
observation("nice",1,r"""pid=$(systemctl show "$1" -p MainPID --value); ps -o ni= -p "$pid" | xargs""")
observation("process_stopped",1,r"""systemctl is-active "$1" >/dev/null && echo running || echo stopped""")
observation("tuned_profile",0,r"""tuned-adm active | sed 's/^.*: //'""")
observation("nm_address",2,r"""ip -j address show dev "$1" | python3 -c 'import json,sys;print("present" if any(a["local"]+"/"+str(a["prefixlen"])==sys.argv[1] for i in json.load(sys.stdin) for a in i["addr_info"]) else "absent")' "$2" """)
observation("nm_dns",2,r"""nmcli -g IP4.DNS device show "$1" | grep -Fx "$2" """)
observation("resolve",1,r"""getent ahostsv4 "$1" | awk 'NR==1{print $1}'""")
observation("firewall_rule",3,r"""
firewall-cmd --zone="$1" "--query-$2=$3" >/dev/null && firewall-cmd --permanent --zone="$1" "--query-$2=$3" >/dev/null && echo permitted
""")
observation("kernel_flag",1,r"""grep -Fwx "$1" < <(tr ' ' '\n' </proc/cmdline) >/dev/null && echo active""")
observation("flatpak_origin",1,'''flatpak info --system --show-origin "$1"''')
observation("boot_config",1,r"""grubby --info=DEFAULT | sed -n 's/^args="\(.*\)"$/\1/p' | tr ' ' '\n' | grep -Fx "$1" >/dev/null && echo active""")
observation("cron_line",1,r"""(crontab -l -u root 2>/dev/null; cat /etc/crontab /etc/cron.d/* 2>/dev/null) | awk -v cmd="$1" '$1=="*" && $2=="*" && $3=="*" && $4=="*" && $5=="*" && index($0,cmd){hit=1}END{if(hit)print "scheduled"}'""")
observation("swap_signature",1,r"""printf '%s %s\n' "$(blkid -o value -s TYPE "$1")" "$(blkid -o value -s LABEL "$1")" """)
observation("nm_ipv4_pair",1,r"""a=$(ip -4 -o addr show dev "$1"); grep -Fq '192.0.2.41/24' <<<"$a" && grep -Fq '192.0.2.42/24' <<<"$a" && echo configured""")
observation("pulse_schedule",0,r"""
systemctl is-enabled --quiet field-pulse.timer && systemctl is-active --quiet field-pulse.timer || exit 1
systemctl show field-pulse.timer --value -p TimersCalendar | grep -Eq 'hourly|\*:\s*00:00|\*-\*-\* \*:00:00' || exit 1
systemctl show field-pulse.timer --value -p Unit | grep -Fxq field-pulse.service || exit 1
systemctl show field-pulse.service --value -p ExecStart | grep -Fq '/var/tmp/field-pulse' && echo scheduled
""")
