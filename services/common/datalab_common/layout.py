# SPDX-License-Identifier: AGPL-3.0-or-later
"""Storage keys of data-model.md, "File storage layout". Every key is built here."""

from datalab_common.storage import check_key


def _key(*segments: object) -> str:
    key = "/".join(str(segment) for segment in segments)
    check_key(key)
    return key


def extract_part(dataset_id: object, version_number: int, part: int) -> str:
    return _key("extracts", dataset_id, version_number, f"part-{part}.parquet")


def extract_version(dataset_id: object, version_number: int) -> str:
    """Prefix of every part of one extract version (for listing and retention)."""
    key = f"extracts/{dataset_id}/{version_number}"
    check_key(key, prefix=True)
    return key


def upload_original(workspace_id: object, upload_id: object) -> str:
    return _key("uploads", workspace_id, upload_id, "original")


def upload_parsed(workspace_id: object, upload_id: object) -> str:
    return _key("uploads", workspace_id, upload_id, "parsed.parquet")


def upload_part(workspace_id: object, upload_id: object, number: int) -> str:
    """A part of an upload being received; the parts are joined into `original` and removed."""
    return _key("uploads", workspace_id, upload_id, f"part-{number}")


def upload_run(workspace_id: object, upload_id: object, role: str, sandbox_id: str) -> str:
    """The folder one parser sandbox reads (`in`: the raw file) or writes (`out`: the Parquet file
    and the report). It lives for the parse and is removed after it."""
    if role not in ("in", "out"):
        raise ValueError("a parse folder is `in` or `out`")
    key = f"uploads/{workspace_id}/{upload_id}/{role}-{sandbox_id}"
    check_key(key, prefix=True)
    return key


def code_run(workspace_id: object, recipe_id: object, role: str, sandbox_id: str) -> str:
    """The folder one Python step's sandbox reads (`in`: the input, the code, the parameters) or
    writes (`out`: the dataframe it returns and the report). It lives for the run."""
    if role not in ("in", "out"):
        raise ValueError("a code step folder is `in` or `out`")
    key = f"code/{workspace_id}/{recipe_id}/{role}-{sandbox_id}"
    check_key(key, prefix=True)
    return key


def model_file(run_id: object, name: str) -> str:
    return _key("models", run_id, "model", name)


def checkpoint_file(run_id: object, epoch: int, name: str) -> str:
    return _key("models", run_id, "checkpoints", epoch, name)


def artifact(run_id: object, name: str) -> str:
    return _key("artifacts", run_id, name)


def notebook_output(notebook_id: object, output_id: object) -> str:
    return _key("outputs", notebook_id, output_id)


def export_file(job_id: object, name: str) -> str:
    return _key("exports", job_id, name)


def job_log(job_id: object) -> str:
    return _key("logs", f"{job_id}.log")


def cached_result(digest: str) -> str:
    return _key("cache", "results", f"{digest}.arrow")
