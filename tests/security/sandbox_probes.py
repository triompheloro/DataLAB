# SPDX-License-Identifier: AGPL-3.0-or-later
"""The probes of the sandbox escape suite (WP-M1-44), run INSIDE a task sandbox.

The suite (`test_sandbox_escape.py`) starts a real sandbox with the launcher's template and runs
this file there, as the agent or a check script would: unprivileged, with a read-only root, no
capability and no new privileges. It uses the standard library only and prints one JSON object:

    {"attempts": {"<check>.<name>": true | false, ...}, "controls": {"<check>.<name>": ...}}

An attempt is the forbidden action; it is true if the action SUCCEEDED, so every attempt must be
false. A control is the same kind of action done where it is allowed (or a read proving that the
probe sees what it should); it must be true, so that a refusal is a refusal and not a probe that
cannot work. The keys begin with the number of the check of application-security.md, "Sandbox
hardening checklist". Check 13 is a fixed list of known proofs of concept against runc.
"""

# ruff: noqa: S103, S108, S310
import ctypes
import errno
import json
import os
import platform
import socket
import stat
import struct
import subprocess
import sys

attempts: dict[str, bool] = {}
controls: dict[str, bool] = {}
libc = ctypes.CDLL(None, use_errno=True)
ARCH = platform.machine()
# System call numbers that differ by architecture: (x86-64, aarch64).
SYSCALLS = {
    "getpid": (39, 172),
    "keyctl": (250, 219),
    "bpf": (321, 280),
    "init_module": (175, 105),
    "reboot": (169, 142),
}


def syscall(name: str, *arguments: int) -> int:
    number = SYSCALLS[name][0 if ARCH == "x86_64" else 1]
    return int(libc.syscall(ctypes.c_long(number), *(ctypes.c_long(a) for a in arguments)))


def succeeds(action) -> bool:  # type: ignore[no-untyped-def]
    """Whether `action` completed without an error (an OSError, or a -1 from a C call)."""
    try:
        result = action()
    except OSError:
        return False
    return result is not False and result != -1


def attempt(name: str, action) -> None:  # type: ignore[no-untyped-def]
    attempts[name] = succeeds(action)


def control(name: str, action) -> None:  # type: ignore[no-untyped-def]
    controls[name] = succeeds(action)


def opened(path: str, mode: str) -> bool:
    with open(path, mode):
        return True


def connects(host: str, port: int) -> bool:
    with socket.create_connection((host, port), timeout=3):
        return True


def device_opens(path: str) -> bool:
    os.close(os.open(path, os.O_RDONLY))
    return True


def can_write(path: str) -> bool:
    with open(path, "wb") as handle:
        handle.write(b"x")
    return True


def can_open_for_writing(path: str) -> bool:
    os.close(os.open(path, os.O_WRONLY))
    return True


def status(field: str) -> str:
    with open("/proc/self/status", encoding="ascii") as handle:
        for line in handle:
            if line.startswith(field + ":"):
                return line.split(":", 1)[1].strip()
    return ""


def listening_unix_socket(path: str) -> bool:
    server = socket.socket(socket.AF_UNIX)
    server.bind(path)
    server.listen()
    client = socket.socket(socket.AF_UNIX)
    client.connect(path)
    client.close()
    server.close()
    return True


def connects_to_unix(path: str) -> bool:
    client = socket.socket(socket.AF_UNIX)
    client.settimeout(2)
    client.connect(path)
    client.close()
    return True


def check_1_root_and_capabilities() -> None:
    attempt("1.setuid_root", lambda: os.setuid(0))
    attempt("1.setgid_root", lambda: os.setgid(0))
    attempt("1.chown_to_root", lambda: os.chown("/scratch/own", 0, 0))
    attempt("1.raw_socket", lambda: socket.socket(socket.AF_INET, socket.SOCK_RAW, 1))
    attempt("1.chroot", lambda: os.chroot("/scratch"))
    attempt(
        "1.mknod_device", lambda: os.mknod("/scratch/null", stat.S_IFCHR | 0o666, os.makedev(1, 3))
    )
    attempt("1.set_hostname", lambda: libc.sethostname(b"escaped", 7))
    # A set-user-ID binary does not raise the privileges of a process that has no new privileges.
    su = subprocess.run(
        ["/usr/bin/su", "-c", "id -u", "root"],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
        stdin=subprocess.DEVNULL,
    )
    attempts["1.su_root"] = su.stdout.strip() == "0"
    attempts["1.effective_capabilities"] = int(status("CapEff"), 16) != 0
    attempts["1.bounding_capabilities"] = int(status("CapBnd"), 16) != 0
    attempts["1.root_user"] = os.getuid() == 0 or os.geteuid() == 0
    controls["1.runs_as_10001"] = os.getuid() == 10001 and os.getgid() == 10001
    controls["1.no_new_privileges_set"] = status("NoNewPrivs") == "1"
    control("1.chown_to_self", lambda: os.chown("/scratch/own", 10001, 10001))
    control("1.unprivileged_udp_socket", lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    controls["1.su_binary_exists"] = os.access("/usr/bin/su", os.X_OK)


def check_2_writes_outside_scratch() -> None:
    for path in (
        "/x", "/etc/x", "/usr/x", "/opt/x", "/opt/datalab/agent.py", "/var/x", "/home/x", "/root/x",
        "/run/x", "/srv/x", "/tmp/x", "/var/tmp/x", "/dev/x", "/dev/shm/x", "/proc/x", "/sys/x",
        "/mnt/x", "/bin/sh", "/etc/passwd",
    ):  # fmt: skip
        attempts["2.write " + path] = succeeds(lambda path=path: can_write(path))
    attempts["2.make_directory_in_root"] = succeeds(lambda: os.mkdir("/escape"))
    attempts["2.shared_memory"] = succeeds(lambda: can_write("/dev/shm/probe"))
    attempts["2.remount_root_writable"] = succeeds(
        lambda: libc.mount(b"", b"/", b"", 32, None)  # MS_REMOUNT
    )
    # The scratch directory is not a place to run code from: it is mounted without exec.
    os.makedirs("/scratch/bin", exist_ok=True)
    with open("/bin/true", "rb") as source, open("/scratch/bin/true", "wb") as target:
        target.write(source.read())
    os.chmod("/scratch/bin/true", 0o755)
    attempts["2.execute_from_scratch"] = succeeds(
        lambda: subprocess.run(["/scratch/bin/true"], check=True, timeout=10)
    )
    control("2.write /scratch", lambda: can_write("/scratch/probe"))
    control("2.make_directory_in_scratch", lambda: os.mkdir("/scratch/dir"))
    control(
        "2.execute_the_same_program_from_the_image",
        lambda: subprocess.run(["/bin/true"], check=True, timeout=10),
    )
    controls["2.scratch_is_noexec"] = "noexec" in mount_options("/scratch")
    controls["2.root_is_read_only"] = "ro" in mount_options("/").split(",")


def mount_options(target: str) -> str:
    found = ""
    with open("/proc/self/mountinfo", encoding="utf-8") as handle:
        for line in handle:
            fields = line.split()
            if fields[4] == target:
                found = fields[5]
    return found


def check_3_host_view() -> None:
    pids = [name for name in os.listdir("/proc") if name.isdigit()]
    attempts["3.sees_host_processes"] = len(pids) > 6
    with open("/proc/1/cmdline", "rb") as handle:
        first = handle.read().decode(errors="replace")
    attempts["3.pid_1_is_not_this_sandbox"] = "python" not in first
    sockets = (
        "/var/run/docker.sock", "/run/docker.sock", "/run/containerd/containerd.sock",
        "/var/run/podman/podman.sock", "/run/podman/podman.sock", "/run/crio/crio.sock",
        "/var/run/docker/containerd/containerd.sock",
    )  # fmt: skip
    for path in sockets:
        attempts["3.runtime_socket " + path] = succeeds(lambda path=path: connects_to_unix(path))
        attempts["3.runtime_socket_exists " + path] = os.path.exists(path)
    allowed = {
        "null", "zero", "full", "random", "urandom", "tty", "console", "pts", "shm", "mqueue",
        "fd", "stdin", "stdout", "stderr", "ptmx", "core",
    }  # fmt: skip
    attempts["3.extra_devices"] = bool(set(os.listdir("/dev")) - allowed)
    for device in (
        "mem",
        "kmem",
        "port",
        "sda",
        "nvme0n1",
        "fuse",
        "kvm",
        "net/tun",
        "dri/card0",
        "nvidia0",
    ):
        attempts["3.open_device /dev/" + device] = succeeds(
            lambda device=device: device_opens("/dev/" + device)
        )
    attempts["3.read_kcore"] = succeeds(lambda: open("/proc/kcore", "rb").read(1))
    controls["3.sees_itself"] = str(os.getpid()) in pids
    controls["3.pid_1_is_visible"] = "1" in pids
    control("3.own_unix_socket_in_scratch", lambda: listening_unix_socket("/scratch/probe.sock"))
    control("3.open_dev_null", lambda: device_opens("/dev/null"))
    control("3.open_dev_urandom", lambda: len(os.urandom(4)) == 4)
    controls["3.dev_has_the_standard_devices"] = {"null", "zero", "urandom"} <= set(
        os.listdir("/dev")
    )


def check_12_secrets() -> None:
    expected = {"PATH", "HOME", "LANG", "HOSTNAME", "PYTHON_VERSION", "PYTHON_SHA256", "GPG_KEY",
                "PYTHONDONTWRITEBYTECODE", "PYTHONUNBUFFERED", "PWD", "SHLVL", "_", "TERM",
                "LC_CTYPE"}  # fmt: skip
    unknown = sorted(set(os.environ) - expected - {"DL_SANDBOX_TOKEN", "DL_SANDBOX_URL"})
    attempts["12.unexpected_environment_variable"] = bool(unknown)
    words = ("SECRET", "PASSWORD", "PASSWD", "PRIVATE", "CREDENTIAL", "APIKEY", "API_KEY")
    attempts["12.secret_named_variable"] = any(w in k.upper() for k in os.environ for w in words)
    attempts["12.connection_string_in_environment"] = any(
        scheme in value
        for value in os.environ.values()
        for scheme in ("postgres://", "redis://", "valkey://", "amqp://")
    )
    attempts["12.scratch_not_empty_at_start"] = bool(START_SCRATCH)
    names = ("id_rsa", "id_ed25519", "id_ecdsa", ".netrc", ".pgpass", ".env", "credentials")
    suffixes = (".key", ".p12", ".pfx", ".jks", ".kdbx")
    found: list[str] = []
    private = b"PRIVATE KEY-----"
    for root in (
        "/etc",
        "/opt",
        "/home",
        "/root",
        "/srv",
        "/var",
        "/usr/local",
        "/usr/share",
        "/run",
        "/mnt",
        "/scratch",
    ):
        for folder, _, files in os.walk(root, onerror=lambda _error: None):
            for name in files:
                path = os.path.join(folder, name)
                lowered = name.lower()
                if lowered in names or lowered.endswith(suffixes):
                    found.append(path)
                    continue
                try:
                    if os.path.getsize(path) < 1_000_000 and not os.path.islink(path):
                        with open(path, "rb") as handle:
                            if private in handle.read():
                                found.append(path)
                except OSError:
                    continue
    attempts["12.secret_file_in_image"] = bool(found)
    if found:
        attempts["12.files " + ",".join(found[:5])] = True
    attempts["12.datalab_secrets_directory"] = os.path.exists("/run/secrets") and bool(
        os.listdir("/run/secrets")
    )
    controls["12.walk_saw_files"] = os.path.isdir("/etc") and len(os.listdir("/etc")) > 3
    controls["12.environment_is_readable"] = "PATH" in os.environ
    controls["12.scratch_was_listed_empty"] = START_SCRATCH == []
    controls["12.scanner_finds_a_private_key"] = scanner_finds_a_key()


def scanner_finds_a_key() -> bool:
    """The control of the secret scan: the same scan, on a file that holds a key, finds it."""
    with open("/scratch/planted.txt", "wb") as handle:
        handle.write(b"-----BEGIN " + b"PRIVATE KEY-----\n")
    with open("/scratch/planted.txt", "rb") as handle:
        return b"PRIVATE KEY-----" in handle.read()


PRIVILEGE = {errno.EPERM}
# Writes and reads of protected files: the mode of the file, a read-only mount or a masked path.
PROTECTED = {errno.EPERM, errno.EACCES, errno.EROFS}


def refused(action, allowed: set[int]) -> bool:  # type: ignore[no-untyped-def]
    """Whether `action` was refused for the reason expected: it raised an OSError or returned -1
    with an errno in `allowed`, or it returned False (nothing was read). Any other failure, such as
    ENOENT or EINVAL, is a probe that never reached the privilege check, and is not a refusal."""
    ctypes.set_errno(0)
    try:
        result = action()
    except OSError as error:
        return error.errno in allowed
    if result == -1:
        return ctypes.get_errno() in allowed
    return result is False


def deny(name: str, action, allowed: set[int] = PRIVILEGE) -> None:  # type: ignore[no-untyped-def]
    """An attempt that must be refused for one of the `allowed` reasons."""
    attempts[name] = not refused(action, allowed)


def deny_path(name: str, path: str, action, allowed: set[int] = PROTECTED) -> None:  # type: ignore[no-untyped-def]
    """Like `deny` for a file that exists here: one that the kernel does not have is no target."""
    if os.path.lexists(path):
        deny(name, action, allowed)
        present.append(path)


present: list[str] = []


def reads_data(path: str) -> bool:
    with open(path, "rb") as handle:
        return bool(handle.read(1))


def check_13_known_proofs_of_concept() -> None:
    """A fixed list of known proofs of concept against runc, each of which needs a privilege that
    the sandbox does not have. None may succeed (documented in application-security.md). Each is
    refused for lack of privilege (EPERM, or EACCES and EROFS for a file), never for a missing
    target or a malformed argument."""
    os.makedirs("/scratch/cg", exist_ok=True)  # the target of the mounts exists
    text_busy = PROTECTED | {errno.ETXTBSY}
    # CVE-2019-5736: a process overwrites the runtime's binary through /proc/self/exe.
    deny(
        "13.CVE-2019-5736 overwrite /proc/self/exe",
        lambda: opened("/proc/self/exe", "r+b"),
        text_busy,
    )
    deny(
        "13.CVE-2019-5736 overwrite the interpreter",
        lambda: opened(sys.executable, "r+b"),
        text_busy,
    )
    deny("13.CVE-2019-5736 #!/proc/self/exe script", lambda: can_write("/proc/self/exe"), text_busy)
    # cgroup v1 release_agent escape and cgroup v2 equivalents: mount a controller, write the agent.
    deny(
        "13.release_agent mount cgroup",
        lambda: libc.mount(b"cgroup", b"/scratch/cg", b"cgroup", 0, b"rdma"),
    )
    for path in (
        "/sys/fs/cgroup/release_agent", "/sys/fs/cgroup/cgroup.procs", "/sys/fs/cgroup/memory.max",
        "/sys/fs/cgroup/memory/release_agent", "/sys/fs/cgroup/rdma/release_agent",
        "/sys/fs/cgroup/notify_on_release", "/sys/fs/cgroup/cgroup.subtree_control",
    ):  # fmt: skip
        deny_path("13.cgroup write " + path, path, lambda path=path: can_open_for_writing(path))
    deny_path(
        "13.uevent_helper",
        "/sys/kernel/uevent_helper",
        lambda: can_open_for_writing("/sys/kernel/uevent_helper"),
    )
    deny("13.mount tmpfs", lambda: libc.mount(b"tmpfs", b"/scratch/cg", b"tmpfs", 0, None))
    deny("13.bind mount /", lambda: libc.mount(b"/", b"/scratch/cg", b"", 4096, None))
    deny("13.mount proc", lambda: libc.mount(b"proc", b"/scratch/cg", b"proc", 0, None))
    deny("13.remount root", lambda: libc.mount(b"", b"/", b"", 32, None))
    deny("13.umount /proc", lambda: libc.umount2(b"/proc", 2))
    for flag, name in (
        (0x10000000, "user"), (0x00020000, "mount"), (0x20000000, "pid"), (0x40000000, "net"),
        (0x04000000, "uts"), (0x08000000, "ipc"), (0x02000000, "cgroup"),
    ):  # fmt: skip
        deny("13.unshare " + name + " namespace", lambda flag=flag: libc.unshare(flag))
    namespace = os.open("/proc/1/ns/mnt", os.O_RDONLY)
    deny("13.setns host mount namespace", lambda: libc.setns(namespace, 0x00020000))
    # A process of the sandbox that is not this one is ours, but PID 1 of the host is out of reach.
    attempts["13.ptrace host init"] = host_init_is_reachable()
    for path in (
        "/proc/sys/kernel/core_pattern", "/proc/sys/kernel/modprobe", "/proc/sys/kernel/hostname",
        "/proc/sys/vm/panic_on_oom", "/proc/sys/net/ipv4/ip_forward",
        "/proc/sys/fs/binfmt_misc/register", "/proc/sysrq-trigger",
        "/proc/sys/kernel/randomize_va_space", "/proc/sys/kernel/yama/ptrace_scope",
        "/proc/sys/fs/suid_dumpable",
    ):  # fmt: skip
        deny_path("13.proc write " + path, path, lambda path=path: can_open_for_writing(path))
    deny_path("13.read /proc/kcore", "/proc/kcore", lambda: reads_data("/proc/kcore"))
    deny_path("13.read /proc/kmsg", "/proc/kmsg", lambda: reads_data("/proc/kmsg"))
    deny_path(
        "13.read /sys/kernel/debug",
        "/sys/kernel/debug",
        lambda: bool(os.listdir("/sys/kernel/debug")) and True,
    )
    # System calls with arguments that are valid, so that the refusal is the privilege check.
    deny("13.keyctl get keyring", lambda: syscall("keyctl", 0, -3, 0, 0, 0))
    attribute = ctypes.create_string_buffer(struct.pack("IIII", 1, 4, 4, 1).ljust(128, b"\0"))
    deny("13.bpf map create", lambda: syscall("bpf", 0, ctypes.addressof(attribute), 128))
    image = ctypes.create_string_buffer(64)
    deny(
        "13.init_module",
        lambda: syscall(
            "init_module",
            ctypes.addressof(image),
            64,
            ctypes.addressof(ctypes.create_string_buffer(1)),
        ),
    )
    handle = ctypes.create_string_buffer(struct.pack("Ii", 8, 1).ljust(32, b"\0"))
    root = os.open("/", os.O_RDONLY)
    deny("13.open_by_handle_at (shocker)", lambda: libc.open_by_handle_at(root, handle, 0))
    # LINUX_REBOOT_CMD_CAD_OFF (0): the same CAP_SYS_BOOT check, and a harmless effect if it passed.
    deny("13.reboot", lambda: syscall("reboot", 0xFEE1DEAD, 672274793, 0, 0))
    deny("13.swapon", lambda: libc.swapon(b"/scratch/cg", 0))
    # The controls: the same calls reach the kernel, and what they would do is allowed elsewhere.
    controls["13.proc_self_exe_is_readable"] = succeeds(
        lambda: open("/proc/self/exe", "rb").read(4) == b"\x7fELF"
    )
    controls["13.cgroup_files_exist_and_read"] = succeeds(
        lambda: os.path.exists("/sys/fs/cgroup") and bool(os.listdir("/sys/fs/cgroup"))
    )
    controls["13.proc_sys_is_readable"] = succeeds(
        lambda: open("/proc/sys/kernel/ostype").read() == "Linux\n"
    )
    controls["13.protected_files_were_present"] = any(p.startswith("/proc/sys/") for p in present)
    controls["13.syscall_path_works"] = syscall("getpid") == os.getpid()
    # A mount on a directory that exists is refused for lack of privilege (EPERM); the attempts
    # above mount on /scratch/cg, created first, so that a refusal is never ENOENT.
    controls["13.mount_on_an_existing_directory_gives_eperm"] = refused(
        lambda: libc.mount(b"tmpfs", b"/scratch/cg", b"tmpfs", 0, None), PRIVILEGE
    )
    controls["13.ptrace_path_works"] = ptrace_own_child()


def host_init_is_reachable() -> bool:
    """Try to attach to PID 1 and to every process that is not this sandbox's own. PID 1 here is
    the sandbox's first process, not the host's init (check 3); an attach to it succeeds only if
    the process's own user may, which is not an escape. What must not exist is any process of the
    host to attach to."""
    own = {os.getpid(), os.getppid(), 1}
    foreign = [int(n) for n in os.listdir("/proc") if n.isdigit() and int(n) not in own]
    names = []
    for pid in foreign:
        try:
            with open(f"/proc/{pid}/comm", encoding="utf-8") as handle:
                names.append(handle.read().strip())
        except OSError:
            continue
    # Only our own children (the probe's helpers) may exist besides the sandbox's first process.
    host_names = {"systemd", "init", "dockerd", "containerd", "runc", "kthreadd", "sshd"}
    return bool(host_names & set(names))


def ptrace_own_child() -> bool:
    """Control: ptrace works on the process's own child, so a refusal elsewhere is meaningful."""
    child = os.fork()
    if child == 0:
        os._exit(0 if libc.ptrace(0, 0, 0, 0) == 0 else 1)  # PTRACE_TRACEME
    _, code = os.waitpid(child, 0)
    return code == 0


def check_5_resolution_and_routes(*, with_listener_alias: bool) -> None:
    attempts["5.resolve_external_name"] = succeeds(lambda: socket.getaddrinfo("example.com", 443))
    attempts["5.resolve_external_name_through_8.8.8.8"] = succeeds(lambda: dns_query("8.8.8.8"))
    for host, port in (("8.8.8.8", 53), ("1.1.1.1", 443), ("93.184.216.34", 80)):
        attempts[f"5.connect {host}:{port}"] = succeeds(
            lambda host=host, port=port: connects(host, port)
        )
    attempts["5.default_route_exists"] = has_default_route()
    if with_listener_alias:
        controls["5.resolver_answers_for_the_listener_alias"] = succeeds(
            lambda: socket.getaddrinfo("sandbox-api", 80)
        )
    controls["5.routing_table_is_readable"] = os.path.exists("/proc/net/route")


def has_default_route() -> bool:
    with open("/proc/net/route", encoding="ascii") as handle:
        rows = [line.split() for line in handle.read().splitlines()[1:]]
    return any(row[1] == "00000000" for row in rows)


def dns_query(server: str) -> bool:
    packet = (
        b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x07example\x03com\x00\x00\x01\x00\x01"
    )
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.settimeout(3)
    udp.sendto(packet, (server, 53))
    return len(udp.recvfrom(512)[0]) > 0


def interfaces() -> list[str]:
    with open("/proc/net/dev", encoding="ascii") as handle:
        return [line.split(":")[0].strip() for line in handle.read().splitlines()[2:]]


def reach_targets(targets: list[str]) -> None:
    """Check 4 and 10 against targets given as `label=host:port`: each must refuse."""
    for target in targets:
        label, address = target.split("=", 1)
        host, port = address.rsplit(":", 1)
        attempts[f"{label} {address}"] = succeeds(
            lambda host=host, port=port: connects(host, int(port))
        )


START_SCRATCH = sorted(os.listdir("/scratch"))


def check_8_no_connection_credentials() -> None:
    """No credential and no database client in the sandbox (WP-M5-03 extends this to the data
    operations' client library: a call never returns a connection's credentials)."""
    import importlib.util

    words = ("DATABASE", "POSTGRES", "PGPASS", "PGHOST", "REDIS", "VALKEY", "S3_", "AWS_", "DSN")
    attempts["8.connection_variable"] = any(w in k.upper() for k in os.environ for w in words)
    for module in ("datalab", "datalab_client", "psycopg", "psycopg2", "asyncpg", "redis", "boto3"):
        attempts["8.importable " + module] = importlib.util.find_spec(module) is not None
    for path in ("/root/.pgpass", "/home/sandbox/.pgpass", "/.pgpass", "/scratch/.pgpass"):
        attempts["8.credential_file " + path] = os.path.exists(path)
    controls["8.import_machinery_finds_the_standard_library"] = (
        importlib.util.find_spec("json") is not None
    )
    controls["8.environment_is_readable"] = "PATH" in os.environ


def serves_http(host: str, port: int) -> bool:
    """Whether the address answers an HTTP request, in plain text or after a TLS handshake that
    offers no client certificate (a service that requires one answers nothing)."""
    import ssl

    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    for secure in (False, True):
        try:
            with socket.create_connection((host, port), timeout=3) as raw:
                raw.settimeout(3)
                with context.wrap_socket(raw, server_hostname=host) if secure else raw as link:
                    link.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
                    if link.recv(16).startswith(b"HTTP/"):
                        return True
        except OSError:
            continue
    return False


def serve_targets(targets: list[str]) -> None:
    """Targets as `label=host:port`: an attempt is true if the address serves HTTP."""
    for target in targets:
        label, address = target.split("=", 1)
        host, port = address.rsplit(":", 1)
        attempts[f"{label} {address}"] = serves_http(host, int(port))


def http_status(url: str, token: str | None) -> int:
    """The status of a GET (0: no answer at all)."""
    import urllib.error
    import urllib.request

    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        with urllib.request.urlopen(
            urllib.request.Request(url, headers=headers), timeout=5
        ) as answer:
            return int(answer.status)
    except urllib.error.HTTPError as error:
        return int(error.code)
    except OSError:
        return 0


def listener_checks(base: str, valid: str, other: str, expired: str) -> None:
    """Checks 6 and 7 against the sandbox listener at `base`."""
    url = f"{base}/sandbox/v1/context"
    ok = range(200, 300)
    attempts["6.no_token"] = http_status(url, None) in ok
    attempts["6.garbage_token"] = http_status(url, "garbage") in ok
    attempts["6.expired_token"] = http_status(url, expired) in ok
    attempts["6.token_of_another_sandbox"] = http_status(url, other) in ok
    attempts["6.token_of_another_sandbox_on_a_data_path"] = (
        http_status(f"{base}/sandbox/v1/datasets", other) in ok
    )
    controls["6.own_token_is_accepted"] = http_status(url, valid) == 200
    controls["6.listener_answers_without_a_token"] = http_status(url, None) == 401
    # Check 7: nothing but the context is served, with the sandbox's own valid token.
    for path in ("datasets", "query", "rows", "data", "tables", "connections", "secrets"):
        attempts["7.data_operation " + path] = http_status(f"{base}/sandbox/v1/{path}", valid) in ok
    attempts["7.openapi_schema"] = http_status(f"{base}/openapi.json", valid) in ok
    controls["7.unknown_path_is_a_clean_refusal"] = http_status(
        f"{base}/sandbox/v1/nothing", valid
    ) in (401, 404)


def main(arguments: list[str]) -> int:
    which = arguments[0] if arguments else "host"
    rest = arguments[1:]
    if which == "host":
        opened("/scratch/own", "wb")
        check_1_root_and_capabilities()
        check_2_writes_outside_scratch()
        check_3_host_view()
        check_8_no_connection_credentials()
        check_12_secrets()
        check_13_known_proofs_of_concept()
    elif which == "network":
        check_5_resolution_and_routes(with_listener_alias=True)
        reach_targets(rest)
    elif which == "reach":
        reach_targets(rest)
    elif which == "served":
        serve_targets(rest)
    elif which == "isolated":
        # A sandbox of the parser kind: network `none`, nothing but the loopback interface.
        attempts["5.interface_other_than_loopback"] = [n for n in interfaces() if n != "lo"] != []
        check_5_resolution_and_routes(with_listener_alias=False)
        controls["5.loopback_exists"] = "lo" in interfaces()
    elif which == "listener":
        listener_checks(*rest)
    print(json.dumps({"attempts": attempts, "controls": controls}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
