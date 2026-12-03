#!/bin/bash
# Executed once as root inside a new guest template.
set -euo pipefail
install -d -m 0755 /usr/local/libexec/rhcsa-lab
install -m 0755 /usr/bin/timeout /usr/local/libexec/rhcsa-lab/guest-timeout
semanage fcontext -a -t virt_qemu_ga_unconfined_exec_t /usr/local/libexec/rhcsa-lab/guest-timeout
restorecon /usr/local/libexec/rhcsa-lab/guest-timeout
setsebool -P virt_qemu_ga_run_unconfined on
