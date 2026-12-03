# This code runs inside the disposable exam template.
umask 022
install -d /mnt/lab-dvd
mount -o ro /dev/sr0 /mnt/lab-dvd
trap 'umount /mnt/lab-dvd' EXIT
dvd_install() {
    dnf -y --disablerepo='*' --repofrompath=lab-base,file:///mnt/lab-dvd/BaseOS \
        --repofrompath=lab-app,file:///mnt/lab-dvd/AppStream --enablerepo=lab-base,lab-app \
        --setopt=lab-base.gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-redhat-release \
        --setopt=lab-app.gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-redhat-release \
        --setopt=install_weak_deps=False install "$@"
}
