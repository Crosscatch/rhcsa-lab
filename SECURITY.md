# Security model

This project assumes one trusted user on a local Linux workstation. The user with system libvirt access can control virtual machines. The host owner can inspect exam content, modify the grader and change stored scores. This is a self-assessment tool.

The web process runs under the invoking user and listens on the IPv4 loopback interface. Keep the private login URL and generated guest credentials local. HTTP mutations require the expected Origin and an authenticated session. Console access requires the same session, a live attempt, an allowed server, an allowed serial port and the correct WebSocket Origin. The host runs virsh in single-command mode. The browser supplies guest terminal bytes and bounded terminal dimensions.

The installer accepts authorized installation media supplied by the user. Guest disks and the libvirt network are separate from existing resources. The guest agent channel is private to libvirt. The grader uses an explicitly labeled guest executable for administrative state inspection under enforcing SELinux. This applies inside the exam VM. Host firewall and SELinux policy remain under the administrator’s control.

For a suspected security defect, use the repository’s private vulnerability reporting feature when enabled. Share a minimal description of the affected component, version and impact. Remove credentials, VM images and personal system information from reports.
