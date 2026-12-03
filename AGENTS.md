# Contributor instructions

Build one real, verifiable vertical slice before expanding the exam. Record implementation and live verification independently in IMPLEMENTATION_PLAN.md. All project material uses English.

- Use system libvirt, KVM, QCOW2, serial PTYs and QEMU Guest Agent. Student input may only reach a guest console. Keep command construction, ownership checks and grading on the host.
- Use private installation state and immutable base disks. Save identities before creating libvirt objects. Match name, UUID and project metadata before management. Protect every writable disk with an attempt overlay.
- Keep the exam network isolated. Use locally supplied full RHEL 10 x86_64 DVD media. Never distribute media, VM images or credentials. Never change unrelated host resources.
- Require confirmation before privileged host changes, resets and removals. Normal operation runs under the invoking user. Bind the application to loopback, authenticate sessions and validate origins.
- Keep content in validated YAML. Score independent observable guest state. Report infrastructure failures separately. Persist attempt deadlines and distinguish manual marks from awarded points.
- Test through the user-facing entry points. Label mocked tests and real VM tests accurately. Keep the development slice separate from the 300-point mock until the complete exam exists.
