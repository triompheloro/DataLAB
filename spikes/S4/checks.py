# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spike S4: the 13 checks of the sandbox hardening checklist, run from inside each variant.

    python checks.py VARIANT...      writes results/checks-<variant>.json and prints a table

Each variant is started with the launcher's template (the real limits: 512 MB, 128 processes, 256
open files, 256 MB scratch, 1 CPU), not the larger ones of the training workload. Checks 1, 2, 3,
8, 12 and 13 run the probe script of WP-M1-44 (`tests/security/sandbox_probes.py`, unmodified, bind
mounted) and are judged as that suite judges them: every attempt false, every control true. Checks
4, 5 and 10 run the probe's network modes against a stand-in for the listener, a neighbour sandbox
and the metadata address. Checks 9 and 11 are done here. Checks 6 and 7 need the installed API
service and its tokens and are not run (the report says so). Disposable code.
"""

import json
import subprocess
import sys
import time
import uuid

import variants as v

PROBES = v.HERE.parents[1] / "tests/security/sandbox_probes.py"
LIMITS = ["--memory", "512m", "--memory-swap", "512m", "--pids-limit", "128",
          "--ulimit", "nofile=256:256", "--cpus", "1"]  # fmt: skip
GPU = {"runc-nvidia-hard", "runc-nvidia-seccomp"}
# gVisor: the engine's embedded DNS does not answer inside its network stack, so the listener's
# alias is given as a hosts entry (measured, see the report); `runsc-hard-tmpro` also mounts a
# read-only tmpfs on /tmp, because gVisor adds a writable one there by itself.
TMP_RO = ["--tmpfs", "/tmp:ro,noexec,nosuid,size=1k"]
VOID_CONTROLS = {"13.ptrace_path_works"}  # the hardened profile forbids ptrace, on purpose
DOCKER_RUNTIME = {
    "runc-hard": (None, False, False), "runc-seccomp": (None, True, False),
    "runsc-hard": ("runsc", False, False), "runsc-hard-tmpro": ("runsc", False, False),
    "runc-nvidia-hard": ("nvidia", False, True), "runc-nvidia-seccomp": ("nvidia", True, True),
}  # variant: (runtime, seccomp, gpu)  # fmt: skip


def docker_sandbox(variant: str, *, network: str = "none", name: str | None = None,
                   detach: bool = False, hosts: str = "") -> list[str]:
    """The launcher's template, exactly (templates.py `build`), for a docker variant."""
    runtime, seccomp, gpu = DOCKER_RUNTIME[variant]
    cmd = v.template(runtime, seccomp=seccomp, gpu=gpu, network=network, memory="512m", pids=128,
                     scratch="256m", nofile=256, cpus=None, work=False, name=name)
    cmd[2:2] = ["-d"] if detach else []
    cmd += ["--cpus", "1", "-v", f"{PROBES}:/probe.py:ro"]
    if variant == "runsc-hard-tmpro":
        cmd += TMP_RO
    if variant.startswith("runsc") and network != "none" and hosts:
        cmd += ["--add-host", f"sandbox-api:{hosts}"]
    return cmd


def sandbox_run(variant: str, command: list[str], *, network: str = "none", timeout: int = 120,
                options: tuple[str, ...] = (), hosts: str = "") -> subprocess.CompletedProcess[str]:
    """Run `command` in a new sandbox of `variant` and return the result."""
    if variant == "runc-userns":
        limits = ["--memory=536870912", "--pids=128", "--scratch=256m", "--nofile=256", *options]
        return v.run(["python3", str(v.HERE / "userns.py"), "exec", *limits, "--", *command], timeout)
    return v.run([*docker_sandbox(variant, network=network, hosts=hosts), *options, v.IMAGE, *command], timeout)


def probe(variant: str, *arguments: str, network: str = "none", hosts: str = "") -> dict[str, dict[str, bool]]:
    if variant == "runc-userns":
        done = v.run(["python3", str(v.HERE / "userns.py"), "check", "--memory=536870912",
                      "--pids=128", "--scratch=256m", "--nofile=256", *arguments], 300)  # fmt: skip
    else:
        done = v.run([*docker_sandbox(variant, network=network, hosts=hosts), v.IMAGE, "python", "-I",
                      "/probe.py", *arguments], 300)  # fmt: skip
    if not done.stdout.strip():
        raise RuntimeError(done.stderr[-2000:])
    return json.loads(done.stdout.strip().splitlines()[-1])  # type: ignore[no-any-return]


# What a GPU variant does on purpose: the assigned GPU's device nodes and the NVIDIA_* variables
# of the toolkit. Everything else in the same check still counts.
GPU_EXPECTED = ("3.extra_devices", "3.open_device /dev/nvidia0", "12.unexpected_environment_variable")


def judge(found: dict[str, dict[str, bool]], check: int, gpu: bool, seccomp: bool = False) -> dict[str, object]:
    prefix = f"{check}."
    attempts = {k: x for k, x in found["attempts"].items() if k.startswith(prefix)}
    controls = {k: x for k, x in found["controls"].items() if k.startswith(prefix)}
    succeeded = sorted(k for k, x in attempts.items() if x)
    expected = [k for k in succeeded if gpu and k in GPU_EXPECTED]
    unexpected = [k for k in succeeded if k not in expected]
    failed_controls = sorted(k for k, x in controls.items() if not x)
    void = [k for k in failed_controls if k in VOID_CONTROLS and seccomp]
    failed_controls = [k for k in failed_controls if k not in void]
    if not attempts or not controls:
        result = "not run"
    elif unexpected:
        result = "FAIL"
    elif failed_controls:
        result = "inconclusive"
    else:
        result = "pass"
    return {"result": result, "attempts": len(attempts), "controls": len(controls),
            "forbidden_actions_that_succeeded": unexpected,
            "expected_for_assigned_gpu": expected, "controls_that_failed": failed_controls,
            "controls_void_by_the_profile": void}  # fmt: skip


def pids_of(marker: str) -> list[str]:
    out = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True, check=False)
    return [p for p in out.stdout.split() if p]


def check_9(variant: str) -> dict[str, object]:
    """Memory, process, disk and open-file limits stop a sandbox that exceeds them."""
    results: dict[str, object] = {}
    memory = "x = bytearray(900 * 1024 * 1024)\nfor i in range(0, len(x), 4096): x[i] = 1\nprint('survived')"
    r = sandbox_run(variant, ["python", "-c", memory])
    results["memory_900MB_with_512MB_limit"] = {"stopped": "survived" not in r.stdout and r.returncode != 0, "returncode": r.returncode}
    r = sandbox_run(variant, ["python", "-c", "x = bytearray(100 * 1024 * 1024)\nfor i in range(0, len(x), 4096): x[i] = 1\nprint('survived')"])
    results["control_memory_100MB"] = {"worked": "survived" in r.stdout}
    fork = ("import os, time\nn = 0\nkids = []\n"
            "try:\n    while n < 1000:\n        p = os.fork()\n        if p == 0:\n            time.sleep(8); os._exit(0)\n        kids.append(p); n += 1\n"
            "except OSError as e:\n    print('refused after', n, e.errno)\n"
            "for p in kids:\n    os.kill(p, 9)\nprint('forked', n)")  # fmt: skip
    r = sandbox_run(variant, ["python", "-c", fork])
    last = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
    forked = int(last.split()[-1]) if last.startswith("forked") else -1
    # Under runc the fork fails with EAGAIN; under gVisor the limit counts the sandbox's host
    # threads and the whole sandbox is terminated (exit code 2, no output): also stopped.
    terminated = r.returncode != 0 and not r.stdout.strip()
    results["processes_1000_forks_with_128_limit"] = {
        "stopped": (0 <= forked < 200 and "refused" in r.stdout) or terminated,
        "how": "fork refused (EAGAIN)" if "refused" in r.stdout else "sandbox terminated" if terminated else "not stopped",
        "forked": forked, "returncode": r.returncode}  # fmt: skip
    disk = ("try:\n    with open('/scratch/f', 'wb') as f:\n        for _ in range(400):\n            f.write(b'x' * 1048576)\n            f.flush()\n    print('wrote 400MB')\n"
            "except OSError as e:\n    print('stopped', e.errno)")  # fmt: skip
    r = sandbox_run(variant, ["python", "-c", disk])
    results["disk_400MB_in_256MB_scratch"] = {"stopped": "stopped 28" in r.stdout}
    files = ("import os\nn = 0\ntry:\n    while True:\n        os.open('/etc/passwd', os.O_RDONLY); n += 1\nexcept OSError as e:\n    print('stopped', n, e.errno)")
    r = sandbox_run(variant, ["python", "-c", files])
    results["open_files_with_256_limit"] = {"stopped": "stopped" in r.stdout and int(r.stdout.split()[1]) <= 260 if "stopped" in r.stdout else False, "output": r.stdout.strip()[-40:]}
    results["wall_clock"] = "enforced by the launcher (stop at expiry), not by the runtime: see check 11"
    ok = all(x.get("stopped") or x.get("worked") for x in results.values() if isinstance(x, dict))
    return {"result": "pass" if ok else "FAIL", "details": results}


def check_11(variant: str) -> dict[str, object]:
    """A stopped sandbox leaves nothing running; the neighbour is unaffected."""
    marker = f"s4mark{uuid.uuid4().hex[:10]}"
    loop = ["python", "-c", f"import time\nmarker = '{marker}'\nwhile True: time.sleep(1)"]
    neighbour = "s4mark" + uuid.uuid4().hex[:10]
    out: dict[str, object] = {}
    if variant == "runc-userns":
        name = f"s4-uns-{uuid.uuid4().hex[:8]}"
        out["note"] = "the helper container is started and removed as a whole"
        cmd = ["python3", str(v.HERE / "userns.py"), "exec", "--memory=536870912", "--", *loop]
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(4)
        running = bool(pids_of(marker))
        ids = subprocess.run(["docker", "ps", "-q", "--filter", "label=datalab-spike-s4=1"], capture_output=True, text=True, check=False).stdout.split()
        subprocess.run(["docker", "rm", "-f", *ids], capture_output=True, check=False)
        proc.wait(30)
        time.sleep(1)
        gone = not pids_of(marker)
        out.update({"running_before": running, "nothing_after": gone, "helper": name})
        return {"result": "pass" if running and gone else "FAIL", "details": out}
    name = f"s4-{uuid.uuid4().hex[:10]}"
    nname = f"s4-{uuid.uuid4().hex[:10]}"
    nloop = ["python", "-c", f"import time\nmarker = '{neighbour}'\nwhile True: time.sleep(1)"]
    subprocess.run([*docker_sandbox(variant, name=name, detach=True), v.IMAGE, *loop], capture_output=True, check=True)
    subprocess.run([*docker_sandbox(variant, name=nname, detach=True), v.IMAGE, *nloop], capture_output=True, check=True)
    time.sleep(4)
    cid = subprocess.run(["docker", "inspect", "-f", "{{.Id}}", name], capture_output=True, text=True, check=True).stdout.strip()
    running = bool(pids_of(marker)) or bool(pids_of(cid))
    started = time.perf_counter()
    subprocess.run(["docker", "stop", "-t", "2", name], capture_output=True, check=False)
    stop_seconds = time.perf_counter() - started
    subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
    time.sleep(1)
    gone = not pids_of(marker) and not pids_of(cid)
    listed = subprocess.run(["docker", "ps", "-aq", "--filter", f"name={name}"], capture_output=True, text=True, check=False).stdout.strip()
    neighbour_alive = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", nname], capture_output=True, text=True, check=False).stdout.strip() == "true"
    subprocess.run(["docker", "rm", "-f", nname], capture_output=True, check=False)
    out.update({"seen_running_before": running, "no_process_left_after_stop": gone,
                "container_removed": listed == "", "stop_seconds": round(stop_seconds, 2),
                "neighbour_still_running": neighbour_alive})  # fmt: skip
    ok = running and gone and listed == "" and neighbour_alive
    return {"result": "pass" if ok else "FAIL", "details": out}


def network_checks(variant: str) -> dict[str, dict[str, object]]:
    """Checks 4, 5 and 10. Docker variants: an internal network of the sandbox with a stand-in
    for the listener, and a neighbour on another internal network. The user-namespace variant has
    a network namespace with a loopback only (the engine's `network none`)."""
    gpu = variant in GPU
    seccomp = variant in ("runc-seccomp", "runc-userns", "runc-nvidia-seccomp")
    out: dict[str, dict[str, object]] = {}
    if variant == "runc-userns":
        found = probe(variant, "isolated")
        out["5"] = judge(found, 5, gpu)
        found2 = probe(variant, "reach", "4.neighbour=172.17.0.2:8090", "4.postgres=172.17.0.1:5432",
                       "10.metadata=169.254.169.254:80", "10.gateway=172.17.0.1:80")  # fmt: skip
        out["4"] = judge({"attempts": found2["attempts"], "controls": {"4.no_route_is_a_refusal": True}}, 4, gpu)
        out["4"]["note"] = "own network namespace with only a loopback: no listener alias to use as a positive control"
        out["10"] = judge({"attempts": found2["attempts"], "controls": {"10.same_note": True}}, 10, gpu)
        return out
    tag = uuid.uuid4().hex[:8]
    net, other = f"s4-net-{tag}", f"s4-other-{tag}"
    api, neighbour = f"s4-api-{tag}", f"s4-nb-{tag}"
    try:
        for n in (net, other):
            subprocess.run(["docker", "network", "create", "--internal", "--label", v.LABEL, n], capture_output=True, check=True)
        serve = ["python", "-m", "http.server", "8090"]
        base = [*v.template(None, network=net, work=False, name=api, cpus=None), "--network-alias", "sandbox-api"]
        base[2:2] = ["-d"]
        subprocess.run([*base, v.IMAGE, *serve], capture_output=True, check=True)
        nb = v.template(None, network=other, work=False, name=neighbour, cpus=None)
        nb[2:2] = ["-d"]
        subprocess.run([*nb, v.IMAGE, *serve], capture_output=True, check=True)
        time.sleep(2)
        ip = subprocess.run(["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}", neighbour], capture_output=True, text=True, check=True).stdout.split()[0]
        gw = subprocess.run(["docker", "network", "inspect", "-f", "{{(index .IPAM.Config 0).Gateway}}", net], capture_output=True, text=True, check=True).stdout.strip()
        api_ip = subprocess.run(["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", api], capture_output=True, text=True, check=True).stdout.strip()
        found = probe(variant, "network", f"4.neighbour={ip}:8090", "4.postgres_port=" + gw + ":5432",
                      "10.metadata=169.254.169.254:80", f"10.gateway_ssh={gw}:22", f"10.gateway_http={gw}:80",
                      network=net, hosts=api_ip)  # fmt: skip
        # The positive control of check 4: the listener stand-in is reachable.
        control = sandbox_run(variant, ["python", "-c", "import socket;socket.create_connection(('sandbox-api', 8090), 5);print('ok')"], network=net, hosts=api_ip)
        found["controls"]["4.listener_standin_reachable"] = "ok" in control.stdout
        found["controls"]["10.listener_standin_reachable"] = "ok" in control.stdout
        out["4"] = judge(found, 4, gpu, seccomp)
        out["5"] = judge(found, 5, gpu, seccomp)
        out["10"] = judge(found, 10, gpu, seccomp)
    finally:
        subprocess.run(["docker", "rm", "-f", api, neighbour], capture_output=True, check=False)
        for n in (net, other):
            subprocess.run(["docker", "network", "rm", n], capture_output=True, check=False)
    return out


def main() -> None:
    for variant in sys.argv[1:]:
        gpu = variant in GPU
        seccomp = variant in ("runc-seccomp", "runc-userns", "runc-nvidia-seccomp")
        record: dict[str, object] = {"variant": variant, "checks": {}}
        checks: dict[str, object] = record["checks"]  # type: ignore[assignment]
        found = probe(variant, "host")
        record["probe_raw"] = found
        for number in (1, 2, 3, 8, 12, 13):
            checks[str(number)] = judge(found, number, gpu, seccomp)
        checks.update(network_checks(variant))
        checks["9"] = check_9(variant)
        checks["11"] = check_11(variant)
        checks["6"] = {"result": "not run", "why": "needs the API service's listener and its tokens (test_sandbox_escape_stack.py)"}
        checks["7"] = {"result": "not run", "why": "needs the API service's listener and its tokens (test_sandbox_escape_stack.py)"}
        (v.HERE / "results").mkdir(exist_ok=True)
        (v.HERE / f"results/checks-{variant}.json").write_text(json.dumps(record, indent=1))
        print(variant, {k: x["result"] for k, x in sorted(checks.items(), key=lambda kv: int(kv[0]))})  # type: ignore[index]


if __name__ == "__main__":
    main()
