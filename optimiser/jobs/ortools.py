# optimiser/ortools.py
# OR-Tools CP-SAT scheduler (no split across days)
# Exposes: run(data, constraints) -> (schedule, unscheduled)
#   - schedule: list of dicts with datetime objects (DB-friendly)
#   - unscheduled: list of dicts with reasons

import datetime
from datetime import timedelta
from typing import Any, List, Dict, Tuple, DefaultDict
from collections import defaultdict

from ortools.sat.python import cp_model

# -------------------------------
# Working hours (overridden by constraints in run())
# -------------------------------
WORKDAY_START = datetime.time(8, 0)
WORKDAY_END   = datetime.time(17, 0)
WORKDAYS = {0, 1, 2, 3, 4}  # Mon–Fri


# -------------------------------
# Helpers
# -------------------------------
def _parse_hhmm(val: str) -> datetime.time:
    # Accept "8:00", "08:00", or ISO-like
    try:
        return datetime.time.fromisoformat(val)
    except Exception:
        hh, mm = val.split(':')
        return datetime.time(int(hh), int(mm))

def _dt_to_min(dt: datetime.datetime, t0: datetime.datetime) -> int:
    return int((dt - t0).total_seconds() // 60)

def _min_to_dt(minutes: int, t0: datetime.datetime) -> datetime.datetime:
    return t0 + timedelta(minutes=minutes)

def _generate_working_windows(t_start: datetime.datetime, t_end: datetime.datetime) -> List[Tuple[int, int]]:
    """[(start_min, end_min), ...] for global working hours & days, clipped to [t_start, t_end]."""
    current = t_start
    windows: List[Tuple[int, int]] = []
    while current < t_end:
        if current.weekday() in WORKDAYS:
            day_start = datetime.datetime.combine(current.date(), WORKDAY_START)
            day_end   = datetime.datetime.combine(current.date(), WORKDAY_END)
            if day_start < t_start:
                day_start = t_start
            if day_end > t_end:
                day_end = t_end
            if day_start < day_end:
                windows.append((_dt_to_min(day_start, t_start), _dt_to_min(day_end, t_start)))
        current += timedelta(days=1)
    return windows

def _build_technician_windows(
    technicians: List[Dict[str, Any]],
    t_start: datetime.datetime,
    t_end: datetime.datetime,
) -> Dict[str, List[Tuple[int, int]]]:
    """Expand weekly availability into concrete minute windows over the horizon.
       If missing, fall back to global working windows."""
    # Pre-build global windows by date for fallback
    global_by_date: Dict[datetime.date, Tuple[int, int]] = {}
    curr = t_start
    while curr < t_end:
        if curr.weekday() in WORKDAYS:
            ds = datetime.datetime.combine(curr.date(), WORKDAY_START)
            de = datetime.datetime.combine(curr.date(), WORKDAY_END)
            if ds < t_start:
                ds = t_start
            if de > t_end:
                de = t_end
            if ds < de:
                global_by_date[curr.date()] = (_dt_to_min(ds, t_start), _dt_to_min(de, t_start))
        curr += timedelta(days=1)

    tech_windows: Dict[str, List[Tuple[int, int]]] = defaultdict(list)

    for tech in technicians:
        t_id = tech.get('tech_id')
        av = tech.get('availability')
        if not av:
            tech_windows[t_id] = list(global_by_date.values())
            continue

        # weekday -> [(start, end), ...]
        weekday_slots: DefaultDict[int, List[Tuple[datetime.time, datetime.time]]] = defaultdict(list)
        for row in av:
            try:
                wd = int(row.get('weekday'))
                s  = _parse_hhmm(str(row.get('start_time')))
                e  = _parse_hhmm(str(row.get('end_time')))
                if 0 <= wd <= 6 and s < e:
                    weekday_slots[wd].append((s, e))
            except Exception:
                continue

        # expand across dates in horizon
        d = t_start
        while d < t_end:
            if d.weekday() in weekday_slots:
                for (s,e) in weekday_slots[d.weekday()]:
                    ws = datetime.datetime.combine(d.date(), s)
                    we = datetime.datetime.combine(d.date(), e)
                    if ws < t_start:
                        ws = t_start
                    if we > t_end:
                        we = t_end
                    if ws < we:
                        tech_windows[t_id].append((_dt_to_min(ws, t_start), _dt_to_min(we, t_start)))
            d += timedelta(days=1)

        if not tech_windows[t_id]:
            tech_windows[t_id] = list(global_by_date.values())

    return tech_windows


# -------------------------------
# Public entry: called by app.py
# -------------------------------
def run(data: Dict[str, Any], constraints: Dict[str, Any]):
    """
    Input:
      data: dict from your DB loader (jobs, technicians, equipment, tools, materials, t_start, t_end)
      constraints: dict from the form (workday_start, workday_end, ...)

    Returns:
      (schedule, unscheduled)
      - schedule: [{"job_id", "equipment_id", "scheduled_start_time": datetime, "scheduled_end_time": datetime,
                    "duration_hours": float, "assigned_technicians": [tech_ids]}]
      - unscheduled: [{"job_id", "reason": [str, ...]}, ...]
    """
    global WORKDAY_START, WORKDAY_END
    if constraints.get('workday_start'):
        WORKDAY_START = _parse_hhmm(constraints['workday_start'])
    if constraints.get('workday_end'):
        WORKDAY_END   = _parse_hhmm(constraints['workday_end'])

    # Horizon
    t_start = datetime.datetime.fromisoformat(data.get('t_start', '2025-07-01T08:00:00'))
    t_end   = datetime.datetime.fromisoformat(data.get('t_end',   '2025-07-07T18:00:00'))
    total_minutes = int((t_end - t_start).total_seconds() // 60)
    daily_hours = (
        datetime.datetime.combine(datetime.date(2000, 1, 1), WORKDAY_END)
        - datetime.datetime.combine(datetime.date(2000, 1, 1), WORKDAY_START)
    ).total_seconds() / 3600.0

    jobs_data        = data.get('jobs', [])
    technicians_data = data.get('technicians', [])
    tools_data       = data.get('tools', [])
    materials_data   = data.get('materials', [])
    equipment_data   = data.get('equipment', [])

    # Build global windows and per-tech windows
    working_windows = _generate_working_windows(t_start, t_end)
    tech_windows    = _build_technician_windows(technicians_data, t_start, t_end)

    # -----------------------
    # PRECHECKS → unscheduled + feasible
    # -----------------------
    tool_caps = {t["tool_id"]: int(t.get("quantity", 0)) for t in tools_data}
    material_caps = {m["material_id"]: int(m.get("quantity", 0)) for m in materials_data}

    # skill index
    skill_to_techs: DefaultDict[str, List[str]] = defaultdict(list)
    for tech in technicians_data:
        tid = tech.get('tech_id')
        for s in tech.get('skills', []):
            skill_to_techs[str(s)].append(tid)

    unscheduled: List[Dict[str, Any]] = []
    feasible:   List[Dict[str, Any]] = []
    pre_jobs = [j for j in jobs_data if j.get('status', 'PENDING') == 'PENDING']

    for job in pre_jobs:
        reasons: List[str] = []

        # Tools
        for req in job.get('required_tools', []):
            avail = tool_caps.get(req.get('tool_id'), 0)
            if int(req.get('quantity', 0)) > avail:
                reasons.append(f"Needs {req['quantity']} of tool {req['tool_id']}, only {avail} available.")

        # Materials (aggregate)
        for req in job.get('required_materials', []):
            avail = material_caps.get(req.get('material_id'), 0)
            if int(req.get('quantity', 0)) > avail:
                reasons.append(f"Needs {req['quantity']} of material {req['material_id']}, only {avail} available.")

        # Duration must fit a single workday (NO SPLIT)
        dur = float(job.get('duration', 0))
        if dur > daily_hours:
            reasons.append(
                f"Duration {dur}h exceeds daily window {int(daily_hours)}h "
                f"({WORKDAY_START.strftime('%H:%M')}-{WORKDAY_END.strftime('%H:%M')})."
            )

        # Skills: every required skill must exist in some technician
        for s in {str(x) for x in job.get('required_skills', [])}:
            if not skill_to_techs.get(s):
                reasons.append(f"No technician has required skill '{s}'.")

        if reasons:
            unscheduled.append({"job_id": job["job_id"], "reason": reasons})
        else:
            feasible.append(job)

    if not feasible:
        # Nothing to schedule; return unscheduled reasons we collected
        return [], unscheduled

    # -----------------------
    # MODEL
    # -----------------------
    model = cp_model.CpModel()

    # Job start/end vars; enforce fit inside one global working window (no split)
    job_vars: Dict[str, Tuple[cp_model.IntVar, cp_model.IntVar]] = {}
    for job in feasible:
        jid = job['job_id']
        duration_min = int(float(job['duration']) * 60)

        start = model.NewIntVar(0, total_minutes, f'start_{jid}')
        end   = model.NewIntVar(0, total_minutes, f'end_{jid}')
        model.Add(end - start == duration_min)

        in_any = []
        for (ws, we) in working_windows:
            b = model.NewBoolVar(f'{jid}_in_global_{ws}_{we}')
            model.Add(start >= ws).OnlyEnforceIf(b)
            model.Add(end   <= we).OnlyEnforceIf(b)
            in_any.append(b)
        model.Add(sum(in_any) >= 1)   # fully inside one global window

        job_vars[jid] = (start, end)

    # Equipment NoOverlap
    for eq in equipment_data:
        eq_id = eq['equipment_id']
        eq_jobs = [j for j in feasible if j['equipment_id'] == eq_id]
        if not eq_jobs:
            continue
        intervals = [
            model.NewIntervalVar(
                job_vars[j['job_id']][0],
                int(float(j['duration']) * 60),
                job_vars[j['job_id']][1],
                f'interval_eq_{eq_id}_{j["job_id"]}',
            )
            for j in eq_jobs
        ]
        model.AddNoOverlap(intervals)

    # Technician assignment + NoOverlap + availability + skills coverage
    tech_assignment: Dict[str, Dict[str, cp_model.BoolVar]] = {}
    tech_skills: Dict[str, set] = {t['tech_id']: set(t.get('skills', [])) for t in technicians_data}

    for tech in technicians_data:
        tid = tech['tech_id']
        tech_assignment[tid] = {}
        opt_intervals = []
        t_windows = tech_windows.get(tid, [])

        for job in feasible:
            jid = job['job_id']
            req_skills = set(job.get('required_skills', []))
            # candidate if shares any required skill; actual coverage enforced later
            if req_skills & tech_skills.get(tid, set()):
                assigned = model.NewBoolVar(f'assigned_{tid}_{jid}')
                tech_assignment[tid][jid] = assigned

                # Optional interval for NoOverlap
                interval = model.NewOptionalIntervalVar(
                    job_vars[jid][0],
                    int(float(job['duration']) * 60),
                    job_vars[jid][1],
                    assigned,
                    f'interval_{tid}_{jid}'
                )
                opt_intervals.append(interval)

                # Availability: if assigned, job must lie fully inside at least one known window
                if t_windows:
                    win_bools = []
                    for (ws, we) in t_windows:
                        b = model.NewBoolVar(f'in_tv_{tid}_{jid}_{ws}_{we}')
                        model.Add(job_vars[jid][0] >= ws).OnlyEnforceIf(b)
                        model.Add(job_vars[jid][1] <= we).OnlyEnforceIf(b)
                        # choose any window only if assigned
                        model.Add(assigned == 1).OnlyEnforceIf(b)
                        win_bools.append(b)
                    model.Add(sum(win_bools) >= 1).OnlyEnforceIf(assigned)
                # else: falls back to global working window constraint above

        if opt_intervals:
            model.AddNoOverlap(opt_intervals)

    # Each job must have at least one technician assigned (team size >= 1)
    for job in feasible:
        jid = job['job_id']
        candidates = [tech_assignment[tid][jid] for tid in tech_assignment if jid in tech_assignment[tid]]
        if candidates:
            model.Add(sum(candidates) >= 1)

    # Skills subset coverage: for every required skill of a job, some assigned tech must have it
    for job in feasible:
        jid = job['job_id']
        for s in set(job.get('required_skills', [])):
            covering = []
            for tid, assigns in tech_assignment.items():
                if jid in assigns and s in tech_skills.get(tid, set()):
                    covering.append(assigns[jid])
            if covering:
                model.Add(sum(covering) >= 1)

    # Tools: cumulative capacities (reusable)
    for tool in tools_data:
        tool_id = tool['tool_id']
        cap = int(tool.get('quantity', 0))
        uses, demands = [], []
        for job in feasible:
            for req in job.get('required_tools', []):
                if req['tool_id'] == tool_id:
                    uses.append(
                        model.NewIntervalVar(
                            job_vars[job['job_id']][0],
                            int(float(job['duration']) * 60),
                            job_vars[job['job_id']][1],
                            f'tool_{tool_id}_{job["job_id"]}'
                        )
                    )
                    demands.append(int(req.get('quantity', 0)))
        if uses:
            model.AddCumulative(uses, demands, cap)

    # Materials: aggregate stock (no time buckets)
    for mat in materials_data:
        mat_id = mat['material_id']
        cap = int(mat.get('quantity', 0))
        total_use = 0
        for job in feasible:
            for req in job.get('required_materials', []):
                if req['material_id'] == mat_id:
                    total_use += int(req.get('quantity', 0))
        # constant linear feasibility check
        model.Add(total_use <= cap)

    # Precedence
    jid_set = {j['job_id'] for j in feasible}
    for job in feasible:
        jid = job['job_id']
        for pred in job.get('precedence', []):
            if pred in jid_set:
                model.Add(job_vars[jid][0] >= job_vars[pred][1])

    # Objective: minimize makespan
    makespan = model.NewIntVar(0, total_minutes, 'makespan')
    model.AddMaxEquality(makespan, [end for (_, end) in job_vars.values()])
    model.Minimize(makespan)

    # -----------------------
    # SOLVE
    # -----------------------
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 300.0
    solver.parameters.num_search_workers = 8
    solver.parameters.log_search_progress = False  # keep logs quiet for web apps

    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        # Couldn’t schedule any feasible jobs; return just the precheck unscheduled
        return [], unscheduled

    # Build output (datetime objects)
    schedule: List[Dict[str, Any]] = []
    for job in feasible:
        jid = job['job_id']
        start_dt = _min_to_dt(solver.Value(job_vars[jid][0]), t_start)
        end_dt   = _min_to_dt(solver.Value(job_vars[jid][1]), t_start)

        assigned_techs = [
            tid for tid in tech_assignment
            if (jid in tech_assignment[tid]) and solver.Value(tech_assignment[tid][jid]) == 1
        ]

        schedule.append({
            'job_id': jid,
            'equipment_id': job['equipment_id'],
            'scheduled_start_time': start_dt,   # datetime (DB-friendly)
            'scheduled_end_time':   end_dt,     # datetime (DB-friendly)
            'duration_hours': float(job['duration']),
            'assigned_technicians': assigned_techs
        })

    return schedule, unscheduled
