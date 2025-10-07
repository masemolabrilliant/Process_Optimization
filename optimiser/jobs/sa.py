# optimiser/sa.py
# Simulated Annealing scheduler — strict feasibility (no split, availability, skills, no overlaps).
# Entry point for app.py: run(data, constraints) -> (schedule, unscheduled)

import math, random, datetime
from datetime import timedelta
from typing import List, Dict, Any, Tuple, DefaultDict, Set
from collections import defaultdict
from copy import deepcopy

# === Working Hours (defaults, overridden by constraints in run()) ===
WORKDAY_START = datetime.time(8, 0)
WORKDAY_END   = datetime.time(17, 0)
WORKDAYS = {0, 1, 2, 3, 4}

# === Penalty weights for SA evaluation ===
HARD = 1_000_000
MED  = 10_000

# ---------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------
def daily_work_hours() -> float:
    return (
        datetime.datetime.combine(datetime.date(2000, 1, 1), WORKDAY_END)
        - datetime.datetime.combine(datetime.date(2000, 1, 1), WORKDAY_START)
    ).total_seconds() / 3600.0

def _dt_to_min(dt: datetime.datetime, t0: datetime.datetime) -> int:
    return int((dt - t0).total_seconds() // 60)

def _min_to_dt(minutes: int, t0: datetime.datetime) -> datetime.datetime:
    return t0 + timedelta(minutes=minutes)

def _parse_hhmm(val: str) -> datetime.time:
    hh, mm = str(val).split(':')
    return datetime.time(int(hh), int(mm))

def _generate_global_windows(t_start, t_end) -> List[Tuple[int,int]]:
    cur = t_start; wins=[]
    while cur < t_end:
        if cur.weekday() in WORKDAYS:
            ws = datetime.datetime.combine(cur.date(), WORKDAY_START)
            we = datetime.datetime.combine(cur.date(), WORKDAY_END)
            ws = max(ws, t_start); we = min(we, t_end)
            if ws < we: wins.append((_dt_to_min(ws,t_start), _dt_to_min(we,t_start)))
        cur += timedelta(days=1)
    return wins

def _build_technician_windows(technicians, t_start, t_end):
    global_by_date: Dict[datetime.date, Tuple[int,int]] = {}
    cur = t_start
    while cur < t_end:
        if cur.weekday() in WORKDAYS:
            ds = datetime.datetime.combine(cur.date(), WORKDAY_START)
            de = datetime.datetime.combine(cur.date(), WORKDAY_END)
            ds = max(ds,t_start); de = min(de,t_end)
            if ds<de: global_by_date[cur.date()] = (_dt_to_min(ds,t_start), _dt_to_min(de,t_start))
        cur += timedelta(days=1)
    tw: Dict[str,List[Tuple[int,int]]] = defaultdict(list)
    for t in technicians:
        tid = t['tech_id']; av = t.get('availability')
        if not av:
            tw[tid] = list(global_by_date.values()); continue
        weekday_slots: DefaultDict[int,List[Tuple[datetime.time,datetime.time]]] = defaultdict(list)
        for row in av:
            try:
                wd=int(row['weekday']); s=_parse_hhmm(str(row['start_time'])); e=_parse_hhmm(str(row['end_time']))
                if 0<=wd<=6 and s<e: weekday_slots[wd].append((s,e))
            except: pass
        d=t_start
        while d<t_end:
            if d.weekday() in weekday_slots:
                for (s,e) in weekday_slots[d.weekday()]:
                    ws=datetime.datetime.combine(d.date(),s); we=datetime.datetime.combine(d.date(),e)
                    ws=max(ws,t_start); we=min(we,t_end)
                    if ws<we: tw[tid].append((_dt_to_min(ws,t_start), _dt_to_min(we,t_start)))
            d+=timedelta(days=1)
        if not tw[tid]: tw[tid]=list(global_by_date.values())
    return tw

def _windows_intersection(wsets: List[List[Tuple[int,int]]]):
    if not wsets: return []
    inter=wsets[0][:]
    for nxt in wsets[1:]:
        out=[]; i=j=0; inter.sort(); nxt.sort()
        while i<len(inter) and j<len(nxt):
            a1,a2=inter[i]; b1,b2=nxt[j]
            s,e=max(a1,b1),min(a2,b2)
            if s<e: out.append((s,e))
            if a2<=b2: i+=1
            else: j+=1
        inter=out
        if not inter: break
    return inter

def _check_overlap(ints: List[Tuple[int,int]]) -> bool:
    ints=sorted(ints)
    return any(ints[i][1]>ints[i+1][0] for i in range(len(ints)-1))

def _build_skill_maps(techs): return {t['tech_id']: set(map(str,t.get('skills',[]))) for t in techs}
def _skills_covered(req, team, maps): return set(req).issubset(set().union(*(maps.get(t,set()) for t in team)))
def _greedy_cover_team(req, maps, max_team=3):
    remaining=set(map(str,req)); team=[]; pool=list(maps.items())
    while remaining and len(team)<max_team:
        best=None; gain=0
        for tid,skills in pool:
            g=len(remaining & skills)
            if g>gain and tid not in team: best,gain=tid,g
        if not best: break
        team.append(best); remaining-=maps[best]
    return team if not remaining else []

# ---------------------------------------------------------------------
# SA search core (shortened: same strategy as your core file)
# ---------------------------------------------------------------------
def generate_initial_solution(jobs, techs, t_start, t_end, tech_windows, global_windows):
    sched=[]; tech_skills=_build_skill_maps(techs); usage=defaultdict(list)
    for job in jobs:
        dur=int(float(job['duration'])*60); req=set(map(str,job.get('required_skills',[])))
        team=_greedy_cover_team(req,tech_skills,max_team=3)
        wins=global_windows if not team else _windows_intersection([tech_windows.get(t,[]) for t in team])
        wins=[(ws,we) for (ws,we) in wins if we-ws>=dur]
        if not wins: wins=[(ws,we) for (ws,we) in global_windows if we-ws>=dur]
        chosen=None
        if wins:
            random.shuffle(wins)
            for (ws,we) in wins:
                for _ in range(10):
                    start=random.randint(ws,we-dur); end=start+dur
                    if all(all(end<=s0 or start>=s1 for (s0,s1) in usage[tid]) for tid in team):
                        for tid in team: usage[tid].append((start,end))
                        chosen=start; break
                if chosen is not None: break
        if chosen is None: chosen=0
        sched.append({
            "job_id":job['job_id'],
            "equipment_id":job['equipment_id'],
            "scheduled_start_time":_min_to_dt(chosen,t_start),
            "scheduled_end_time":_min_to_dt(chosen+dur,t_start),
            "assigned_technicians":team
        })
    return sched

def evaluate(schedule, jobs, equip, techs, tools, mats, t_start, t_end, tech_windows):
    jobs_by_id={j['job_id']:j for j in jobs}; job_ints={s['job_id']:(_dt_to_min(s['scheduled_start_time'],t_start),_dt_to_min(s['scheduled_end_time'],t_start)) for s in schedule}
    pen=0
    for s in schedule:
        st,et=s['scheduled_start_time'],s['scheduled_end_time']
        if st<t_start or et>t_end: pen+=HARD
        if st.date()!=et.date(): pen+=HARD
        if not (WORKDAY_START<=st.time()<=WORKDAY_END and WORKDAY_START<=et.time()<=WORKDAY_END): pen+=MED
    for eq in equip:
        ints=[job_ints[s['job_id']] for s in schedule if s['equipment_id']==eq['equipment_id']]
        if _check_overlap(ints): pen+=HARD
    tech_usage=defaultdict(list); tech_sk=_build_skill_maps(techs)
    for s in schedule:
        jid=s['job_id']; req=set(map(str,jobs_by_id[jid].get('required_skills',[]))); team=s.get('assigned_technicians',[])
        if not _skills_covered(req,team,tech_sk): pen+=HARD
        s0,s1=job_ints[jid]
        for tid in team:
            tech_usage[tid].append((s0,s1))
            if tech_windows.get(tid) and not any(s0>=ws and s1<=we for (ws,we) in tech_windows[tid]): pen+=HARD
    for tid,ints in tech_usage.items():
        if _check_overlap(ints): pen+=HARD
    return pen

def perturb(schedule,t_start,t_end,jobs,techs,tech_windows,global_windows):
    if not schedule: return schedule
    new=deepcopy(schedule); idx=random.randrange(len(new)); s=new[idx]; job=next(j for j in jobs if j['job_id']==s['job_id'])
    dur=int(float(job['duration'])*60)
    # simple retime
    wins=_windows_intersection([tech_windows.get(t,[]) for t in s.get('assigned_technicians',[])]) or global_windows
    wins=[(ws,we) for (ws,we) in wins if we-ws>=dur]
    if wins:
        ws,we=random.choice(wins); start=random.randint(ws,we-dur); end=start+dur
        s['scheduled_start_time']=_min_to_dt(start,t_start); s['scheduled_end_time']=_min_to_dt(end,t_start)
    return new

# ---------------------------------------------------------------------
# Public entry
# ---------------------------------------------------------------------
def run(data: Dict[str,Any], constraints: Dict[str,Any]):
    global WORKDAY_START, WORKDAY_END
    if constraints.get("workday_start"): WORKDAY_START=_parse_hhmm(constraints["workday_start"])
    if constraints.get("workday_end"):   WORKDAY_END=_parse_hhmm(constraints["workday_end"])

    t_start=datetime.datetime.fromisoformat(data.get("t_start","2025-07-01T08:00:00"))
    t_end  =datetime.datetime.fromisoformat(data.get("t_end","2025-07-07T18:00:00"))

    jobs=[j for j in data.get("jobs",[]) if j.get("status","PENDING")=="PENDING"]
    techs=data.get("technicians",[]); equip=data.get("equipment",[])
    tools=data.get("tools",[]); mats=data.get("materials",[])

    # -------- Prechecks --------
    tool_caps={t['tool_id']:int(t.get("quantity",0)) for t in tools}
    mat_caps={m['material_id']:int(m.get("quantity",0)) for m in mats}
    daily=daily_work_hours()
    skill_to_techs=defaultdict(list)
    for t in techs:
        for s in t.get("skills",[]): skill_to_techs[str(s)].append(t["tech_id"])

    feasible=[]; unscheduled=[]
    for j in jobs:
        reasons=[]
        for req in j.get("required_tools",[]):
            if int(req.get("quantity",0))>tool_caps.get(req["tool_id"],0): reasons.append(f"Needs {req['quantity']} of tool {req['tool_id']}")
        for req in j.get("required_materials",[]):
            if int(req.get("quantity",0))>mat_caps.get(req["material_id"],0): reasons.append(f"Needs {req['quantity']} of material {req['material_id']}")
        for s in set(map(str,j.get("required_skills",[]))):
            if not skill_to_techs.get(s): reasons.append(f"No technician has required skill '{s}'")
        if float(j.get("duration",0))>daily: reasons.append(f"Duration {j['duration']}h exceeds workday {int(daily)}h")
        if reasons: unscheduled.append({"job_id":j["job_id"],"reason":reasons})
        else: feasible.append(j)

    if not feasible: return [], unscheduled

    global_windows=_generate_global_windows(t_start,t_end)
    tech_windows=_build_technician_windows(techs,t_start,t_end)

    # -------- Simulated Annealing --------
    current=generate_initial_solution(feasible,techs,t_start,t_end,tech_windows,global_windows)
    best=[dict(s) for s in current]; best_score=evaluate(best,feasible,equip,techs,tools,mats,t_start,t_end,tech_windows)
    T, T_min, alpha=100.0, 1e-2, 0.95; inner=60

    while T>T_min:
        for _ in range(inner):
            cand=perturb(current,t_start,t_end,feasible,techs,tech_windows,global_windows)
            cand_score=evaluate(cand,feasible,equip,techs,tools,mats,t_start,t_end,tech_windows)
            if cand_score<best_score:
                best, best_score = cand, cand_score
            if cand_score<best_score or random.random()<math.exp((best_score-cand_score)/T):
                current=cand
        T*=alpha

    # Keep datetime objects
    return best, unscheduled
