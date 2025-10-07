# optimiser/tabu.py
# Tabu Search scheduler — strict feasibility (no split, skills, availability, equipment no-overlap).
# Entry: run(data, constraints) -> (schedule, unscheduled)

import datetime, random, collections
from datetime import timedelta
from typing import Dict, Any, List, Tuple, DefaultDict, Set
from copy import deepcopy
from collections import defaultdict, deque

# ================= Working hours (overridden in run) =================
WORKDAY_START = datetime.time(8, 0)
WORKDAY_END   = datetime.time(17, 0)
WORKDAYS = {0,1,2,3,4}
STEP_MINUTES = 15  # grid for sliding

HARD = 1_000_000
MED  = 10_000

# ---------------- Time helpers ----------------
def _parse_hhmm(val: str) -> datetime.time:
    hh, mm = str(val).split(':'); return datetime.time(int(hh), int(mm))

def _dt_to_min(dt: datetime.datetime, t0: datetime.datetime) -> int:
    return int((dt - t0).total_seconds() // 60)

def _min_to_dt(m: int, t0: datetime.datetime) -> datetime.datetime:
    return t0 + timedelta(minutes=m)

def _day_hours() -> float:
    return (
        datetime.datetime.combine(datetime.date(2000,1,1), WORKDAY_END) -
        datetime.datetime.combine(datetime.date(2000,1,1), WORKDAY_START)
    ).total_seconds()/3600.0

def _generate_global_windows(t_start: datetime.datetime, t_end: datetime.datetime) -> List[Tuple[int,int]]:
    wins=[]; cur=t_start
    while cur<t_end:
        if cur.weekday() in WORKDAYS:
            s=datetime.datetime.combine(cur.date(), WORKDAY_START)
            e=datetime.datetime.combine(cur.date(), WORKDAY_END)
            s=max(s,t_start); e=min(e,t_end)
            if s<e: wins.append((_dt_to_min(s,t_start), _dt_to_min(e,t_start)))
        cur+=timedelta(days=1)
    return wins

def _build_technician_windows(technicians, t_start, t_end):
    global_by_date: Dict[datetime.date, Tuple[int,int]]={}
    cur=t_start
    while cur<t_end:
        if cur.weekday() in WORKDAYS:
            s=datetime.datetime.combine(cur.date(), WORKDAY_START)
            e=datetime.datetime.combine(cur.date(), WORKDAY_END)
            s=max(s,t_start); e=min(e,t_end)
            if s<e: global_by_date[cur.date()]=(_dt_to_min(s,t_start), _dt_to_min(e,t_start))
        cur+=timedelta(days=1)
    tw: Dict[str,List[Tuple[int,int]]] = defaultdict(list)
    for t in technicians:
        tid=t['tech_id']; av=t.get('availability')
        if not av:
            tw[tid]=list(global_by_date.values()); continue
        wk: DefaultDict[int,List[Tuple[datetime.time,datetime.time]]] = defaultdict(list)
        for row in av:
            try:
                wd=int(row.get('weekday')); s=_parse_hhmm(str(row.get('start_time'))); e=_parse_hhmm(str(row.get('end_time')))
                if 0<=wd<=6 and s<e: wk[wd].append((s,e))
            except: pass
        d=t_start
        while d<t_end:
            if d.weekday() in wk:
                for (s,e) in wk[d.weekday()]:
                    S=datetime.datetime.combine(d.date(),s); E=datetime.datetime.combine(d.date(),e)
                    S=max(S,t_start); E=min(E,t_end)
                    if S<E: tw[tid].append((_dt_to_min(S,t_start), _dt_to_min(E,t_start)))
            d+=timedelta(days=1)
        if not tw[tid]: tw[tid]=list(global_by_date.values())
    return tw

def _intersect(wsets: List[List[Tuple[int,int]]]) -> List[Tuple[int,int]]:
    if not wsets: return []
    cur=sorted(wsets[0]); 
    for nxt in wsets[1:]:
        nxt=sorted(nxt); out=[]; i=j=0
        while i<len(cur) and j<len(nxt):
            a1,a2=cur[i]; b1,b2=nxt[j]
            s,e=max(a1,b1),min(a2,b2)
            if s<e: out.append((s,e))
            if a2<=b2: i+=1
            else: j+=1
        cur=out
        if not cur: break
    return cur

def _check_overlap(ints: List[Tuple[int,int]]) -> bool:
    ints=sorted(ints); 
    return any(ints[i][1]>ints[i+1][0] for i in range(len(ints)-1))

# ---------------- Skill helpers ----------------
def _tech_skills_map(techs) -> Dict[str, Set[str]]:
    return {t['tech_id']: set(map(str, t.get('skills', []))) for t in techs}

def _greedy_team(required: Set[str], tech_sk: Dict[str, Set[str]], max_team: int=3) -> List[str]:
    rem=set(required); team=[]
    while rem and len(team)<max_team:
        best=None; gain=0
        for tid,skills in tech_sk.items():
            g=len(rem & skills)
            if g>gain and tid not in team: best, gain = tid, g
        if not best: break
        team.append(best); rem-=tech_sk[best]
    return team if not rem else []

# ---------------- Evaluation ----------------
def _evaluate(schedule, jobs, equip, techs, tools, mats, t_start, t_end, tech_windows) -> int:
    jobs_by_id={j['job_id']:j for j in jobs}
    job_ints={s['job_id']:(_dt_to_min(s['scheduled_start_time'],t_start), _dt_to_min(s['scheduled_end_time'],t_start)) for s in schedule}
    tech_sk=_tech_skills_map(techs)
    pen=0

    # horizon + day bounds
    for s in schedule:
        st,et=s['scheduled_start_time'], s['scheduled_end_time']
        if st<t_start or et>t_end: pen+=HARD
        if st.date()!=et.date(): pen+=HARD
        if not (WORKDAY_START<=st.time()<=WORKDAY_END and WORKDAY_START<=et.time()<=WORKDAY_END): pen+=MED

    # equipment no-overlap
    for e in equip:
        ints=[job_ints[s['job_id']] for s in schedule if s['equipment_id']==e['equipment_id']]
        if _check_overlap(ints): pen+=HARD

    # skills + availability + tech no-overlap
    tech_usage: DefaultDict[str,List[Tuple[int,int]]] = defaultdict(list)
    for s in schedule:
        jid=s['job_id']; req=set(map(str, jobs_by_id[jid].get('required_skills',[]))); team=s.get('assigned_technicians',[])
        # skill cover
        cover=set().union(*(tech_sk.get(tid,set()) for tid in team))
        if not req.issubset(cover): pen+=HARD
        s0,s1=job_ints[jid]
        for tid in team:
            tech_usage[tid].append((s0,s1))
            # availability
            if tech_windows.get(tid):
                if not any(s0>=ws and s1<=we for (ws,we) in tech_windows[tid]): pen+=HARD
    for tid, ints in tech_usage.items():
        if _check_overlap(ints): pen+=HARD

    # precedence
    for s in schedule:
        j=jobs_by_id[s['job_id']]
        if 'precedence' in j:
            s0=_dt_to_min(s['scheduled_start_time'], t_start)
            for pred in j['precedence']:
                if pred in job_ints:
                    if s0 < job_ints[pred][1]: pen+=HARD

    # simple objective piece: makespan (lower is better)
    if schedule:
        ms = max(_dt_to_min(x['scheduled_end_time'],t_start) for x in schedule) - min(_dt_to_min(x['scheduled_start_time'],t_start) for x in schedule)
    else:
        ms = 0
    return pen*10 + ms  # penalties dominate

# ---------------- Constructors ----------------
def _initial_solution(jobs, techs, t_start, t_end, tech_windows, global_windows) -> List[Dict[str,Any]]:
    tech_sk=_tech_skills_map(techs)
    usage_equip: DefaultDict[str,List[Tuple[int,int]]] = defaultdict(list)
    usage_tech: DefaultDict[str,List[Tuple[int,int]]]  = defaultdict(list)
    sched=[]
    for job in jobs:
        dur=int(float(job['duration'])*60); req=set(map(str, job.get('required_skills',[])))
        team=_greedy_team(req, tech_sk, max_team=3)
        windows=_intersect([tech_windows.get(t, global_windows) for t in team]) if team else global_windows
        windows=[(ws,we) for (ws,we) in windows if we-ws>=dur]
        placed=False
        for (ws,we) in windows:
            start=ws
            while start+dur<=we:
                end=start+dur
                # eq no-overlap
                if any(not (end<=s0 or start>=s1) for (s0,s1) in usage_equip[job['equipment_id']]):
                    start+=STEP_MINUTES; continue
                # tech no-overlap
                conflict=False
                for tid in team:
                    for (s0,s1) in usage_tech[tid]:
                        if not (end<=s0 or start>=s1): conflict=True; break
                    if conflict: break
                if conflict: start+=STEP_MINUTES; continue
                # place
                usage_equip[job['equipment_id']].append((start,end))
                for tid in team: usage_tech[tid].append((start,end))
                sched.append({
                    "job_id": job['job_id'],
                    "equipment_id": job['equipment_id'],
                    "scheduled_start_time": _min_to_dt(start,t_start),
                    "scheduled_end_time":   _min_to_dt(end,t_start),
                    "assigned_technicians": list(team)
                })
                placed=True; break
            if placed: break
        if not placed:
            # still create a placeholder inside first global window for search to improve
            ws,we = global_windows[0]
            sched.append({
                "job_id": job['job_id'],
                "equipment_id": job["equipment_id"],
                "scheduled_start_time": _min_to_dt(ws,t_start),
                "scheduled_end_time":   _min_to_dt(ws+dur,t_start),
                "assigned_technicians": list(team)
            })
    return sched

# ---------------- Neighborhoods ----------------
def _move_retime(sol, idx, wins, dur, t_start):
    new=deepcopy(sol); s=new[idx]
    if not wins: return new
    ws,we=random.choice(wins)
    if we-ws<dur: return new
    start=random.randrange(ws, we-dur+1, STEP_MINUTES)
    s['scheduled_start_time']=_min_to_dt(start,t_start)
    s['scheduled_end_time']=_min_to_dt(start+dur, t_start)
    return new

def _move_swap_times(sol, i, j):
    new=deepcopy(sol)
    new[i]['scheduled_start_time'], new[j]['scheduled_start_time'] = new[j]['scheduled_start_time'], new[i]['scheduled_start_time']
    new[i]['scheduled_end_time'],   new[j]['scheduled_end_time']   = new[j]['scheduled_end_time'],   new[i]['scheduled_end_time']
    return new

def _move_swap_tech(sol, i, j):
    new=deepcopy(sol)
    new[i]['assigned_technicians'], new[j]['assigned_technicians'] = new[j].get('assigned_technicians',[])[:], new[i].get('assigned_technicians',[])[:]
    return new

# ---------------- Public entry ----------------
def run(data: Dict[str,Any], constraints: Dict[str,Any]):
    global WORKDAY_START, WORKDAY_END
    if constraints.get("workday_start"): WORKDAY_START=_parse_hhmm(constraints["workday_start"])
    if constraints.get("workday_end"):   WORKDAY_END=_parse_hhmm(constraints["workday_end"])

    t_start=datetime.datetime.fromisoformat(data.get("t_start","2025-07-01T08:00:00"))
    t_end  =datetime.datetime.fromisoformat(data.get("t_end","2025-07-07T18:00:00"))

    jobs=[j for j in data.get("jobs",[]) if j.get("status","PENDING")=="PENDING"]
    techs=data.get("technicians",[]); equip=data.get("equipment",[])
    tools=data.get("tools",[]); mats=data.get("materials",[])

    # ---------- Prechecks ----------
    tool_caps={t['tool_id']:int(t.get('quantity',0)) for t in tools}
    mat_caps ={m['material_id']:int(m.get('quantity',0)) for m in mats}
    day_len=_day_hours()

    skill_to_techs: DefaultDict[str,List[str]] = defaultdict(list)
    for t in techs:
        for s in t.get('skills',[]): skill_to_techs[str(s)].append(t['tech_id'])

    feasible=[]; unscheduled=[]
    for j in jobs:
        reasons=[]
        for req in j.get('required_tools',[]):
            if int(req.get('quantity',0))>tool_caps.get(req['tool_id'],0): reasons.append(f"Needs {req['quantity']} of tool {req['tool_id']}")
        for req in j.get('required_materials',[]):
            if int(req.get('quantity',0))>mat_caps.get(req['material_id'],0): reasons.append(f"Needs {req['quantity']} of material {req['material_id']}")
        for s in set(map(str,j.get('required_skills',[]))):
            if not skill_to_techs.get(s): reasons.append(f"No technician has required skill '{s}'")
        if float(j.get('duration',0))>day_len: reasons.append("Duration exceeds single workday (no split)")
        if reasons: unscheduled.append({"job_id": j["job_id"], "reason": reasons})
        else: feasible.append(j)

    if not feasible: return [], unscheduled

    global_windows=_generate_global_windows(t_start,t_end)
    tech_windows=_build_technician_windows(techs,t_start,t_end)

    # ---------- Initial solution ----------
    current=_initial_solution(feasible, techs, t_start, t_end, tech_windows, global_windows)
    best=deepcopy(current)
    best_score=_evaluate(best, feasible, equip, techs, tools, mats, t_start, t_end, tech_windows)

    # ---------- Tabu Search ----------
    TABU_TENURE = 30
    MAX_ITERS   = 400
    tabu=deque(maxlen=TABU_TENURE)

    jobs_by_id={j['job_id']:j for j in feasible}

    for it in range(MAX_ITERS):
        # make a list of candidate neighbors
        neighbors=[]
        for idx in range(len(current)):
            job=jobs_by_id[current[idx]['job_id']]
            dur=int(float(job['duration'])*60)
            # retime within intersected tech windows
            team=current[idx].get('assigned_technicians',[])
            wins=_intersect([tech_windows.get(t,[]) for t in team]) or global_windows
            wins=[(ws,we) for (ws,we) in wins if we-ws>=dur]
            if wins:
                neighbors.append(("retime", idx, _move_retime(current, idx, wins, dur, t_start)))

        # swap pairs (times or techs) — sample to avoid O(n^2)
        indices=list(range(len(current)))
        random.shuffle(indices)
        pairs=[(indices[i],indices[i+1]) for i in range(0,len(indices)-1,2)]
        for (i,j) in pairs[:20]:
            if (current[i]['job_id'], current[j]['job_id']) in tabu: 
                continue
            neighbors.append(("swap_time",(i,j), _move_swap_times(current,i,j)))
            neighbors.append(("swap_tech",(i,j), _move_swap_tech(current,i,j)))

        # pick best non-tabu improving neighbor (or least bad)
        best_neighbor=None; best_n_score=None; chosen_move=None
        for mv, key, cand in neighbors:
            sc=_evaluate(cand, feasible, equip, techs, tools, mats, t_start, t_end, tech_windows)
            if (best_neighbor is None) or sc<best_n_score:
                best_neighbor, best_n_score, chosen_move = cand, sc, (mv,key)

        if best_neighbor is None:
            break

        current = best_neighbor
        if best_n_score < best_score:
            best, best_score = deepcopy(current), best_n_score

        # update tabu list
        tabu.append(chosen_move)

    return best, unscheduled
