# RHCSA Mock Lab

Run a timed RHCSA practice exam on two real RHEL 10 KVM guests. **Field operations mock exam** (`mock-01`) has 30 original questions, 300 available points, a three-hour time limit and a practice passing threshold of 210. Select **Practice** for untimed access, hints, optional solutions and individual checks. **Systems administration lab** (`slice-01`) provides a shorter five-question, 50-point exercise.

This independent project has no affiliation with or endorsement from Red Hat. Practice time limits, scores and thresholds are project settings. The MIT license covers original project code and content. RHEL media and binaries retain their own license terms.

## Install on Arch Linux

### 1. Check the host

Use an x86_64 CPU supported by RHEL 10 with hardware virtualization enabled, a working KVM device, and system libvirt authorization. Allow at least 5 GiB RAM for the two guests plus host headroom. Disk files are sparse and can grow with student writes. The default disks have 57 GiB combined virtual capacity, in addition to the bases and installation media. Keep free space available on the image filesystem.

### 2. Clone the project and obtain the installation DVD

```bash
git clone https://github.com/crosscatch/rhcsa-lab.git
cd rhcsa-lab
```

Obtain the full **RHEL 10 x86_64 DVD ISO** using your own authorized Red Hat account. Compare its SHA-256 checksum with the release listing. The installer checks release metadata and both offline repositories. [Red Hat Enterprise Linux downloads](https://developers.redhat.com/products/rhel/download)

### 3. Provision the guests

Run the installer as your normal user. Replace the example path with the full path to your DVD. To customize the subnet, RAM or CPU allocation, edit `config/lab.toml` before this step.

```bash
./install.sh --iso /absolute/path/to/rhel-10-x86_64-dvd.iso
```

You can also run `./install.sh` and enter the path when prompted. The installer requests confirmation for missing system packages or libvirt socket activation. It builds the frontend, installs both guests from the DVD and prepares their exam disks. Wait for the final machine status and launch instructions. Both guests can be shut off at this point.

### 4. Check the installation and open the dashboard

```bash
./lab.sh doctor
./lab.sh status
./lab.sh web
```

Keep the web process running. On the same computer, open the **complete private login URL** printed in the terminal. It starts with `http://127.0.0.1:8000/#token=`. To display it again from another terminal in the project directory, run `./lab.sh url`. The separate `./lab.sh start` command powers on guests and does not start the website.

### 5. Start or resume an exam

Select **Field operations mock exam**, choose **Mock exam** or **Practice**, and select **Start exam**. Confirming replaces both guests’ writable disks. To continue existing work, select **Resume exam** instead. Once the attempt opens, select a server tab and use **Show login** for its guest console credentials.

## Machines and storage

| Guest | Address | vCPUs | RAM | QCOW2 disks |
| --- | --- | ---: | ---: | --- |
| servera.lab.local | 192.168.100.10 | 2 | 3 GiB | 20, 5, 5, 2 GiB |
| serverb.lab.local | 192.168.100.20 | 2 | 2 GiB | 20, 5 GiB |

Edit `config/lab.toml` before provisioning. The installer checks host routes and libvirt subnet allocations. The isolated `rhcsa-lab` network provides guest-to-guest connectivity. The DVD supplies provisioning packages offline. Exam preparation builds an internal RPM repository and a small Flatpak repository with its own runtime. A fresh attempt uses the disk layers prepared for the selected exam. VM names have the `rhcsa-lab-` prefix. The manifest records the installation identity and owned resources.

State defaults to `.lab/` in this checkout. Set `RHCSA_STATE_DIR` consistently to choose another local filesystem. The QEMU service account needs traversal access to the parent directories and read access to the DVD. Use a suitable existing location or an administrator-provisioned directory. Keep `private/` at mode 0700. Keep this state directory when restarting the application. Reinstalling with the same configuration reuses published bases and current overlays. A topology change requires a separately planned rebuild.

## Management

```bash
./lab.sh doctor
./lab.sh status
./lab.sh start                 # both guests
./lab.sh stop serverb          # ACPI shutdown, or omit server for both
./lab.sh reboot servera
./lab.sh console servera       # disconnect with Ctrl+]
./lab.sh graphical serverb     # virt-viewer via libvirt graphics attachment
./lab.sh reset servera         # prompts, replaces every writable disk on ServerA
./lab.sh reset                 # prompts, both guests
./lab.sh grade                 # submit or retry through the running local application
./lab.sh logs
./lab.sh uninstall             # prompts, removes tracked lab resources
```

After a confirmed CLI disk reset, run `./lab.sh start` to boot the reset guests. An active attempt keeps its deadline and manual marks.

Keep the application running while using the browser. A mock attempt uses a stored server deadline. On restart, expired attempts enter grading before terminals can reopen. Submission closes the examination input path. The grader records pre-reboot results and verifies a changed Linux boot ID before testing persistence. Infrastructure errors lead to a review state. Repair the underlying infrastructure and choose **Retry infrastructure checks**. JSON and printable HTML exports are available on the results screen.

For a commissioning failure, read the error, inspect the owned installer's serial console if it is still running, and rerun the same installer after addressing the cause. Attempt data lives in SQLite under the private state directory. The package environment, frontend build and repository are separate from the tracked VM resources.

## Development and verification

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q tests
npm --prefix frontend run build
frontend/node_modules/.bin/playwright install chromium --only-shell
npm --prefix frontend test
```

The browser test uses a temporary SQLite attempt fixture and the real API. See [console recovery exercises](docs/console-recovery.md) for optional boot interruption and password recovery practice. Question 8 also supports resetting its two output files independently in practice mode.

The VM test requires completed provisioning, the normal lab powered off and permission to create transient libvirt guests. It boots disposable overlays on the two real RHEL bases, checks blank and partial states, applies known solutions, grades, reboots and checks the serial consoles again.

```bash
RHCSA_LIVE_TEST=1 .venv/bin/python -m pytest -q tests/test_live.py
```

See [the implementation checklist](IMPLEMENTATION_PLAN.md) for verification records and outstanding work.
