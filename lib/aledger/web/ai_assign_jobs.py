"""web.ai_assign_jobs — cancellable Ask AI auto-assign jobs.

Multi-select Ask AI determines each selected entry
individually (services.ai_assign), which can take one model
call per entry. Running that inside one HTTP request gives
the browser no progress and no cancel. A job runs the same
service on a worker thread: progress (done/total) is polled,
cancel sets a flag the service checks before each entry and
again before its single commit — cancelling therefore
writes nothing, and a finished batch is still one commit /
one Undo. Jobs are in-memory only (no descriptions stored:
only counts, indexes, and the service result), bound to the
organization + user that started them, and pruned by age.
"""
from __future__ import annotations

import threading
import time
import uuid

__all__ = ["start_job", "job_status", "cancel_job",
           "clear_jobs", "handle_job"]

_LOCK = threading.Lock()
_JOBS: dict[str, dict] = {}
_TTL = 600          # seconds a finished job stays pollable
_MAX_JOBS = 32


def _prune(now: float) -> None:
    stale = [jid for jid, job in _JOBS.items()
             if job["finished_at"] is not None
             and now - job["finished_at"] > _TTL]
    for jid in stale:
        del _JOBS[jid]
    while len(_JOBS) >= _MAX_JOBS:
        finished = [jid for jid, job in _JOBS.items()
                    if job["finished_at"] is not None]
        if not finished:
            break
        del _JOBS[finished[0]]


def _public(job: dict) -> dict:
    out = {"job_id": job["id"], "status": job["status"],
           "completed": job["completed"],
           "total": job["total"],
           "ai_events": list(job.get("ai_events") or []),
           "organization": job["organization"]}
    if job["status"] in ("done", "cancelled") \
            and job["result"] is not None:
        out["result"] = job["result"]
    if job["status"] == "error" and job["error"]:
        out["error"] = job["error"]
    return out


def start_job(organization: str, user: str, indexes,
              *, client=None, cache=None) -> dict:
    """Start a worker; returns the public job view (202)."""
    from ..services.ai_assign import ai_auto_assign

    job = {"id": uuid.uuid4().hex, "organization": organization,
           "user": user, "status": "running", "completed": 0,
           "total": len(indexes), "result": None, "error": None,
           "ai_events": [],
           "finished_at": None,
           "cancel": threading.Event()}
    with _LOCK:
        _prune(time.time())
        _JOBS[job["id"]] = job

    def progress(done, total, _index):
        with _LOCK:
            job["completed"] = max(job["completed"],
                                   min(done, total))
            job["total"] = total

    def run():
        try:
            def on_event(event):
                with _LOCK:
                    job["ai_events"].append(event)
            result = ai_auto_assign(
                organization, list(indexes), client=client,
                cache=cache, progress=progress,
                cancelled=job["cancel"].is_set,
                on_event=on_event)
            with _LOCK:
                job["result"] = result
                job["completed"] = job["total"] \
                    if not result.get("cancelled") \
                    else job["completed"]
                job["status"] = "cancelled" \
                    if result.get("cancelled") else "done"
        except Exception as exc:  # coded errors only surface
            code = getattr(exc, "code", "ai-error")
            message = getattr(exc, "message", None) \
                or "AI auto-assign failed"
            with _LOCK:
                job["status"] = "error"
                job["error"] = {
                    "code": code, "message": message,
                    "hint": getattr(exc, "hint", "")}
        finally:
            with _LOCK:
                job["finished_at"] = time.time()

    thread = threading.Thread(target=run, daemon=True,
                              name="aledger-ai-assign")
    thread.start()
    return _public(job)


def _find(job_id: str, organization: str, user: str):
    with _LOCK:
        _prune(time.time())
        job = _JOBS.get(job_id)
        if job is None or job["organization"] != organization \
                or job["user"] != user:
            return None
        return job


def job_status(job_id: str, organization: str,
               user: str) -> dict | None:
    job = _find(job_id, organization, user)
    return _public(job) if job else None


def cancel_job(job_id: str, organization: str,
               user: str) -> dict | None:
    """Request cancellation. A job already done stays done
    (its single commit already landed); a running job ends
    cancelled with nothing written."""
    job = _find(job_id, organization, user)
    if job is None:
        return None
    with _LOCK:
        if job["status"] == "running":
            job["cancel"].set()
            job["status"] = "cancelling"
    return _public(job)


def clear_jobs() -> None:
    with _LOCK:
        _JOBS.clear()


def handle_job(handler, parsed, org_from, match) -> bool:
    """Poll / cancel an Ask AI job. Same token + write ACL as
    starting one; the job is bound to its org + user."""
    from ..core.logging import redact
    from urllib.parse import parse_qs
    job_id, cancel = match.group(1), bool(match.group(2))
    want = "POST" if cancel else "GET"
    if getattr(handler, "command", "") != want:
        handler._json(405, {"error": "method not allowed"})
        return True
    if not handler._check_token():
        return True
    data = {}
    if cancel:
        data, err = handler._read_json()
        if err:
            handler._json(400, {"error": err})
            return True
    qs = parse_qs(parsed.query)
    organization = org_from(qs, handler.headers, data)
    user = handler.headers.get("X-User", "local")
    try:
        handler._require(user, organization, "write")
    except PermissionError as exc:
        handler._json(403, {"error": redact(str(exc))})
        return True
    view = (cancel_job if cancel else job_status)(
        job_id, organization, user)
    if view is None:
        handler._json(404, {"error": "no such AI job",
                            "code": "not-found"})
        return True
    if view["status"] in ("done", "cancelled"):
        from ..entry import logic as _logic
        view = {**view,
                "history": _logic.history_state(organization)}
    handler._json(200, view)
    return True


