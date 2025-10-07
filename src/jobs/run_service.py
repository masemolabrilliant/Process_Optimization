# src/run_service.py
from datetime import datetime
from typing import List, Dict, Any
from models import db, Run, RunAssignment, RunAssignmentTechnician, RunUnscheduledJob, RunUnscheduledReason

def start_run(constraint_set_id: int, optimizer_code: str) -> Run:
    run = Run(constraint_set_id=constraint_set_id, optimizer_code=optimizer_code, started_at=datetime.utcnow())
    db.session.add(run); db.session.commit()
    return run

def _coerce_dt(val):
    if val is None:
        return None
    if isinstance(val, datetime):
        return val
    return datetime.fromisoformat(str(val))

def persist_schedule(run_id: int, schedule: List[Dict[str, Any]]) -> None:
    if not schedule:
        db.session.commit()
        return

    for item in schedule:
        start_dt = _coerce_dt(item.get("scheduled_start_time"))
        end_dt   = _coerce_dt(item.get("scheduled_end_time"))
        dur = item.get("duration_hours")
        if dur is None and start_dt and end_dt:
            dur = (end_dt - start_dt).total_seconds() / 3600.0

        a = RunAssignment(
            run_id=run_id,
            job_id=item["job_id"],
            equipment_id=item["equipment_id"],
            start_ts=start_dt,
            end_ts=end_dt,
            duration_hours=dur,
        )
        db.session.add(a); db.session.flush()  # get a.id

        for tech in (item.get("assigned_technicians") or []):
            db.session.add(RunAssignmentTechnician(assignment_id=a.id, technician_id=str(tech)))

    db.session.commit()

def persist_unscheduled(run_id: int, items: List[Dict[str, Any]]) -> None:
    if not items:
        db.session.commit()
        return

    for it in items:
        u = RunUnscheduledJob(run_id=run_id, job_id=it["job_id"])
        db.session.add(u); db.session.flush()
        for r in (it.get("reason") or []):
            db.session.add(RunUnscheduledReason(unscheduled_id=u.id, reason_text=str(r)))
    db.session.commit()
