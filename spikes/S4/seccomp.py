# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spike S4: the hardened seccomp profile of the fallback variant.

Takes the engine's default profile (moby, `profiles/seccomp/default.json`, kept in
results/moby-default-seccomp.json) and removes the system calls that a data science sandbox does
not need and that widen the kernel attack surface: tracing other processes, keyrings, userfaultfd,
io_uring, handle-based file opening, cross-process memory, and kernel-object comparison.
Prints the profile on stdout and the removed names on stderr.
"""
import json
import sys

REMOVE = {
    "ptrace", "process_vm_readv", "process_vm_writev", "kcmp", "pidfd_getfd",
    "keyctl", "add_key", "request_key", "userfaultfd", "io_uring_setup", "io_uring_enter",
    "io_uring_register", "open_by_handle_at", "name_to_handle_at", "perf_event_open",
    "personality", "unshare", "setns", "mount", "umount", "umount2", "pivot_root", "bpf",
}  # fmt: skip

profile = json.load(open(sys.argv[1]))
removed: set[str] = set()
kept = []
for rule in profile["syscalls"]:
    if rule["action"] == "SCMP_ACT_ALLOW":
        names = [n for n in rule["names"] if n not in REMOVE]
        removed |= set(rule["names"]) & REMOVE
        if not names:
            continue
        rule["names"] = names
    kept.append(rule)
# Explicit refusal, whatever capability the process holds (a user namespace gives it all of them).
kept.append({"names": sorted(REMOVE), "action": "SCMP_ACT_ERRNO", "errnoRet": 1})
profile["syscalls"] = kept
json.dump(profile, sys.stdout, indent=1)
print("removed from the allow rules: " + ", ".join(sorted(removed)), file=sys.stderr)
