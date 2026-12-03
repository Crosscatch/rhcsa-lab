dvd_install lvm2 xfsprogs nfs-utils chrony firewalld
useradd -m courier
usermod -p "$(openssl passwd -6 "$(cat /proc/sys/kernel/random/uuid)")" courier
install -d -o courier -g courier /srv/incoming
install -d /srv/maps
printf 'west-7\n' > /srv/maps/region
echo '/srv/maps *(ro,sync,root_squash)' > /etc/exports.d/maps.exports
systemctl enable --now firewalld nfs-server
firewall-cmd --permanent --add-service=nfs
firewall-cmd --add-service=nfs
pvcreate /dev/vdb
vgcreate surveyvg /dev/vdb
lvcreate -L 512M -n retained surveyvg
mkfs.xfs /dev/surveyvg/retained
install -d /srv/retained
echo '/dev/surveyvg/retained /srv/retained xfs defaults 0 0' >> /etc/fstab
mount /srv/retained
echo 'retain this survey' > /srv/retained/original
# Serve lab time without an external time source.
echo 'local stratum 8' >> /etc/chrony.conf
echo 'allow' >> /etc/chrony.conf
systemctl enable --now chronyd
firewall-cmd --permanent --add-service=ntp
firewall-cmd --add-service=ntp
