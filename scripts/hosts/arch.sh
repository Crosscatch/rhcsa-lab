# Sourced by install.sh on Arch Linux.
host_dependencies() {
  local required=(qemu-system-x86 qemu-img libvirt libvirt-python python python-yaml libisoburn cpio nodejs npm iproute2 openssl dnsmasq)
  local missing=() pkg
  for pkg in "${required[@]}"; do
    pacman -Q "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
  done
  if (( ${#missing[@]} )); then
    approve "Install missing Arch packages: ${missing[*]}"
    sudo pacman -S --needed -- "${missing[@]}"
  fi
  if ! virsh -c qemu:///system version >/dev/null 2>&1; then
    if ! systemctl is-active --quiet libvirtd.socket && ! systemctl is-active --quiet virtqemud.socket; then
      approve 'Enable and start the libvirt system socket'
      sudo systemctl enable --now libvirtd.socket
    fi
    if ! virsh -c qemu:///system version >/dev/null 2>&1; then
      echo 'System libvirt access is required. Ask your administrator for local libvirt authorization, then rerun ./install.sh.' >&2
      return 1
    fi
  fi
}
