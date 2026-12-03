# Offline installation from the single attached RHEL DVD.
text
cdrom
lang en_US.UTF-8
keyboard us
timezone Etc/UTC --utc
rootpw --iscrypted @PASSWORD_HASH@
network --bootproto=static --device=link --ip=@IP@ --netmask=@NETMASK@ --hostname=@HOST@.lab.local --activate --noipv6
selinux --enforcing
firewall --enabled --service=ssh
services --enabled=NetworkManager,sshd,qemu-guest-agent,serial-getty@ttyS0,serial-getty@ttyS1
ignoredisk --only-use=vda
zerombr
clearpart --all --initlabel --drives=vda
bootloader --location=mbr --append="console=tty0 console=ttyS0,115200n8"
reqpart
part / --fstype=xfs --size=4096 --grow
firstboot --disable
poweroff

%packages
@core
qemu-guest-agent
openssh-server
vim-enhanced
nano
lvm2
acl
nfs-utils
policycoreutils-python-utils
%end

%post --erroronfail
sed -i '/^FILTER_RPC_ARGS=/d' /etc/sysconfig/qemu-ga
echo 'FILTER_RPC_ARGS="--allow-rpcs=guest-sync-delimited,guest-sync,guest-ping,guest-info,guest-exec,guest-exec-status,guest-shutdown"' >> /etc/sysconfig/qemu-ga
systemctl enable serial-getty@ttyS0.service serial-getty@ttyS1.service
cat >> /etc/hosts <<'HOSTS'
@A@ servera.lab.local servera
@B@ serverb.lab.local serverb
HOSTS
mkdir -p /etc/rhcsa-lab
printf '%s\n' '@HOST@' > /etc/rhcsa-lab/provisioned
%end
