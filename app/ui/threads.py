"""
Background jobs that outlive their owner.

Owner's debug log, 2026-12-04 (USB on a new PC, model loading for ~50 s from the
stick): "QThread: Destroyed while thread '' is still running", then exit code
-1073740791 — Qt ends the whole app when a QThread object is thrown away while
its thread still runs. That happens when the window replaces a job that's still
going (a new question while the last one is still waiting on the model, a
stopped reply, a book closed while a page is being drawn).

keep_alive(job): hold on to it here until it finishes by itself, then let go.
"""

_kept = set()


def keep_alive(job) -> None:
    """Step 1: a job that's finished (or None) needs nothing. Step 2: a running
    one is kept until its finished signal says it's done."""
    try:
        if job is None or not job.isRunning():
            return
    except RuntimeError:                       # its Qt side is already gone
        return
    if job in _kept:
        return
    _kept.add(job)
    job.finished.connect(lambda j=job: _kept.discard(j))


def still_running() -> int:
    return sum(1 for j in list(_kept) if _safe_running(j))


def _safe_running(job) -> bool:
    try:
        return job.isRunning()
    except RuntimeError:
        return False
