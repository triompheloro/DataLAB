# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spike S4: the measurements. Round-robin over the variants, `n` repetitions, one JSON line per
run in results/<experiment>.jsonl. Resumable: an experiment whose file exists is skipped.

    python measure.py gen | info | gpu_train | cpu_train | cpu_prep | cpu_loader | startup | all
"""

import json
import pathlib
import subprocess
import sys
import threading
import time

import variants as v

RESULTS = v.HERE / "results"
SMI = ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,power.draw,clocks.sm",
       "--format=csv,noheader,nounits", "-lms", "250"]  # fmt: skip


class Monitor:
    """GPU utilisation sampled by nvidia-smi on the host every 250 ms while a run lasts."""

    def __enter__(self) -> "Monitor":
        self.process = subprocess.Popen(SMI, stdout=subprocess.PIPE, text=True)
        self.lines: list[str] = []
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()
        return self

    def _read(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self.lines.append(line.strip())

    def __exit__(self, *_: object) -> None:
        self.process.terminate()
        self.thread.join(2)

    def summary(self) -> dict[str, float]:
        rows = [[float(x) for x in line.split(",")] for line in self.lines if line.count(",") == 3]
        busy = [r for r in rows if r[0] > 0]
        if not rows:
            return {}
        return {
            "samples": len(rows),
            "util_mean_all": sum(r[0] for r in rows) / len(rows),
            "util_mean_busy": sum(r[0] for r in busy) / len(busy) if busy else 0.0,
            "util_max": max(r[0] for r in rows),
            "mem_max_mib": max(r[1] for r in rows),
            "power_mean_w": sum(r[2] for r in rows) / len(rows),
            "sm_clock_mean_mhz": sum(r[3] for r in rows) / len(rows),
        }


def one(variant: str, arguments: list[str], *, gpu: bool = False) -> dict[str, object]:
    cmd = v.command(variant, arguments)
    record: dict[str, object] = {"variant": variant, "arguments": arguments}
    monitor = Monitor() if gpu else None
    t0 = time.perf_counter()
    if monitor:
        with monitor:
            time.sleep(0.5)
            t0 = time.perf_counter()
            done = v.run(cmd)
            wall = time.perf_counter() - t0
        record["gpu"] = monitor.summary()
    else:
        done = v.run(cmd)
        wall = time.perf_counter() - t0
    record["wall"] = wall
    record["returncode"] = done.returncode
    lines = done.stdout.strip().splitlines()
    try:
        record["out"] = json.loads(lines[-1])
    except (IndexError, ValueError):
        record["out"] = None
        record["stdout_tail"] = lines[-5:]
    record["stderr_tail"] = done.stderr.strip().splitlines()[-6:]
    for line in done.stderr.splitlines():
        if line.startswith("RUNC_WALL"):
            record["runc_wall"] = float(line.split()[1])
    return record


def experiment(name: str, variant_list: list[str], arguments: list[str], n: int, *, gpu: bool = False) -> None:
    path = RESULTS / f"{name}.jsonl"
    if path.exists():
        print("skip", name)
        return
    RESULTS.mkdir(exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w") as handle:
        for rep in range(n):
            for variant in variant_list:
                record = one(variant, arguments, gpu=gpu)
                record["rep"] = rep
                handle.write(json.dumps(record) + "\n")
                handle.flush()
                print(name, rep, variant, round(float(record["wall"]), 2), record["returncode"], flush=True)
    temporary.rename(path)


def main() -> None:
    what = sys.argv[1]
    if what == "gen":
        subprocess.run(["python3", str(v.HERE / "workload.py"), "gen", v.DATA, "2000000"],
                       env={"PYTHONPATH": v.SITE, "PATH": "/usr/bin:/bin"}, check=True)
    if what in ("info", "all"):
        for variant in ("host", "runc-nvidia-hard"):
            print(variant, one(variant, ["info"]))
    if what in ("gpu_train", "all"):
        experiment("gpu_train", v.GPU_VARIANTS, ["train", "/data" if True else "", "cuda", "2000000", "8"], 5, gpu=True)
    if what in ("cpu_train", "all"):
        experiment("cpu_train", v.CPU_VARIANTS, ["train", "/data", "cpu", "1000000", "12"], 5)
    if what in ("cpu_prep", "all"):
        experiment("cpu_prep", v.CPU_VARIANTS, ["prep", "/data"], 5)
    if what in ("cpu_loader", "all"):
        experiment("cpu_loader_w0", v.CPU_VARIANTS, ["loader", "/data", "500000", "0"], 3)
        experiment("cpu_loader_w2", v.SHM_VARIANTS, ["loader", "/data", "500000", "2"], 3)
    if what in ("startup", "all"):
        experiment("startup_cpu_noop", v.CPU_VARIANTS, ["noop"], 10)
        experiment("startup_gpu_noop", v.GPU_VARIANTS, ["noop"], 10)
        experiment("kernel_cpu", v.CPU_VARIANTS, ["kernel"], 10)
        experiment("kernel_gpu", v.GPU_VARIANTS, ["kernel"], 10)


if __name__ == "__main__":
    main()
