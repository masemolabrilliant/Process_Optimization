# optimiser/vns.py
# Variable Neighborhood Search / Iterated Local Search for job scheduling.
# Entry: run(data, constraints) -> (schedule, unscheduled)

import datetime, random
from datetime import timedelta
from typing import Dict, Any, List, Tuple, DefaultDict, Set
from copy import deepcopy
from collections import defaultdict

WORKDAY_START = datetime.time(8,0)
WORKDAY_END   = datetime.time(17,0)
WORKDAYS = {0,1,2,3,4}
STEP_MINUTES = 15

HARD = 1_000_000
MED  = 10_000

# -------- time helpers --------
def _parse_hhmm(v:str)->datetime.time:
    h,m=str(v).split(':'); return datetime.time(int(h),int(m))
def _dt_to_min(dt:datetime.datetime,t0:datetime.datetime)->int: return int((dt-t0).total_seconds()//60)
def _min_to_dt(m:int,t0:datetime.datetime)->datetime.datetime: return t0+timedelta(minutes=m)
def _day_hours()->float:
    return (datetime.datetime.combine(datetime.date(2000,1,1),WORKDAY_END)-datetime.datetime.combine(datetime.date(2000,1,1),WORKDAY_START)).total_seconds()/3600.0

def _global_windows(t_start,t_end):
    wins=[]; cur=t_start
    while cur<t_end:
        if cur.weekday() in WORKDAYS:
            s=datetime.datetime.combine(cur.date(),WORKDAY_START)
            e=datetime.datetime.combine(cur.date(),WORKDAY_END)
            s=max(s,t_start); e=min(e,t_end)
            if s<e: wins.append((_dt_to_min(s,t_start),_dt_to_min(e,t_start)))
        cur+=timedelta(days=1)
    return wins

def _tech_windows(techs,t_start,t_end):
    global_by_date={}; cur=t_start
    while cur<t_end:
        if cur.weekday() in WORKDAYS:
            s=datetime.datetime.combine(cur.date(),WORKDAY_START); e=datetime.datetime.combine(cur.date(),WORKDAY_END)
            s=max(s,t_start); e=min(e,t_end)
            if s<e: global_by_date[cur.date()]=(_dt_to_min(s,t_start),_dt_to_min(e,t_start))
        cur+=timedelta(days=1)
    tw=defaultdict(list)
    for t in techs:
        tid=t['tech_id']; av=t.get('availability')
        if not av: tw[tid]=list(global_by_date.values()); continue
        wk=defaultdict(list)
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
                    if S<E: tw[tid].append((_dt_to_min(S,t_start),_dt_to_min(E,t_start)))
            d+=timedelta(days=1)
        if not tw[tid]: tw[tid]=list(global_by_date.values())
    return tw

def _intersect(wsets):
    if not wsets: return []
    cur=sorted(wsets[0])
    for nxt in wsets[1:]:
        out=[]; i=j=0; nxt=sorted(nxt)
        while i<len(cur) and j<len(nxt):
            a1,a2=cur[i]; b1,b2=nxt[j]
            s,e=max(a1,b1),min(a2,b2)
            if s<e: out.append((s,e))
            if a2<=b2: i+=1
            else: j+=1
        cur=out
        if not cur: break
    return cur

def _check_overlap(ints): 
    ints=sorted(ints)
    return any(ints[i][1]>ints[i+1][0] for i in range(len(ints)-1))

def _tech_sk(techs)->Dict[str,Set[str]]: return {t['tech_id']:set(map(str,t.get('skills',[]))) for t in techs}
def _greedy_team(req,tech_sk,max_team=3):
    rem=set(map(str,req)); team=[]
    while rem and len(team)<max_team:
        best=None; gain=0
        for tid,sk in tech_sk.items():
            g=len(rem & sk)
            if g>gain and tid not in team: best,gain=tid,g
        if not best: break
        team.append(best); rem-=tech_sk[best]
    return team if not rem else []

# -------- objective --------
def _score(sched,jobs,equip,techs,tools,mats,t_start,t_end,tech_windows):
    jobs_by_id={j['job_id']:j for j in jobs}
    ints={s['job_id']:(_dt_to_min(s['scheduled_start_time'],t_start),_dt_to_min(s['scheduled_end_time'],t_start)) for s in sched}
    tech_sk=_tech_sk(techs)
    pen=0
    for s in sched:
        st,et=s['scheduled_start_time'],s['scheduled_end_time']
        if st<t_start or et>t_end: pen+=HARD
        if st.date()!=et.date(): pen+=HARD
        if not (WORKDAY_START<=st.time()<=WORKDAY_END and WORKDAY_START<=et.time()<=WORKDAY_END): pen+=MED
    for e in equip:
        arr=[ints[s['job_id']] for s in sched if s['equipment_id']==e['equipment_id']]
        if _check_overlap(arr): pen+=HARD
    usage=defaultdict(list)
    for s in sched:
        jid=s['job_id']; req=set(map(str,jobs_by_id[jid].get('required_skills',[]))); team=s.get('assigned_technicians',[])
        cover=set().union(*(tech_sk.get(t,set()) for t in team))
        if not req.issubset(cover): pen+=HARD
        s0,s1=ints[jid]
        for tid in team:
            usage[tid].append((s0,s1))
            if tech_windows.get(tid) and not any(s0>=ws and s1<=we for (ws,we) in tech_windows[tid]): pen+=HARD
    for tid,arr in usage.items():
        if _check_overlap(arr): pen+=HARD
    # precedence
    for s in sched:
        j=jobs_by_id[s['job_id']]
        if 'precedence' in j:
            s0=ints[j['job_id']][0]
            for p in j['precedence']:
                if p in ints and s0 < ints[p][1]: pen+=HARD
    if sched:
        ms=max(ints[j][1] for j in ints)-min(ints[j][0] for j in ints)
    else:
        ms=0
    return pen*10 + ms

# -------- constructors --------
def _greedy_initial(jobs,techs,t_start,t_end,tech_windows,global_windows):
    tech_sk=_tech_sk(techs)
    eq_use=defaultdict(list); tech_use=defaultdict(list)
    out=[]
    for j in jobs:
        dur=int(float(j['duration'])*60); req=set(map(str,j.get('required_skills',[])))
        team=_greedy_team(req,tech_sk,3)
        wins=_intersect([tech_windows.get(t,[]) for t in team]) or global_windows
        wins=[(ws,we) for (ws,we) in wins if we-ws>=dur]
        placed=False
        for (ws,we) in wins:
            start=ws
            while start+dur<=we:
                end=start+dur
                if any(not (end<=s0 or start>=s1) for (s0,s1) in eq_use[j['equipment_id']]):
                    start+=STEP_MINUTES; continue
                conflict=False
                for tid in team:
                    for (s0,s1) in tech_use[tid]:
                        if not (end<=s0 or start>=s1): conflict=True; break
                    if conflict: break
                if conflict: start+=STEP_MINUTES; continue
                eq_use[j['equipment_id']].append((start,end))
                for tid in team: tech_use[tid].append((start,end))
                out.append({
                    "job_id": j['job_id'],
                    "equipment_id": j['equipment_id'],
                    "scheduled_start_time": _min_to_dt(start,t_start),
                    "scheduled_end_time":   _min_to_dt(end,t_start),
                    "assigned_technicians": list(team)
                })
                placed=True; break
            if placed: break
        if not placed:
            ws,we=global_windows[0]
            out.append({
                "job_id": j['job_id'],
                "equipment_id": j['equipment_id'],
                "scheduled_start_time": _min_to_dt(ws,t_start),
                "scheduled_end_time":   _min_to_dt(ws+dur,t_start),
                "assigned_technicians": list(team)
            })
    return out

# neighborhoods
def _shake_retime(sol, idx, wins, dur, t_start):
    new=deepcopy(sol); s=new[idx]
    if not wins: return new
    ws,we=random.choice(wins)
    if we-ws<dur: return new
    start=random.randrange(ws, we-dur+1, STEP_MINUTES)
    s['scheduled_start_time']=_min_to_dt(start,t_start)
    s['scheduled_end_time']=_min_to_dt(start+dur,t_start)
    return new

def _shake_swap(sol, i, j):
    new=deepcopy(sol)
    new[i], new[j] = new[j], new[i]
    return new

def _local_search(sol,jobs,equip,techs,tools,mats,t_start,t_end,tech_windows,global_windows):
    # first-improvement retiming local search
    best=deepcopy(sol); best_sc=_score(best,jobs,equip,techs,tools,mats,t_start,t_end,tech_windows)
    improved=True; tries=0
    jobs_by_id={j['job_id']:j for j in jobs}
    while improved and tries<200:
        improved=False; tries+=1
        for idx in range(len(best)):
            job=jobs_by_id[best[idx]['job_id']]
            dur=int(float(job['duration'])*60)
            team=best[idx].get('assigned_technicians',[])
            wins=_intersect([tech_windows.get(t,[]) for t in team]) or global_windows
            wins=[(ws,we) for (ws,we) in wins if we-ws>=dur]
            if not wins: continue
            cand=_shake_retime(best, idx, wins, dur, t_start)
            sc=_score(cand,jobs,equip,techs,tools,mats,t_start,t_end,tech_windows)
            if sc<best_sc:
                best, best_sc = cand, sc
                improved=True
                break
    return best, best_sc

# -------- main entry --------
def run(data: Dict[str,Any], constraints: Dict[str,Any]):
    global WORKDAY_START, WORKDAY_END
    if constraints.get("workday_start"): WORKDAY_START=_parse_hhmm(constraints["workday_start"])
    if constraints.get("workday_end"):   WORKDAY_END=_parse_hhmm(constraints["workday_end"])

    t_start=datetime.datetime.fromisoformat(data.get("t_start","2025-07-01T08:00:00"))
    t_end  =datetime.datetime.fromisoformat(data.get("t_end","2025-07-07T18:00:00"))

    jobs=[j for j in data.get("jobs",[]) if j.get("status","PENDING")=="PENDING"]
    techs=data.get("technicians",[]); equip=data.get("equipment",[])
    tools=data.get("tools",[]); mats=data.get("materials",[])

    # prechecks
    tool_caps={t['tool_id']:int(t.get('quantity',0)) for t in tools}
    mat_caps ={m['material_id']:int(m.get('quantity',0)) for m in mats}
    day_len=_day_hours()
    skill_to_techs=defaultdict(list)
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

    global_windows=_global_windows(t_start,t_end)
    tech_windows=_tech_windows(techs,t_start,t_end)

    # VNS / ILS loop
    current=_greedy_initial(feasible,techs,t_start,t_end,tech_windows,global_windows)
    best=deepcopy(current); best_sc=_score(best,feasible,equip,techs,tools,mats,t_start,t_end,tech_windows)

    MAX_K=3
    ITER=50
    jobs_by_id={j['job_id']:j for j in feasible}

    for _ in range(ITER):
        k=1
        while k<=MAX_K:
            cand=deepcopy(best)
            # shaking based on k
            if k==1 and cand:
                idx=random.randrange(len(cand))
                job=jobs_by_id[cand[idx]['job_id']]; dur=int(float(job['duration'])*60)
                team=cand[idx].get('assigned_technicians',[])
                wins=_intersect([tech_windows.get(t,[]) for t in team]) or global_windows
                wins=[(ws,we) for (ws,we) in wins if we-ws>=dur]
                cand=_shake_retime(cand, idx, wins, dur, t_start)
            elif k==2 and len(cand)>=2:
                i,j=random.sample(range(len(cand)),2)
                cand=_shake_swap(cand,i,j)
            elif k==3 and cand:
                # random retime few jobs
                for _m in range(min(3, len(cand))):
                    idx=random.randrange(len(cand))
                    job=jobs_by_id[cand[idx]['job_id']]; dur=int(float(job['duration'])*60)
                    team=cand[idx].get('assigned_technicians',[])
                    wins=_intersect([tech_windows.get(t,[]) for t in team]) or global_windows
                    wins=[(ws,we) for (ws,we) in wins if we-ws>=dur]
                    cand=_shake_retime(cand, idx, wins, dur, t_start)

            # local search
            cand, cand_sc = _local_search(cand,feasible,equip,techs,tools,mats,t_start,t_end,tech_windows,global_windows)
            if cand_sc < best_sc:
                best, best_sc = cand, cand_sc
                k = 1
            else:
                k += 1

    return best, unscheduled
