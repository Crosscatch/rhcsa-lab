dvd_install python3-pwquality flatpak ostree createrepo_c binutils dos2unix autofs httpd parted e2fsprogs cronie at tuned bzip2 tar acl chrony firewalld
install -d /opt/field/{source,logs,catalog,rpms} /srv/incoming /srv/access
for user in courier reviewer helper observer reserve; do useradd -m "$user"; done
passwd -u courier || true
usermod -p "$(openssl passwd -6 "$(cat /proc/sys/kernel/random/uuid)")" courier
groupadd editors
printf 'route=A1\nroute=B2\n' > /opt/field/source/routes.csv
printf 'west\neast\n' > /opt/field/source/areas.txt
printf 'INFO 201 opened\nALERT 410 overdue\nALERT x malformed\nALERT 510 closed\nINFO 300 end\n' > /opt/field/logs/events
printf 'baseline\n' > /opt/field/catalog/history
install -d /opt/field/catalog/{one,two}
printf 'first\n' > /opt/field/catalog/one/north
printf 'second\n' > /opt/field/catalog/two/south
chown reviewer /opt/field/catalog/one/north /opt/field/catalog/two/south
cp /mnt/lab-dvd/BaseOS/Packages/tree-[0-9]*.rpm /opt/field/rpms/
createrepo_c /opt/field/rpms
# Build two offline Flatpak apps and a minimal runtime from original project content.
build=$(mktemp -d)
repo=/opt/field/flatpaks
mkdir -p "$build/runtime/usr/bin" "$build/runtime/files" "$build/runtime/export"
cat > "$build/runtime/metadata" <<'META'
[Runtime]
name=local.field.Runtime
runtime=local.field.Runtime/x86_64/stable
sdk=local.field.Runtime/x86_64/stable
META
flatpak build-export --runtime --disable-sandbox "$repo" "$build/runtime" stable
cat > "$build/hello.s" <<'ASM'
.global _start
.text
_start:
 mov $1,%eax
 mov $1,%edi
 lea message(%rip),%rsi
 mov $6,%edx
 syscall
 mov $60,%eax
 xor %edi,%edi
 syscall
.section .rodata
message: .ascii "ready\n"
ASM
as "$build/hello.s" -o "$build/hello.o"
for app in Legacy Brief; do
  target="$build/$app"
  mkdir -p "$target/files/bin" "$target/export"
  ld "$build/hello.o" -o "$target/files/bin/field"
  printf '[Application]\nname=local.field.%s\nruntime=local.field.Runtime/x86_64/stable\nsdk=local.field.Runtime/x86_64/stable\ncommand=field\n' "$app" > "$target/metadata"
  flatpak build-export --disable-sandbox "$repo" "$target" stable
done
flatpak build-update-repo "$repo"
flatpak remote-add --system --no-gpg-verify seed-field "file://$repo"
flatpak install --system -y seed-field local.field.Legacy
rm -rf -- "$build"
# Give the student running, low-impact processes with stable service names.
for name in worker stop; do
 cat > "/etc/systemd/system/field-$name.service" <<UNIT
[Service]
ExecStart=/usr/bin/sleep infinity
CPUQuota=2%
MemoryMax=12M
[Install]
WantedBy=multi-user.target
UNIT
 systemctl enable "field-$name.service"
done
cat > /etc/systemd/system/field-journal.service <<'UNIT'
[Service]
Type=oneshot
ExecStart=/usr/bin/logger -t field-dispatch "shipment 451 ready"
[Install]
WantedBy=multi-user.target
UNIT
systemctl enable field-journal.service
cat > /usr/local/bin/field-feed <<'SCRIPT'
#!/bin/bash
printf '%s\n' 'cargo 14' 'cargo 26'
printf '%s\n' 'reject 9' >&2
SCRIPT
chmod 0755 /usr/local/bin/field-feed
systemctl disable --now httpd autofs tuned 2>/dev/null || true
systemctl enable --now firewalld crond atd
systemctl set-default graphical.target
