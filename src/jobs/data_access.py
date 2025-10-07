# src/data_access.py
from __future__ import annotations
from typing import Dict, Any, List
from datetime import datetime

from models import (
    db,
    Job, JobSkill, JobTool, JobMaterial, JobPrecedence,
    Technician, TechnicianSkill, TechnicianAvailability,
    Equipment, Tool, Material
)

def _timefmt(t) -> str:
    return t.strftime("%H:%M")

def _iso_datetime(date_str: str, hhmm: str) -> str:
    # "2025-09-07" + "08:00" -> "2025-09-07T08:00:00"
    hh, mm = (hhmm or "00:00").split(":")
    return f"{date_str}T{int(hh):02d}:{int(mm):02d}:00"

def load_data(constraints: Dict[str, Any]) -> Dict[str, Any]:
    # horizon + working window from form
    t_start_date = (constraints.get("t_start") or "2025-07-01")
    t_end_date   = (constraints.get("t_end")   or "2025-07-07")
    wd_start     = (constraints.get("workday_start") or "08:00")
    wd_end       = (constraints.get("workday_end")   or "17:00")

    out: Dict[str, Any] = {
        "t_start": _iso_datetime(t_start_date, wd_start),
        "t_end":   _iso_datetime(t_end_date,   wd_end),
        "workday_start": wd_start,
        "workday_end":   wd_end,
    }

    # ----- Jobs (only PENDING) + their relations -----
    jobs = Job.query.filter(Job.status == "PENDING").all()
    job_ids = [j.job_id for j in jobs]

    skills_by_job: Dict[str, List[str]] = {jid: [] for jid in job_ids}
    for rel in JobSkill.query.all():
        skills_by_job.setdefault(rel.job_id, []).append(rel.skill)

    tools_by_job: Dict[str, List[Dict[str, Any]]] = {jid: [] for jid in job_ids}
    for rel in JobTool.query.all():
        tools_by_job.setdefault(rel.job_id, []).append(
            {"tool_id": rel.tool_id, "quantity": int(rel.quantity or 0)}
        )

    mats_by_job: Dict[str, List[Dict[str, Any]]] = {jid: [] for jid in job_ids}
    for rel in JobMaterial.query.all():
        mats_by_job.setdefault(rel.job_id, []).append(
            {"material_id": rel.material_id, "quantity": int(rel.quantity or 0)}
        )

    prec_by_job: Dict[str, List[str]] = {jid: [] for jid in job_ids}
    for rel in JobPrecedence.query.all():
        prec_by_job.setdefault(rel.job_id, []).append(rel.precedes_job_id)

    out["jobs"] = [
        {
            "job_id": j.job_id,
            "description": j.description,
            "duration": int(j.duration),
            "equipment_id": j.equipment_id,
            "status": j.status,
            "required_skills": skills_by_job.get(j.job_id, []),
            "required_tools": tools_by_job.get(j.job_id, []),
            "required_materials": mats_by_job.get(j.job_id, []),
            "precedence": prec_by_job.get(j.job_id, []),
        }
        for j in jobs
    ]

    # ----- Technicians + SKILLS + AVAILABILITY -----
    skills_by_tech: Dict[str, List[str]] = {}
    for rel in TechnicianSkill.query.all():
        skills_by_tech.setdefault(rel.tech_id, []).append(rel.skill)

    avail_by_tech: Dict[str, List[Dict[str, Any]]] = {}
    for av in TechnicianAvailability.query.all():
        avail_by_tech.setdefault(av.technician_id, []).append(
            {"weekday": int(av.weekday), "start_time": _timefmt(av.start_time), "end_time": _timefmt(av.end_time)}
        )

    techs = Technician.query.all()
    out["technicians"] = [
        {
            "tech_id": t.tech_id,
            "name": t.name,
            "skills": skills_by_tech.get(t.tech_id, []),
            "availability": avail_by_tech.get(t.tech_id, []),
        }
        for t in techs
    ]

    # ----- Equipment / Tools / Materials -----
    out["equipment"] = [{"equipment_id": e.equipment_id} for e in Equipment.query.all()]
    out["tools"] = [{"tool_id": x.tool_id, "quantity": int(x.quantity or 0)} for x in Tool.query.all()]
    out["materials"] = [{"material_id": x.material_id, "quantity": int(x.quantity or 0)} for x in Material.query.all()]

    return out
