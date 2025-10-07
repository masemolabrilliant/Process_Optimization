# optimiser/milp.py
# Priority-based decoder (GA-like) packaged as a single callable.
# Entry for app.py: schedule, unscheduled = run(data, constraints)

import random, datetime
from typing import List, Dict, Any, Tuple, DefaultDict, Set
from collections import defaultdict

# ---------------- Config (overridden by constraints in run) ----------------
WORKDAY_START = datetime.time(8, 0)
WORKDAY_END   = datetime.time(17, 0)
WORKDAYS      = {0,1,2,3,4}

POP_SIZE = 40
GENERATIONS = 30
TOURN_SIZE = 5
MUT_RATE = 0.20
CROSS_RATE = 0.90
NO_IMPROVE_EARLY_STOP = 8
STEP_MINUTES = 15
CHECK_PRECEDENCE = True

# ---------------- Time helpers ----------------
def _dt_to_min(dt: datetime.datetime, t0: datetime.datetime) -> int:
    return int((dt - t0).total_seconds() // 60)

def _min_to_dt(m: int, t0: datetime.datetime) -> datetime.datetime:
    return t0 + datetime.timedelta(minutes=m)

def _parse_hhmm(val: str) -> datetime.time:
    hh, mm = str(val).split(':')
    return datetime.time(int(hh), int(mm))

def _generate_work_windows(t_start: datetime.datetime, t_end: datetime.datetime) -> List[Tuple[int,int]]:
    win = []
    cur = t_start
    while cur < t_end:
        if cur.weekday() in WORKDAYS:
            s = datetime.datetime.combine(cur.date(), WORKDAY_START)
            e = datetime.datetime.combine(cur.date(), WORKDAY_END)
            s = max(s, t_start); e = min(e, t_end)
            if s < e:
                win.append((_dt_to_min(s, t_start), _dt_to_min(e, t_start)))
        cur += datetime.timedelta(days=1)
    return win

def _build_tech_windows(technicians: List[Dict[str,Any]], t_start: datetime.datetime, t_end: datetime.datetime) -> Dict[str, List[Tuple[int,int]]]:
    global_by_date: Dict[datetime.date, Tuple[int,int]] = {}
    cur = t_start
    while cur < t_end:
        if cur.weekday() in WORKDAYS:
            s = datetime.datetime.combine(cur.date(), WORKDAY_START)
            e = datetime.datetime.combine(cur.date(), WORKDAY_END)
            s = max(s, t_start); e = min(e, t_end)
            if s < e:
                global_by_date[cur.date()] = (_dt_to_min(s, t_start), _dt_to_min(e, t_start))
        cur += datetime.timedelta(days=1)

    tw: Dict[str, List[Tuple[int,int]]] = defaultdict(list)
    for t in technicians:
        tid = t['tech_id']
        av = t.get('availability')
        if not av:
            tw[tid] = list(global_by_date.values()); continue
        slots: DefaultDict[int, List[Tuple[datetime.time, datetime.time]]] = defaultdict(list)
        for row in av:
            try:
                wd = int(row.get('weekday'))
                s  = _parse_hhmm(str(row.get('start_time')))
                e  = _parse_hhmm(str(row.get('end_time')))
                if 0 <= wd <= 6 and s < e: slots[wd].append((s,e))
            except: pass
        d = t_start
        while d < t_end:
            if d.weekday() in slots:
                for (s,e) in slots[d.weekday()]:
                    S = datetime.datetime.combine(d.date(), s)
                    E = datetime.datetime.combine(d.date(), e)
                    S = max(S, t_start); E = min(E, t_end)
                    if S < E: tw[tid].append((_dt_to_min(S, t_start), _dt_to_min(E, t_start)))
            d += datetime.timedelta(days=1)
        if not tw[tid]: tw[tid] = list(global_by_date.values())
    return tw

# ---------------- Resource helpers ----------------
def _overlaps(a0: int, a1: int, b0: int, b1: int) -> bool:
    return not (a1 <= b0 or a0 >= b1)

def _fits_in_any_window(s: int, e: int, windows: List[Tuple[int,int]]) -> bool:
    return any(s >= ws and e <= we for (ws,we) in windows)

def _intersect_windows(win_sets: List[List[Tuple[int,int]]]) -> List[Tuple[int,int]]:
    if not win_sets: return []
    inter = sorted(win_sets[0])
    for nxt in win_sets[1:]:
        nxt = sorted(nxt)
        i=j=0; out=[]
        while i < len(inter) and j < len(nxt):
            a1,a2 = inter[i]; b1,b2 = nxt[j]
            s, e = max(a1,b1), min(a2,b2)
            if s < e: out.append((s,e))
            if a2 <= b2: i+=1
            else: j+=1
        inter = out
        if not inter: break
    return inter

def _can_place_for_team(start: int, end: int, team: List[str], tech_usage: Dict[str, List[Tuple[int,int]]], tech_windows: Dict[str,List[Tuple[int,int]]]) -> bool:
    for tid in team:
        if tech_windows.get(tid) and not _fits_in_any_window(start, end, tech_windows[tid]):
            return False
        for (s0,s1) in tech_usage.get(tid, []):
            if _overlaps(start, end, s0, s1): return False
    return True

def _greedy_team(required_skills: Set[str], tech_skills: Dict[str, Set[str]], max_team: int=3) -> List[str]:
    rem = set(required_skills); team = []
    pool = list(tech_skills.items())
    while rem and len(team) < max_team:
        best, gain = None, 0
        for tid, skills in pool:
            g = len(rem & skills)
            if g > gain and tid not in team:
                best, gain = tid, g
        if not best: break
        team.append(best); rem -= tech_skills[best]
    return team if not rem else []

# ---------------- GA (priority + greedy decoder) ----------------
class _GA:
    def __init__(self, jobs, technicians, equipment, t_start, t_end, tech_windows, step_minutes=15):
        self.jobs = jobs; self.techs = technicians; self.equipment = equipment
        self.t_start = t_start; self.t_end = t_end; self.t0 = t_start
        self.win_global = _generate_work_windows(t_start, t_end)
        self.tech_windows = tech_windows; self.step = step_minutes
        self.tech_skills: Dict[str, Set[str]] = {t['tech_id']: set(map(str, t.get('skills', []))) for t in technicians}
        self.jobs_by_id = {j['job_id']: j for j in jobs}

    def _new_individual(self) -> List[str]:
        order = [j['job_id'] for j in self.jobs]; random.shuffle(order); return order

    def _decode(self, order: List[str]) -> Tuple[List[Dict[str,Any]], int]:
        schedule: List[Dict[str,Any]] = []
        tech_usage: Dict[str, List[Tuple[int,int]]] = defaultdict(list)
        equip_usage: Dict[str, List[Tuple[int,int]]] = defaultdict(list)

        for jid in order:
            job = self.jobs_by_id[jid]
            dur_min = int(float(job['duration']) * 60)
            req = set(map(str, job.get('required_skills', [])))
            team = _greedy_team(req, self.tech_skills, max_team=3)
            if not team:  # cannot staff
                continue

            sets = [self.tech_windows.get(t, self.win_global) for t in team]
            inter = _intersect_windows(sets)
            if not inter:  # no common windows
                continue

            placed = False
            for (ws,we) in inter:
                if we - ws < dur_min: continue
                start = ws
                while start + dur_min <= we:
                    end = start + dur_min
                    # equipment no-overlap
                    if any(_overlaps(start, end, s0, s1) for (s0,s1) in equip_usage.get(job['equipment_id'], [])):
                        start += self.step; continue
                    if _can_place_for_team(start, end, team, tech_usage, self.tech_windows):
                        equip_usage[job['equipment_id']].append((start, end))
                        for tid in team: tech_usage[tid].append((start, end))
                        schedule.append({
                            'job_id': jid,
                            'equipment_id': job['equipment_id'],
                            'scheduled_start_time': _min_to_dt(start, self.t0),
                            'scheduled_end_time':   _min_to_dt(end,   self.t0),
                            'assigned_technicians': list(team)
                        })
                        placed = True
                        break
                    start += self.step
                if placed: break

        unscheduled = len(self.jobs) - len(schedule)

        if CHECK_PRECEDENCE and schedule:
            sched_by_id = {s['job_id']: s for s in schedule}
            for j in self.jobs:
                if 'precedence' in j and j['job_id'] in sched_by_id:
                    s0 = _dt_to_min(sched_by_id[j['job_id']]['scheduled_start_time'], self.t0)
                    for pred in j.get('precedence', []):
                        if pred in sched_by_id:
                            p1 = _dt_to_min(sched_by_id[pred]['scheduled_end_time'], self.t0)
                            if s0 < p1:
                                schedule = [x for x in schedule if x['job_id'] != j['job_id']]
                                unscheduled += 1
                                break
        return schedule, unscheduled

    def _fitness(self, order: List[str]) -> float:
        schedule, uns = self._decode(order)
        if not schedule: return float('inf')
        start_min = min(_dt_to_min(s['scheduled_start_time'], self.t0) for s in schedule)
        end_min   = max(_dt_to_min(s['scheduled_end_time'],   self.t0) for s in schedule)
        makespan_h = (end_min - start_min) / 60.0
        return uns * 1e6 + makespan_h + 0.01 * sum(len(s['assigned_technicians']) for s in schedule)

    def optimize(self) -> List[Dict[str,Any]]:
        pop = [self._new_individual() for _ in range(POP_SIZE)]
        best = min(pop, key=self._fitness); best_score = self._fitness(best); stall = 0
        for _ in range(GENERATIONS):
            new_pop = []
            while len(new_pop) < POP_SIZE:
                p1 = min(random.sample(pop, min(TOURN_SIZE, len(pop))), key=self._fitness)
                p2 = min(random.sample(pop, min(TOURN_SIZE, len(pop))), key=self._fitness)
                # OX crossover
                if random.random() <= CROSS_RATE and len(p1) >= 2:
                    a, b = sorted(random.sample(range(len(p1)), 2))
                    def ox(pa, pb):
                        child = [None]*len(pa); child[a:b] = pa[a:b]
                        fill = [x for x in pb if x not in child]; idx=0
                        for i in range(len(pa)):
                            if child[i] is None: child[i] = fill[idx]; idx += 1
                        return child
                    c1, c2 = ox(p1,p2), ox(p2,p1)
                else:
                    c1, c2 = p1[:], p2[:]
                # swap mutation
                if random.random() < MUT_RATE and len(c1) >= 2:
                    i,j = random.sample(range(len(c1)), 2); c1[i],c1[j] = c1[j],c1[i]
                if random.random() < MUT_RATE and len(c2) >= 2:
                    i,j = random.sample(range(len(c2)), 2); c2[i],c2[j] = c2[j],c2[i]
                new_pop.extend([c1,c2])
            pop = new_pop[:POP_SIZE]
            cur = min(pop, key=self._fitness); cur_score = self._fitness(cur)
            if cur_score + 1e-9 < best_score: best, best_score, stall = cur, cur_score, 0
            else:
                stall += 1
                if stall >= NO_IMPROVE_EARLY_STOP: break
        schedule, _ = self._decode(best)
        return schedule

# ---------------- Public entry for app.py ----------------
def run(data: Dict[str, Any], constraints: Dict[str, Any]):
    """
    Input:
      data: dict from DB loader (jobs, technicians, equipment, tools, materials, t_start, t_end)
      constraints: dict from form (workday_start, workday_end)
    Output:
      (schedule, unscheduled) — times are datetime objects (DB-friendly)
    """
    global WORKDAY_START, WORKDAY_END
    if constraints.get("workday_start"): WORKDAY_START = _parse_hhmm(constraints["workday_start"])
    if constraints.get("workday_end"):   WORKDAY_END   = _parse_hhmm(constraints["workday_end"])

    t_start = datetime.datetime.fromisoformat(data.get('t_start', '2025-07-01T08:00:00'))
    t_end   = datetime.datetime.fromisoformat(data.get('t_end',   '2025-07-07T18:00:00'))

    jobs_all = [j for j in data.get('jobs', []) if j.get('status', 'PENDING') == 'PENDING']
    techs    = data.get('technicians', [])
    equip    = data.get('equipment', [])
    tools    = data.get('tools', [])
    mats     = data.get('materials', [])

    # ---------- Prechecks → unscheduled + feasible ----------
    tool_caps = {t['tool_id']: int(t.get('quantity', 0)) for t in tools}
    mat_caps  = {m['material_id']: int(m.get('quantity', 0)) for m in mats}
    day_len   = (
        datetime.datetime.combine(datetime.date(2000,1,1), WORKDAY_END) -
        datetime.datetime.combine(datetime.date(2000,1,1), WORKDAY_START)
    ).total_seconds() / 3600.0

    skill_to_techs: DefaultDict[str, List[str]] = defaultdict(list)
    for t in techs:
        for s in t.get('skills', []):
            skill_to_techs[str(s)].append(t['tech_id'])

    feasible, unscheduled = [], []
    for j in jobs_all:
        reasons = []
        for req in j.get('required_tools', []):
            if int(req.get('quantity',0)) > tool_caps.get(req['tool_id'],0):
                reasons.append(f"Needs {req['quantity']} of tool {req['tool_id']}")
        for req in j.get('required_materials', []):
            if int(req.get('quantity',0)) > mat_caps.get(req['material_id'],0):
                reasons.append(f"Needs {req['quantity']} of material {req['material_id']}")
        for s in set(map(str, j.get('required_skills', []))):
            if not skill_to_techs.get(s):
                reasons.append(f"No technician has required skill '{s}'")
        if float(j.get('duration',0)) > day_len:
            reasons.append("Duration exceeds single workday (no split)")
        if reasons: unscheduled.append({'job_id': j['job_id'], 'reason': reasons})
        else: feasible.append(j)

    if not feasible:
        return [], unscheduled

    # ---------- Run decoder-based optimizer ----------
    tech_windows = _build_tech_windows(techs, t_start, t_end)
    solver = _GA(feasible, techs, equip, t_start, t_end, tech_windows, step_minutes=STEP_MINUTES)
    schedule = solver.optimize()  # schedule uses datetime objects already

    return schedule, unscheduled
