#!/usr/bin/env bash
set -euo pipefail
source_dir=$(cd -- "$(dirname -- "$0")" && pwd)
usage() { echo 'Usage: ./install.sh [--iso /path/to/rhel-10-x86_64-dvd.iso]'; }
approve() {
  local answer
  [[ -t 0 ]] || { echo "$1 requires interactive approval. Rerun from a terminal." >&2; exit 1; }
  read -r -p "$1? [y/N] " answer
  [[ $answer == y || $answer == Y ]] || exit 1
}
iso=
while (($#)); do
  case $1 in
    --iso) [[ $# -ge 2 ]] || { usage; exit 2; }; iso=$2; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) usage; exit 2 ;;
  esac
done
[[ $EUID -ne 0 ]] || { echo 'Run the installer as your normal user.' >&2; exit 1; }
if [[ -z $iso ]]; then
  [[ -t 0 ]] || { usage; exit 2; }
  read -r -p 'Path to your RHEL 10 x86_64 DVD ISO: ' iso
fi
iso=$(realpath -e -- "$iso")
[[ -r $iso && -f $iso ]] || { echo 'A readable DVD ISO is required.' >&2; exit 1; }
cd -- "$source_dir"
source /etc/os-release
case $ID in
  arch) source scripts/hosts/arch.sh ;;
  *) echo "Host distribution $ID does not have an installation adapter yet." >&2; exit 1 ;;
esac
[[ $(uname -m) == x86_64 && -c /dev/kvm ]] && grep -Eqw '(vmx|svm)' /proc/cpuinfo || {
  echo 'Enable hardware virtualization and the host KVM module before installation.' >&2; exit 1; }
host_dependencies
[[ -x .venv/bin/python ]] || python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
deps=$(sha256sum frontend/package-lock.json)
if [[ ! -f frontend/node_modules/.rhcsa-lock || $(cat frontend/node_modules/.rhcsa-lock) != "$deps" ]]; then
  npm --prefix frontend ci --no-audit --no-fund
  echo "$deps" > frontend/node_modules/.rhcsa-lock
fi
npm --prefix frontend run build
.venv/bin/python -c 'from backend.exam_engine.catalog import catalog; catalog()'
./lab.sh doctor
./lab.sh provision --iso "$iso"
./lab.sh status
echo 'Start the local application with ./lab.sh web and open its private login URL.'
