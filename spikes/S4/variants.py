# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spike S4: the sandbox variants, as the command line that starts each one. Disposable code.

The hardened variants carry the controls of the launcher's template (templates.py, WP-M1-23):
non-root 10001, read-only root, all capabilities dropped, no new privileges, IPC mode none,
network none, memory and swap limit, process limit, open-files limit, a noexec scratch tmpfs
owned by 10001. Differences from the template, all needed by a training or data-preparation
sandbox and all stated in the report: memory 8 GB instead of 512 MB, 4 CPUs instead of 1, 512
processes instead of 128, open files 4096 instead of 256, scratch 1 GB instead of 256 MB, and two
read-only bind mounts (the Python packages and the data) that a real sandbox does not have.
"""

import os
import pathlib
import subprocess
import uuid

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2] if (HERE.parents[2] / "tests").exists() else HERE.parents[1]
SITE = os.environ.get("S4_SITE", str(HERE.parents[2] / "s4-site"))
DATA = os.environ.get("S4_DATA", str(HERE.parents[2] / "s4-data"))
IMAGE = "python:3.14-slim-trixie"
LABEL = "datalab-spike-s4=1"
CPUS = "0-3"
HOST_PYTHON = "/usr/bin/python3"

CPU_VARIANTS = ["host", "runc-plain", "runc-hard", "runc-seccomp", "runsc-hard", "runc-userns"]
SHM_VARIANTS = ["host", "runc-hard", "runc-hard-shm", "runsc-hard", "runsc-hard-shm"]
GPU_VARIANTS = ["host", "runc-nvidia-plain", "runc-nvidia-hard", "runc-nvidia-seccomp"]


def template(
    runtime: str | None = None,
    *,
    seccomp: bool = False,
    gpu: bool = False,
    network: str = "none",
    memory: str = "8g",
    pids: int = 512,
    scratch: str = "1g",
    nofile: int = 4096,
    cpus: str | None = CPUS,
    work: bool = True,
    name: str | None = None,
    shm: bool = False,
) -> list[str]:
    cmd = ["docker", "run", "--rm", "--label", LABEL, "--name", name or f"s4-{uuid.uuid4().hex[:10]}"]
    if runtime:
        cmd += ["--runtime", runtime]
    if gpu:
        cmd += ["--gpus", "all"]
    cmd += [
        "--user", "10001:10001", "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true", "--ipc", "none", "--network", network,
        "--memory", memory, "--memory-swap", memory, "--pids-limit", str(pids),
        "--ulimit", f"nofile={nofile}:{nofile}",
        "--tmpfs", f"/scratch:rw,noexec,nosuid,nodev,size={scratch},uid=10001,gid=10001,mode=0700",
        "--workdir", "/scratch",
    ]  # fmt: skip
    if shm:  # a bounded, noexec shared-memory tmpfs for DataLoader workers (IPC mode none has none)
        cmd += ["--tmpfs", "/dev/shm:rw,noexec,nosuid,nodev,size=512m,uid=10001,gid=10001,mode=0700"]
    if cpus:
        cmd += ["--cpuset-cpus", cpus]
    if seccomp:
        cmd += ["--security-opt", f"seccomp={HERE / 'hardened-seccomp.json'}"]
    if work:
        cmd += [
            "-v", f"{SITE}:/site:ro", "-v", f"{DATA}:/data:ro",
            "-v", f"{HERE / 'workload.py'}:/work/workload.py:ro",
            "-e", "PYTHONPATH=/site", "-e", "HOME=/scratch", "-e", "PYTHONDONTWRITEBYTECODE=1",
            "-e", "S4_THREADS=4",
        ]  # fmt: skip
    return cmd


def plain(runtime: str | None = None, *, gpu: bool = False) -> list[str]:
    """A container with the engine's defaults: the reference for the cost of the container alone."""
    cmd = ["docker", "run", "--rm", "--label", LABEL, "--name", f"s4-{uuid.uuid4().hex[:10]}"]
    if runtime:
        cmd += ["--runtime", runtime]
    if gpu:
        cmd += ["--gpus", "all"]
    cmd += [
        "--cpuset-cpus", CPUS, "-v", f"{SITE}:/site:ro", "-v", f"{DATA}:/data:ro",
        "-v", f"{HERE / 'workload.py'}:/work/workload.py:ro",
        "-e", "PYTHONPATH=/site", "-e", "HOME=/tmp", "-e", "S4_THREADS=4",
        "-e", "S4_RUNTIME_DIR=/tmp/rt", "--user", "10001:10001",
    ]  # fmt: skip
    return cmd


def command(variant: str, arguments: list[str]) -> list[str]:
    """The full command that runs `workload.py <arguments>` in `variant`."""
    py = ["python", "-I", "/work/workload.py"]
    if variant == "host":
        return [
            "taskset", "-c", CPUS, "env", f"PYTHONPATH={SITE}", "S4_THREADS=4",
            f"S4_RUNTIME_DIR=/tmp/s4-host-rt-{uuid.uuid4().hex[:6]}",
            HOST_PYTHON, str(HERE / "workload.py"), *[DATA if a == "/data" else a for a in arguments],
        ]  # fmt: skip
    # -I ignores PYTHONPATH, so the packages are added through a path file: use -s only.
    py = ["python", "-s", "/work/workload.py"]
    if variant == "runc-plain":
        return [*plain(), IMAGE, *py, *arguments]
    if variant == "runc-nvidia-plain":
        return [*plain("nvidia", gpu=True), IMAGE, *py, *arguments]
    if variant == "runc-hard":
        return [*template(), IMAGE, *py, *arguments]
    if variant == "runc-hard-shm":
        return [*template(shm=True), IMAGE, *py, *arguments]
    if variant == "runsc-hard-shm":
        return [*template("runsc", shm=True), IMAGE, *py, *arguments]
    if variant == "runc-seccomp":
        return [*template(seccomp=True), IMAGE, *py, *arguments]
    if variant == "runsc-hard":
        return [*template("runsc"), IMAGE, *py, *arguments]
    if variant == "runc-nvidia-hard":
        return [*template("nvidia", gpu=True), IMAGE, *py, *arguments]
    if variant == "runc-nvidia-seccomp":
        return [*template("nvidia", gpu=True, seccomp=True), IMAGE, *py, *arguments]
    if variant == "runc-userns":
        return ["python3", str(HERE / "userns.py"), "run", *arguments]
    raise ValueError(variant)


def run(cmd: list[str], timeout: int = 900) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
