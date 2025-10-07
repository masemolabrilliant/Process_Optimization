# src/runner.py
from __future__ import annotations
import time, importlib
from datetime import datetime
from typing import Dict, Any, List
from flask import current_app as app

from models import db, ConstraintSet, Run, RunAssignment, RunUnscheduledJob
from src.registry import REGISTRY

# --- jobs adapters (existing)
from src.jobs.data_access import load_data as load_jobs_data
from src.jobs.run_service import (
    start_run as start_jobs_run,
    persist_schedule as persist_jobs_schedule,
    persist_unscheduled as persist_jobs_unscheduled,
)

# --- NEW: route adapters
from src.routes.data_access import load_data as load_route_data
from src.routes.run_service import (
    start_run as start_route_run,
    persist_schedule as persist_route_schedule,
    persist_unscheduled as persist_route_unscheduled,
)

# src/runner.py
from datetime import date, time as dtime

def _make_constraint_set(domain: str, constraints: dict) -> ConstraintSet:
    cs = ConstraintSet(
        name=f"{domain}-form",
        tz=getattr(app.config, "TIMEZONE", "Africa/Johannesburg"),
        daily_window_start=dtime.fromisoformat(constraints.get("workday_start") or "08:00"),
        daily_window_end=dtime.fromisoformat(constraints.get("workday_end") or "17:00"),
        horizon_start=date.fromisoformat(constraints.get("t_start") or date.today().isoformat()),
        horizon_end=date.fromisoformat(constraints.get("t_end") or date.today().isoformat()),
    )
    db.session.add(cs); db.session.commit()
    return cs


def _load_data(domain: str, constraints: Dict[str, Any]) -> Dict[str, Any]:
    if domain == "jobs":
        return load_jobs_data(constraints)
    if domain in ("route", "routes"):
        return load_route_data(constraints)
    # fallback
    return {"horizon": {"start": constraints.get("t_start"), "end": constraints.get("t_end")}}

def _persist(domain: str, run_id: int, schedule, unscheduled) -> None:
    if domain == "jobs":
        persist_jobs_schedule(run_id, schedule)
        persist_jobs_unscheduled(run_id, unscheduled)
        return
    if domain in ("route", "routes"):
        # route-specific persistence (stub for now; will switch to route tables)
        persist_route_schedule(run_id, schedule)
        persist_route_unscheduled(run_id, unscheduled)
        return
    db.session.commit()

def _call_solver(module_path: str, func_name: str, data: Dict[str, Any], constraints: Dict[str, Any]):
    mod = importlib.import_module(module_path)
    fn = getattr(mod, func_name, None) or getattr(mod, "run_optimizer", None)
    if fn is None:
        raise RuntimeError(f"{module_path} has no {func_name}()/run_optimizer()")
    return fn(data, constraints)

def run_all(domain: str, constraints: Dict[str, Any]) -> List[Dict[str, Any]]:
    cs = _make_constraint_set(domain, constraints)
    results = []

    for code, module_path, func_name in REGISTRY.get(domain, []):
        t0 = time.perf_counter()

        # domain-aware start_run
        if domain == "jobs":
            run = start_jobs_run(cs.id, code)
        elif domain in ("route", "routes"):
            corridor_for_run = constraints.get("corridor_code") or None
            run = start_route_run(cs.id, code, corridor_code=corridor_for_run)

        else:
            run = Run(constraint_set_id=cs.id, optimizer_code=code, started_at=datetime.utcnow())
            db.session.add(run); db.session.commit()

        data = _load_data(domain, constraints)
        schedule, unscheduled = _call_solver(module_path, func_name, data, constraints)
        _persist(domain, run.id, schedule, unscheduled)

        run.finished_at = datetime.utcnow()
        run.solve_time_seconds = time.perf_counter() - t0
        run.objective_json = {"domain": domain, "scheduled": len(schedule), "unscheduled": len(unscheduled)}
        db.session.commit()

        # For route (no route tables yet), counts fallback to lengths
        if domain == "jobs":
            ass_ct = RunAssignment.query.filter_by(run_id=run.id).count()
            uns_ct = RunUnscheduledJob.query.filter_by(run_id=run.id).count()
        else:
            ass_ct = len(schedule)
            uns_ct = len(unscheduled)

        results.append({
            "algorithm": code,
            "run_id": run.id,
            "runtime_sec": run.solve_time_seconds,
            "scheduled": int(ass_ct),
            "unscheduled": int(uns_ct),
        })

    return results
