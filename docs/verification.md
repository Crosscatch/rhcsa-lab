# Verification layers

The default Pytest suite runs against temporary state directories. It uses the libvirt test driver for lifecycle and repeat provisioning, real QCOW2 files for overlay backing-chain checks, and controlled guest responses for individual grading functions. Production paths use system libvirt and real QGA requests.

The Chromium test opens the production frontend and FastAPI server at the configured loopback origin. Its isolated SQLite fixture exercises login, navigation, marks and page reload. It can run on a CI host without RHEL.

The opt-in VM test needs the installed lab powered off. It acquires the management lock and boots separate transient domains on temporary overlays. Their guest addresses and MACs match the exam topology. It checks authenticated WebSocket console access, serial prompts, block-device counts, independent grading and NFS reads. All solution commands run inside disposable RHEL guests. The five-question run exercises the clean state, a three-point partial solution and the complete solution after actual guest reboots. The full mock run starts with the exam-specific RPM and Flatpak repositories, checks every initial subtask, applies the documented solutions, and compares runtime and post-reboot results. It writes the observations to `.lab/private/last-verification-mock-01.json` for local diagnosis. It closes the test domains before removing their temporary volumes.

The original RHEL media, published bases, installation password and normal attempt disks are private runtime artifacts. They are excluded from the repository. Hosted CI covers the first two layers. Run the third layer locally with authorized media.
