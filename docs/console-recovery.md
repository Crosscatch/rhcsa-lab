# Practice console recovery

Use a fresh practice attempt for these unscored exercises. Open the libvirt graphical console with `./lab.sh graphical servera` before rebooting ServerA. The viewer needs the Arch virt-viewer package. Serial session 1 also carries the kernel console.

## Interrupt the boot sequence

Reboot ServerA and interrupt the GRUB countdown. Select the current kernel and edit its boot entry. Add `systemd.unit=rescue.target` to the Linux kernel line for this boot. Boot the edited entry, authenticate at the console and inspect the active target. Restart normally and verify the original default target returns.

## Recover the guest root password

From the GRUB editor, append `rd.break` to the Linux kernel line and boot the temporary entry. At the initramfs prompt, remount the installed system writable, enter the installed root, set a new root password and request an SELinux relabel.

```bash
mount -o remount,rw /sysroot
chroot /sysroot
passwd root
touch /.autorelabel
exit
exit
```

Allow relabeling to finish, including its reboot. Log in at the console with the new password and verify the desired SELinux mode. Resetting the practice guest restores the installation-time password shown by the application. This exercise changes only the guest credentials.
