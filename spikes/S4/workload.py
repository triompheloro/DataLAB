# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spike S4 (WP-S4): the fixed workloads, run unchanged in every variant.

    python workload.py gen   DIR ROWS     write DIR/train.parquet (seed 1, deterministic)
    python workload.py train DIR DEVICE ROWS EPOCHS     MLP training on the table
    python workload.py loader DIR ROWS WORKERS          DataLoader throughput, no model
    python workload.py prep  DIR                        pandas and Polars data preparation
    python workload.py kernel                           ipykernel start to first result
    python workload.py info                             versions

Each prints one JSON object on the last line. Disposable code.
"""

import json
import os
import sys
import time

FEATURES = 32
SEED = 1


def gen(directory: str, rows: int) -> None:
    import numpy as np
    import pyarrow as pa
    import pyarrow.parquet as pq

    rng = np.random.default_rng(SEED)
    x = rng.standard_normal((rows, FEATURES), dtype=np.float32)
    w = rng.standard_normal(FEATURES).astype(np.float32)
    logit = x @ w * 0.4 + np.sin(x[:, 0] * x[:, 1]) + 0.3 * x[:, 2] ** 2 - 0.3
    y = (rng.random(rows) < 1 / (1 + np.exp(-logit))).astype(np.float32)
    columns = {f"f{i}": x[:, i] for i in range(FEATURES)}
    columns["g"] = rng.integers(0, 1000, rows, dtype=np.int32)
    columns["cat"] = np.array([f"c{i:02d}" for i in range(50)])[rng.integers(0, 50, rows)]
    columns["y"] = y
    os.makedirs(directory, exist_ok=True)
    pq.write_table(pa.table(columns), f"{directory}/train.parquet", compression="snappy")
    print(json.dumps({"rows": rows}))


def load_tensors(directory: str, rows: int):  # type: ignore[no-untyped-def]
    import numpy as np
    import pyarrow.parquet as pq
    import torch

    t0 = time.perf_counter()
    table = pq.read_table(
        f"{directory}/train.parquet", columns=[f"f{i}" for i in range(FEATURES)] + ["y"]
    )
    table = table.slice(0, rows)
    x = np.stack([table.column(i).to_numpy() for i in range(FEATURES)], axis=1)
    y = table.column("y").to_numpy()
    seconds = time.perf_counter() - t0
    return torch.from_numpy(x), torch.from_numpy(y), seconds, x.nbytes + y.nbytes


def train(directory: str, device: str, rows: int, epochs: int) -> None:
    import torch

    torch.manual_seed(SEED)
    threads = int(os.environ.get("S4_THREADS", "4"))
    torch.set_num_threads(threads)
    x, y, load_seconds, nbytes = load_tensors(directory, rows)
    hidden = (1024, 1024, 512) if device == "cuda" else (128, 64)
    layers: list[torch.nn.Module] = []
    previous = FEATURES
    for width in hidden:
        layers += [torch.nn.Linear(previous, width), torch.nn.ReLU()]
        previous = width
    layers.append(torch.nn.Linear(previous, 1))
    model = torch.nn.Sequential(*layers).to(device)
    optimiser = torch.optim.Adam(model.parameters(), lr=1e-3)
    loss_function = torch.nn.BCEWithLogitsLoss()
    batch = 16384 if device == "cuda" else 4096
    # Move once, as a data-loading step that is not part of the timed loop's batches.
    t_copy = time.perf_counter()
    x, y = x.to(device), y.to(device)
    if device == "cuda":
        torch.cuda.synchronize()
    copy_seconds = time.perf_counter() - t_copy
    generator = torch.Generator(device=device).manual_seed(SEED)
    # Warm-up: one step, not counted (CUDA context, kernel selection).
    optimiser.zero_grad()
    loss_function(model(x[:batch]), y[:batch, None]).backward()
    if device == "cuda":
        torch.cuda.synchronize()
    t0 = time.perf_counter()
    final = 0.0
    for _ in range(epochs):
        order = torch.randperm(rows, device=device, generator=generator)
        total = torch.zeros((), device=device)
        for start in range(0, rows, batch):
            index = order[start : start + batch]
            optimiser.zero_grad(set_to_none=True)
            loss = loss_function(model(x[index]), y[index, None])
            loss.backward()
            optimiser.step()
            total += loss.detach() * len(index)
        final = float(total / rows)
    if device == "cuda":
        torch.cuda.synchronize()
    seconds = time.perf_counter() - t0
    print(
        json.dumps(
            {
                "device": device,
                "rows": rows,
                "epochs": epochs,
                "train_seconds": seconds,
                "rows_per_second": rows * epochs / seconds,
                "final_loss": final,
                "load_seconds": load_seconds,
                "load_mb_per_second": nbytes / 1e6 / load_seconds,
                "copy_to_device_seconds": copy_seconds,
                "threads": threads,
            }
        )
    )


def loader(directory: str, rows: int, workers: int) -> None:
    import torch
    from torch.utils.data import DataLoader, TensorDataset

    torch.set_num_threads(1)
    x, y, _, _ = load_tensors(directory, rows)
    data = DataLoader(
        TensorDataset(x, y), batch_size=4096, num_workers=workers, shuffle=False
    )
    t0 = time.perf_counter()
    seen = 0
    for features, _ in data:
        seen += len(features)
    seconds = time.perf_counter() - t0
    print(json.dumps({"workers": workers, "rows": seen, "seconds": seconds,
                      "rows_per_second": seen / seconds}))


def timed(label: str, action, out: dict) -> None:  # type: ignore[no-untyped-def]
    t0 = time.perf_counter()
    result = action()
    out[label] = time.perf_counter() - t0
    out[label + "_check"] = result


def prep(directory: str) -> None:
    import pandas as pd
    import polars as pl

    path = f"{directory}/train.parquet"
    out: dict[str, object] = {}
    # pandas
    t0 = time.perf_counter()
    df = pd.read_parquet(path)
    out["pandas_read"] = time.perf_counter() - t0
    timed("pandas_groupby", lambda: float(df.groupby("g")["f0"].agg(["mean", "std"]).sum().sum()), out)
    timed("pandas_groupby_cat", lambda: float(df.groupby("cat")[["f1", "f2", "y"]].sum().sum().sum()), out)

    def pandas_derive() -> float:
        d = df[df["f3"] > 0].copy()
        d["z"] = d["f4"] * d["f5"] + d["f6"].abs()
        return float(d["z"].sum())

    timed("pandas_filter_derive", pandas_derive, out)
    timed("pandas_sort", lambda: float(df.sort_values(["g", "f7"]).iloc[0]["f7"]), out)

    def pandas_join() -> float:
        dim = pd.DataFrame({"g": range(1000), "w": [i % 7 for i in range(1000)]})
        return float(df.merge(dim, on="g")["w"].sum())

    timed("pandas_join", pandas_join, out)
    del df
    # Polars
    t0 = time.perf_counter()
    lf = pl.read_parquet(path)
    out["polars_read"] = time.perf_counter() - t0
    timed("polars_groupby", lambda: float(lf.group_by("g").agg(pl.col("f0").mean().alias("m"), pl.col("f0").std().alias("s")).select(pl.sum_horizontal(pl.col("m").sum(), pl.col("s").sum())).item()), out)
    timed("polars_groupby_cat", lambda: float(lf.group_by("cat").agg(pl.col("f1", "f2", "y").sum()).select(pl.sum_horizontal(pl.all().exclude("cat").sum())).item()), out)
    timed("polars_filter_derive", lambda: float(lf.filter(pl.col("f3") > 0).select((pl.col("f4") * pl.col("f5") + pl.col("f6").abs()).sum()).item()), out)
    timed("polars_sort", lambda: float(lf.sort(["g", "f7"])["f7"][0]), out)

    def polars_join() -> float:
        dim = pl.DataFrame({"g": list(range(1000)), "w": [i % 7 for i in range(1000)]}).with_columns(pl.col("g").cast(pl.Int32))
        return float(lf.join(dim, on="g")["w"].sum())

    timed("polars_join", polars_join, out)
    print(json.dumps(out))


def kernel() -> None:
    # Start ipykernel as the notebook agent would: a child process, the Jupyter protocol on
    # unix-domain sockets or loopback, one cell executed. Times are measured inside.
    from jupyter_client.manager import KernelManager

    home = os.environ.get("S4_RUNTIME_DIR", "/scratch/rt")
    os.makedirs(home, exist_ok=True)
    os.environ["JUPYTER_RUNTIME_DIR"] = home
    os.environ["IPYTHONDIR"] = home + "/ipy"
    transport = os.environ.get("S4_TRANSPORT", "tcp")
    t0 = time.perf_counter()
    manager = KernelManager(kernel_name="python3", transport=transport)
    manager.kernel_cmd = [sys.executable, "-m", "ipykernel_launcher", "-f", "{connection_file}"]
    manager.start_kernel()
    client = manager.client()
    client.start_channels()
    client.wait_for_ready(timeout=60)
    ready = time.perf_counter() - t0
    t1 = time.perf_counter()
    message = client.execute("print(1+1)", reply=True, timeout=60)
    first = time.perf_counter() - t1
    ok = message["content"]["status"] == "ok"
    t2 = time.perf_counter()
    message = client.execute("import numpy, pandas", reply=True, timeout=60)
    imports = time.perf_counter() - t2
    client.stop_channels()
    manager.shutdown_kernel(now=True)
    print(json.dumps({"kernel_ready": ready, "first_cell": first, "import_numpy_pandas": imports,
                      "ok": ok and message["content"]["status"] == "ok", "transport": transport}))


def info() -> None:
    import importlib.metadata as m

    out: dict[str, object] = {"python": sys.version.split()[0]}
    for name in ("torch", "numpy", "pandas", "polars", "pyarrow", "ipykernel", "jupyter_client"):
        out[name] = m.version(name)
    try:
        import torch

        out["cuda_available"] = torch.cuda.is_available()
        out["torch_cuda"] = torch.version.cuda
        out["cudnn"] = torch.backends.cudnn.version()
        if torch.cuda.is_available():
            out["gpu"] = torch.cuda.get_device_name(0)
            out["capability"] = list(torch.cuda.get_device_capability(0))
    except Exception as error:  # noqa: BLE001
        out["torch_error"] = repr(error)
    print(json.dumps(out))


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "gen":
        gen(sys.argv[2], int(sys.argv[3]))
    elif command == "train":
        train(sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]))
    elif command == "loader":
        loader(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
    elif command == "prep":
        prep(sys.argv[2])
    elif command == "kernel":
        kernel()
    elif command == "info":
        info()
    elif command == "noop":
        print(json.dumps({"noop": True}))
