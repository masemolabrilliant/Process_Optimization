# src/routes/run_service.py
from typing import List, Dict, Any
from datetime import datetime
from models import (
    db,
    RouteRun,
    RouteAssignment,
    RouteAssignmentLeg,
    RouteUnscheduledCargo,
    RouteUnscheduledReason,
)

def start_run(constraint_set_id: int, optimizer_code: str, corridor_code: str | None = None) -> RouteRun:
    # Normalize: empty string -> None (NULL acceptable for FK)
    if corridor_code is not None and str(corridor_code).strip() == "":
        corridor_code = None

    run = RouteRun(
        constraint_set_id=constraint_set_id,
        optimizer_code=optimizer_code,
        corridor_code=corridor_code,
        started_at=datetime.utcnow(),
    )
    db.session.add(run)
    db.session.commit()
    return run


def persist_schedule(run_id: int, schedule: List[Dict[str, Any]]) -> None:
    """
    Persist scheduled assignments and their legs.
    Expected schedule item shape (keys used here):
      {
        "cargo_id": "...",
        "loco_id": "...",
        "depart_ts": "...",    # optional
        "arrive_ts": "...",    # optional
        "total_distance_km": 123.4,  # optional
        "travel_time_hours":  5.67,  # optional
        "legs": [
          {"segment_id":"SEGM0001","from_node":"NODE0001","to_node":"NODE0002",
           "depart_ts":"...","arrive_ts":"...","distance_km": 90.0},
          ...
        ]
      }
    """
    if not schedule:
        return

    for row in schedule:
        a = RouteAssignment(
            route_run_id=run_id,
            cargo_id=row.get("cargo_id"),
            loco_id=row.get("loco_id"),
            depart_ts=row.get("depart_ts"),
            arrive_ts=row.get("arrive_ts"),
            total_distance_km=row.get("total_distance_km"),
            travel_time_hours=row.get("travel_time_hours"),
        )
        db.session.add(a)
        db.session.flush()  # get a.id

        legs = row.get("legs") or []
        for idx, leg in enumerate(legs):
            db.session.add(RouteAssignmentLeg(
                assignment_id=a.id,
                segment_id=leg.get("segment_id"),
                from_node=leg.get("from_node"),
                to_node=leg.get("to_node"),
                depart_ts=leg.get("depart_ts"),
                arrive_ts=leg.get("arrive_ts"),
                distance_km=leg.get("distance_km"),
                leg_index=idx,
            ))

    db.session.commit()

def persist_unscheduled(run_id: int, unscheduled: List[Dict[str, Any]]) -> None:
    """
    Persist unscheduled cargo rows and their reasons.
    Expected unscheduled item shape:
      { "cargo_id": "...", "reasons": ["reason 1", "reason 2", ...] }
    """
    if not unscheduled:
        return

    for row in unscheduled:
        u = RouteUnscheduledCargo(route_run_id=run_id, cargo_id=row.get("cargo_id"))
        db.session.add(u)
        db.session.flush()  # get u.id

        for reason in (row.get("reasons") or []):
            db.session.add(RouteUnscheduledReason(
                unscheduled_id=u.id,
                reason=str(reason)
            ))

    db.session.commit()
