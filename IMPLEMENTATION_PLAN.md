# Implementation and verification

- [x] Inspect the Arch host, KVM, available media and existing libvirt inventory.
- [x] Phase 1. Validate media and topology, provision both guests, verify agent and consoles, manage all disk overlays safely.
- [x] Phase 2. Authenticated local API and real guest terminal sessions.
- [x] Phase 3. Dashboard, exam workspace, timer and SQLite attempts.
- [x] Phase 4. Verify users, permissions, LVM, SELinux and NFS on clean, partially configured and solved guests before expanding content.
- [x] Phase 5 implementation. Add the 30-question mock, reference solutions, guest setup, offline RPM and Flatpak repositories, and separate console recovery exercises.
- [x] Phase 5 verification. Confirm the clean, partial and solved states of the complete mock on RHEL including both guest reboots.
- [x] Phase 6 implementation. Arch installer, management CLI, documentation, MIT license, contribution guide and CI workflow.
- [ ] Phase 6 external verification. Repeat installation on a second clean Arch host and execute CI on GitHub.

## Commissioning record

| Layer | Implemented | Verification to date |
| --- | --- | --- |
| Infrastructure | Arch installer, media checks, isolated libvirt network, two Kickstarts from one template, immutable disk publication, overlay journal and lifecycle CLI | RHEL 10.3 DVD SHA-256 matched the release listing. Both RHEL 10.3 guests completed Kickstart and returned their identity through QGA. Both preparation layers completed a real serial root login, ran guest setup and verified the grading launcher. Libvirt defines two powered-off final VMs with six attempt disks. Reset, second install reuse and uninstall have separate test-driver coverage. |
| API and terminal | Authenticated FastAPI endpoints, session cookie, origin checks, two guest serial ports and PTY bridge | HTTP access-control tests passed. Real installer serial access verified. Authenticated WebSocket routes delivered real RHEL login prompts on both VMs. Real serial reconnection after reboot passed. |
| Workspace | React dashboard, examination view, xterm.js, SQLite timer and history, practice controls and export | Production build passed. One Chromium integration test navigated tasks, persisted a manual mark and checked mock-mode visibility against a temporary database. |
| Grading | Development slice and full YAML mock, parameter validation, guest probes, partial credit, reboot comparison and infrastructure review | Both opt-in RHEL 10.3 VM tests passed on December 3 in 292.60 seconds combined. The slice scored 0/50, 3/50 and 50/50. The full mock started at 0/300, earned all 10 points on the first question alone and finished at 300/300. All 84 subtasks passed. All 77 persistent subtasks passed a second observation after reboot. A separate live probe verified the guest-side timeout of a long-running student program. |
| Distribution | Arch adapter, MIT license, contributor guide, security model and CI definition | Repeated installation on the commissioned Arch host with the local RHEL 10.3 DVD succeeded. The installation manifest checksum remained identical. The production web server returned the dashboard, two exam definitions and both guest power states after authenticated HTTP login. Second-host and hosted CI verification are pending. |

## Reproduce by phase

| Phase | Main files | Command or entry point |
| --- | --- | --- |
| 1. Infrastructure | `config/lab.toml`, `infrastructure/kickstart/`, `infrastructure/provisioning/`, `backend/virtualization/` | Run `./install.sh --iso /path/to/rhel-10-dvd.iso`, then `./lab.sh doctor` and `./lab.sh status`. |
| 2. API and console | `backend/api/app.py`, `backend/terminal/bridge.py`, `backend/database/attempts.py` | Run `./lab.sh web` and use the private URL. Open either guest console in an active attempt. |
| 3. Frontend | `frontend/src/`, `frontend/tests/` | Run `npm --prefix frontend run build`. Run `npm --prefix frontend test` with port 8000 available for the isolated browser fixture. |
| 4. Grading slice | `exams/slice-01/`, `backend/grading/`, `tests/test_live.py` | With the lab guests shut off, run `RHCSA_LIVE_TEST=1 .venv/bin/python -m pytest -q tests/test_live.py -k slice-01`. |
| 5. Full exam | `exams/mock-01/`, `backend/exam_engine/catalog.py`, `backend/grading/observations.py`, `docs/console-recovery.md` | Select **Field operations mock exam**. For a disposable VM verification use the same live test command with `-k mock-01`. |
| 6. Distribution | `install.sh`, `lab.sh`, `scripts/hosts/arch.sh`, `.github/workflows/test.yml`, `README.md` | Run `.venv/bin/python -m pytest -q tests`. On December 3, 269 tests passed and the two opt-in live tests were skipped in the default suite. The Chromium integration test and frontend production build also passed. |

The automated boot tests cover normal reboots and persistent state. The two optional graphical boot recovery walkthroughs require manual use of the bootloader. The installer currently supplies an Arch Linux host adapter.
