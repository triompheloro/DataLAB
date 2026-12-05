# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spike S4: the fallback variant "runc, hardened seccomp profile, user namespace".

The engine's own `docker run` has no per-container user namespace, and `daemon.json` (the
`userns-remap` setting) is not ours to change, so this variant is run with the engine's own runc
binary, started as root by a helper container (`--privileged`, the same root-equivalent access that
the `docker` group already gives) and given an OCI bundle with:

  * a user namespace: container ids 0..65535 map to host ids 200000..265535, the root file system
    is owned by the shifted ids;
  * the same controls as the template (user 10001, read-only root, no capability, no new
    privileges, tmpfs scratch with noexec, memory, process and CPU limits, no IPC, own network
    namespace with only a loopback interface);
  * the hardened seccomp profile of `hardened-seccomp.json`, converted to the OCI format.

    userns.py prepare          export the image and shift its owners (once)
    userns.py run ARGS...      run `workload.py ARGS` in the bundle
    userns.py check            run the probe script of the hardening checks in the bundle
    userns.py clean            remove the bundle

Disposable code.
"""

import json
import os
import pathlib
import socket
import struct
import subprocess
import sys
import time
import uuid

HERE = pathlib.Path(__file__).resolve().parent
TOP = HERE.parents[2] if len(HERE.parents) > 2 else HERE  # inside the helper HERE is /spike
BUNDLE = pathlib.Path(os.environ.get("S4_BUNDLE", str(TOP / "s4-runc")))
SITE = os.environ.get("S4_SITE", str(TOP / "s4-site"))
DATA = os.environ.get("S4_DATA", str(TOP / "s4-data"))
IMAGE = "python:3.14-slim-trixie"
LABEL = "datalab-spike-s4=1"
SHIFT = 200000
PROBES = TOP / "DataLAB-S4/tests/security/sandbox_probes.py"


def helper(inner: list[str], extra: list[str] | None = None) -> list[str]:
    return [
        "docker", "run", "--rm", "--label", LABEL, "--name", f"s4-uns-{uuid.uuid4().hex[:8]}",
        "--privileged", "--cgroupns", "host",
        "-v", "/usr/sbin/runc:/usr/sbin/runc:ro", "-v", f"{BUNDLE}:/b",
        "-v", f"{SITE}:/site:ro", "-v", f"{DATA}:/data:ro",
        "-v", f"{HERE}:/spike:ro", "-v", f"{PROBES}:/probe.py:ro",
        *(extra or []), IMAGE, "python3", "/spike/userns.py", "inner", *inner,
    ]  # fmt: skip


def prepare() -> None:
    BUNDLE.mkdir(exist_ok=True)
    container = subprocess.run(
        ["docker", "create", "--label", LABEL, IMAGE], capture_output=True, text=True, check=True
    ).stdout.strip()
    export = subprocess.Popen(["docker", "export", container], stdout=subprocess.PIPE)
    subprocess.run(
        ["docker", "run", "--rm", "--label", LABEL, "-i", "-v", f"{BUNDLE}:/b", IMAGE, "bash", "-c",
         "mkdir -p /b/rootfs && tar -x -C /b/rootfs && python3 - <<'P'\n"
         "import os\n"
         "for d, ds, fs in os.walk('/b/rootfs'):\n"
         "    for n in ds + fs + ['']:\n"
         "        p = os.path.join(d, n) if n else d\n"
         "        s = os.lstat(p)\n"
         f"        os.lchown(p, s.st_uid + {SHIFT}, s.st_gid + {SHIFT})\n"
         "P"],
        stdin=export.stdout, check=True,
    )  # fmt: skip
    export.wait()
    subprocess.run(["docker", "rm", container], capture_output=True, check=True)


def clean() -> None:
    subprocess.run(
        ["docker", "run", "--rm", "--label", LABEL, "-v", f"{BUNDLE}:/b", IMAGE, "bash", "-c",
         "find /b -mindepth 1 -delete"],
        check=True,
    )  # fmt: skip
    BUNDLE.rmdir()


def oci_seccomp() -> dict[str, object]:
    """The engine-format profile converted for runc: no capability is held, so the rules that
    depend on a capability do not apply, and only the amd64 architectures are kept."""
    source = json.loads((HERE / "hardened-seccomp.json").read_text())
    rules = []
    for rule in source["syscalls"]:
        includes = rule.get("includes", {})
        excludes = rule.get("excludes", {})
        if includes.get("caps") or includes.get("arches") and not set(includes["arches"]) & {"amd64", "x32", "x86"}:
            continue
        if excludes.get("caps") and rule["action"] == "SCMP_ACT_ALLOW":
            pass  # allowed because the capability is absent: keep
        out = {"names": rule["names"], "action": rule["action"]}
        if "errnoRet" in rule:
            out["errnoRet"] = rule["errnoRet"]
        if "args" in rule:
            out["args"] = rule["args"]
        rules.append(out)
    return {
        "defaultAction": "SCMP_ACT_ERRNO",
        "defaultErrnoRet": 1,
        "architectures": ["SCMP_ARCH_X86_64", "SCMP_ARCH_X86", "SCMP_ARCH_X32"],
        "syscalls": rules,
    }


def config(args: list[str], *, limits: dict[str, object], probe: bool = False) -> dict[str, object]:
    caps: dict[str, list[str]] = {k: [] for k in ("bounding", "effective", "inheritable", "permitted", "ambient")}
    memory = int(limits.get("memory", 8 << 30))
    return {
        "ociVersion": "1.2.0",
        "process": {
            "terminal": False,
            "user": {"uid": 10001, "gid": 10001},
            "args": args,
            # A probe sees what a sandbox of the launcher sees: the image's own variables only.
            "env": ["PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8", "HOSTNAME=sandbox",
                    "PYTHON_VERSION=3.14.10", "PYTHONDONTWRITEBYTECODE=1", "PYTHONUNBUFFERED=1"]
            if probe else [
                "PATH=/usr/local/bin:/usr/bin:/bin", "PYTHONPATH=/site", "HOME=/scratch",
                "PYTHONDONTWRITEBYTECODE=1", "S4_THREADS=4", "S4_TRANSPORT=tcp",
            ],
            "cwd": "/scratch",
            "capabilities": caps,
            "noNewPrivileges": True,
            "rlimits": [{"type": "RLIMIT_NOFILE", "hard": int(limits.get("nofile", 4096)), "soft": int(limits.get("nofile", 4096))}],
        },
        "root": {"path": "/b/rootfs", "readonly": True},
        "hostname": "sandbox",
        "mounts": [
            {"destination": "/proc", "type": "proc", "source": "proc", "options": ["nosuid", "noexec", "nodev"]},
            {"destination": "/dev", "type": "tmpfs", "source": "tmpfs",
             "options": ["nosuid", "strictatime", "mode=755", "size=65536k"]},
            {"destination": "/dev/pts", "type": "devpts", "source": "devpts",
             "options": ["nosuid", "noexec", "newinstance", "ptmxmode=0666", "mode=0620"]},
            {"destination": "/sys", "type": "bind", "source": "/sys",
             "options": ["rbind", "nosuid", "noexec", "nodev", "ro"]},
            {"destination": "/scratch", "type": "tmpfs", "source": "tmpfs",
             "options": ["rw", "noexec", "nosuid", "nodev", f"size={limits.get('scratch', '1g')}",
                         "uid=10001", "gid=10001", "mode=0700"]},
            {"destination": "/site", "type": "bind", "source": "/site", "options": ["rbind", "ro"]},
            {"destination": "/data", "type": "bind", "source": "/data", "options": ["rbind", "ro"]},
            {"destination": "/work", "type": "bind", "source": "/spike", "options": ["rbind", "ro"]},
            {"destination": "/probe.py", "type": "bind", "source": "/probe.py", "options": ["bind", "ro"]},
        ],
        "linux": {
            "uidMappings": [{"containerID": 0, "hostID": SHIFT, "size": 65536}],
            "gidMappings": [{"containerID": 0, "hostID": SHIFT, "size": 65536}],
            "namespaces": [
                {"type": "pid"}, {"type": "ipc"}, {"type": "uts"}, {"type": "mount"},
                {"type": "cgroup"}, {"type": "user"},
            ],  # the network namespace is the helper's own, made by `inner` with a loopback
            "resources": {
                "memory": {"limit": memory, "swap": memory},
                "pids": {"limit": int(limits.get("pids", 512))},
                "cpu": {"cpus": "0-3"},
                "devices": [{"allow": False, "access": "rwm"}],
            },
            "cgroupsPath": f"s4userns{uuid.uuid4().hex[:8]}",
            "seccomp": oci_seccomp(),
            "maskedPaths": [
                "/proc/acpi", "/proc/asound", "/proc/kcore", "/proc/keys", "/proc/latency_stats",
                "/proc/timer_list", "/proc/timer_stats", "/proc/sched_debug", "/proc/scsi",
                "/sys/firmware", "/sys/devices/virtual/powercap",
            ],
            "readonlyPaths": ["/proc/bus", "/proc/fs", "/proc/irq", "/proc/sys", "/proc/sysrq-trigger"],
        },
    }


def loopback_up() -> None:
    """Own network namespace with a loopback interface, as the engine makes for `network none`."""
    os.unshare(os.CLONE_NEWNET)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    request = struct.pack("16sH14s", b"lo", 0, b"")
    import fcntl

    flags = struct.unpack("16sH14s", fcntl.ioctl(sock, 0x8913, request))[1]  # SIOCGIFFLAGS
    fcntl.ioctl(sock, 0x8914, struct.pack("16sH14s", b"lo", flags | 1, b""))  # SIOCSIFFLAGS: UP


def inner(args: list[str]) -> int:
    limits: dict[str, object] = {}
    while args and args[0].startswith("--"):
        key, value = args.pop(0)[2:].split("=", 1)
        limits[key] = int(value) if value.isdigit() else value
    # Mount the bundle's tmp area for the config; the rootfs is under /b.
    if args and args[0] == "probe":
        process = ["python", "-s", "/probe.py", *args[1:]]
    elif args and args[0] == "sh":
        process = args[1:]
    else:
        process = ["python", "-s", "/work/workload.py", *args]
    spec = config(process, limits=limits, probe=bool(args) and args[0] == "probe")
    if "no-seccomp" in limits:
        del spec["linux"]["seccomp"]  # type: ignore[index]
    name = f"s4u{uuid.uuid4().hex[:8]}"
    directory = pathlib.Path("/tmp/bundle-" + name)
    directory.mkdir()
    (directory / "config.json").write_text(json.dumps(spec))
    if not limits.get("host-net"):
        loopback_up()
    # A copy that any user may execute: runc re-executes a sealed copy of itself as the
    # container's user, and a root-only copy is refused in a user namespace.
    subprocess.run(["cp", "/usr/sbin/runc", "/tmp/runc"], check=True)
    os.chmod("/tmp/runc", 0o755)
    started = time.perf_counter()
    result = subprocess.run(
        ["/tmp/runc", "--root", "/tmp/runc-root", "run", "-b", str(directory), name], check=False
    )
    print(f"RUNC_WALL {time.perf_counter() - started:.4f}", file=sys.stderr)
    return result.returncode


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "prepare":
        prepare()
    elif command == "clean":
        clean()
    elif command == "inner":
        sys.exit(inner(sys.argv[2:]))
    elif command == "run":
        sys.exit(subprocess.run(helper(sys.argv[2:]), check=False).returncode)
    elif command in ("check", "exec"):
        # check OPTIONS... PROBE-ARGS...   |   exec OPTIONS... -- COMMAND...
        rest = sys.argv[2:]
        options = [a for a in rest if a.startswith("--") and "=" in a]
        tail = [a for a in rest if a not in options]
        verb = ["probe"] if command == "check" else ["sh"]
        if command == "exec" and tail and tail[0] == "--":
            tail = tail[1:]
        sys.exit(subprocess.run(helper([*options, *verb, *tail]), check=False).returncode)
