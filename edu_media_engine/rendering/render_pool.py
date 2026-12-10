"""Run a bounded batch of retryable render callbacks."""

from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from .common import write_json
from .render_queue import load_queue, locked


def run_queue(path, jobs, *, workers=1, retries=1, retry_failed=False):
    """Run zero-argument jobs keyed by stable IDs and return persisted state.

    A job may run again after interruption. Its callback should publish its output atomically.
    """
    if workers < 1 or retries < 0:
        raise ValueError("Workers must be positive and retries nonnegative.")
    path = Path(path)
    with locked(path):
        state = load_queue(path, jobs, retry_failed)
        rows = state["jobs"]
        pending = deque(job_id for job_id, row in rows.items() if row["status"] == "pending")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            active = {}
            while pending or active:
                while pending and len(active) < workers:
                    job_id = pending.popleft()
                    row = rows[job_id]
                    row.update(status="running", attempts=row["attempts"] + 1)
                    write_json(path, state)
                    active[pool.submit(jobs[job_id])] = job_id
                completed, _ = wait(active, return_when=FIRST_COMPLETED)
                for future in completed:
                    job_id = active.pop(future)
                    row = rows[job_id]
                    try:
                        future.result()
                    except Exception as exc:
                        row.update(status="failed", error=f"{type(exc).__name__}: {exc}")
                        if row["attempts"] <= retries:
                            row["status"] = "pending"
                            pending.append(job_id)
                    else:
                        row["status"] = "done"
                        row.pop("error", None)
                    write_json(path, state)
        return state
