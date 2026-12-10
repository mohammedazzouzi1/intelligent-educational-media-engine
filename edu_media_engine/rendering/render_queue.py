"""Persist one batch of render jobs and guard its coordinator with an OS lock."""

from contextlib import contextmanager
import os
from pathlib import Path

from .common import assert_regular_path, read_json, write_json


@contextmanager
def locked(path):
    path = assert_regular_path(Path(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    lockfile = assert_regular_path(path.with_name(path.name + ".lock"))
    with lockfile.open("a+b") as handle:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("The render queue is already active.") from exc
        else:
            import fcntl
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("The render queue is already active.") from exc
        # Closing the handle releases the lock, including after process interruption.
        yield


def load_queue(path, job_ids, retry_failed=False):
    """Load state under the coordinator lock and recover interrupted attempts."""
    if path.is_file():
        state = read_json(path)
        if state["version"] != 1 or tuple(state["jobs"]) != tuple(job_ids):
            raise ValueError("Queue file belongs to a different batch.")
    else:
        state = {"version": 1, "jobs": {
            job_id: {"status": "pending", "attempts": 0} for job_id in job_ids
        }}
    for row in state["jobs"].values():
        if row["status"] == "running":
            row.update(status="pending", attempts=max(0, row["attempts"] - 1))
        if retry_failed and row["status"] == "failed":
            row.update(status="pending", attempts=0)
    write_json(path, state)
    return state
