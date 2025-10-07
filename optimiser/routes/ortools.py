# optimiser/routes/ortools.py
# Detailed, actionable UNSCHEDULED reasons (corridor/closures/disruptions/electrification/speed).
# See inline comments for examples.

from __future__ import annotations
from typing import Dict, Any, List, Tuple, Optional, Set
from math import inf
from datetime import datetime, timedelta

def _get(o, name, default=None):
    if hasattr(o, name):
        return getattr(o, name)
    if isinstance(o, dict):
        return o.get(name, default)
    return default

def _parse_iso(ts) -> Optional[datetime]:
    if not ts:
        return None
    if isinstance(ts, datetime):
        return ts
    try:
        s = str(ts)
        if " " in s and "T" not in s:
            s = s.replace(" ", "T")
        return datetime.fromisoformat(s)
    except Exception:
        return None

def _row_start_end(row) -> Tuple[Optional[datetime], Optional[datetime]]:
    st = _get(row, "start_time"); et = _get(row, "end_time")
    if st is None and et is None:
        st = _get(row, "start_ts"); et = _get(row, "end_ts")
    return _parse_iso(st), _parse_iso(et)

def _overlaps(a_start: Optional[datetime], a_end: Optional[datetime],
              b_start: Optional[datetime], b_end: Optional[datetime]) -> bool:
    a0 = a_start or datetime.min
    a1 = a_end   or datetime.max
    b0 = b_start or datetime.min
    b1 = b_end   or datetime.max
    return (a0 <= b1) and (b0 <= a1)

def _compute_closed_sets_with_reasons(
    segments,
    node_avail_rows,
    seg_avail_rows,
    constraints: Dict[str, Any],
    horizon_start: Optional[datetime],
    horizon_end: Optional[datetime],
):
    ignore_node_unavail = bool(constraints.get("ignore_node_unavailability"))
    ignore_seg_unavail  = bool(constraints.get("ignore_segment_unavailability"))
    ignore_disruptions  = bool(constraints.get("ignore_disruptions"))

    closed_nodes: Set[str] = set()
    closed_segs: Set[str]  = set()
    reasons_nodes: Dict[str, List[str]] = {}
    reasons_segs:  Dict[str, List[str]] = {}

    if not ignore_node_unavail:
        for row in (node_avail_rows or []):
            st, et = _row_start_end(row)
            if _overlaps(st, et, horizon_start, horizon_end):
                nid = str(_get(row, "node_id"))
                if nid:
                    closed_nodes.add(nid)
                    reasons_nodes.setdefault(nid, []).append(
                        f"node availability overlap ({st} -> {et})"
                    )

    for s in (segments or []):
        sid = str(_get(s, "segment_id"))
        if not ignore_disruptions and bool(_get(s, "disruption_flag", False)):
            closed_segs.add(sid)
            reasons_segs.setdefault(sid, []).append("segment disrupted (disruption_flag=True)")

    if not ignore_seg_unavail:
        for row in (seg_avail_rows or []):
            st, et = _row_start_end(row)
            if _overlaps(st, et, horizon_start, horizon_end):
                sid = str(_get(row, "segment_id"))
                if sid:
                    closed_segs.add(sid)
                    reasons_segs.setdefault(sid, []).append(
                        f"segment availability overlap ({st} -> {et})"
                    )

    return closed_nodes, closed_segs, reasons_nodes, reasons_segs

def _filter_segments_for_scope(
    segments,
    corridor_allowed_nodes: Optional[Set[str]],
    closed_nodes: Set[str],
    closed_segs: Set[str],
    constraints: Dict[str, Any],
):
    usable = []
    pruned_reasons: Dict[str, List[str]] = {}
    for s in (segments or []):
        sid = str(_get(s, "segment_id"))
        u = str(_get(s, "origin_node"))
        v = str(_get(s, "destination_node"))

        if corridor_allowed_nodes is not None:
            if (u not in corridor_allowed_nodes) or (v not in corridor_allowed_nodes):
                pruned_reasons.setdefault(sid, []).append(
                    f"segment excluded by corridor mapping (nodes {u}->{v})"
                )
                continue

        if u in closed_nodes:
            pruned_reasons.setdefault(sid, []).append(f"origin node closed ({u})")
            continue
        if v in closed_nodes:
            pruned_reasons.setdefault(sid, []).append(f"destination node closed ({v})")
            continue

        if sid in closed_segs:
            pruned_reasons.setdefault(sid, []).append("segment closed/disrupted")
            continue

        usable.append(s)
    return usable, pruned_reasons

def _estimate_loco_cost_per_km(locomotives) -> float:
    vals = []
    for l in (locomotives or []):
        v = _get(l, "operating_cost_per_km")
        try:
            v = float(v)
        except Exception:
            v = None
        if v and v > 0:
            vals.append(v)
    return min(vals) if vals else 0.0

def _build_graph(segments, objective: str, est_loco_cost_per_km: float) -> Dict[str, List[dict]]:
    use_cost = (objective == "cost")
    g: Dict[str, List[dict]] = {}
    for s in segments:
        u = _get(s, "origin_node")
        v = _get(s, "destination_node")
        dist = float(_get(s, "distance_km", 0) or 0.0)
        speed = float(_get(s, "speed_limit_kph", 0) or 0.0)
        time_hr = inf if (not speed or speed <= 0) else (dist / speed)
        access = float(_get(s, "access_charge_per_km", 0) or 0.0)
        weight = time_hr if not use_cost else dist * (access + est_loco_cost_per_km)

        fwd = {"segment": s, "to": str(v), "time_hr": time_hr, "weight": weight, "rev": False}
        rev = {"segment": s, "to": str(u), "time_hr": time_hr, "weight": weight, "rev": True}
        g.setdefault(str(u), []).append(fwd)
        g.setdefault(str(v), []).append(rev)
    return g

def _collect_zero_speed_segments(graph: Dict[str, List[dict]]) -> List[str]:
    zero = set()
    for edges in graph.values():
        for e in edges:
            if e.get("time_hr") in (None, inf):
                seg_id = str(_get(e["segment"], "segment_id"))
                zero.add(seg_id)
    return sorted(zero)

def _shortest_path(graph: Dict[str, List[dict]], src: str, dst: str, use_cost: bool) -> Tuple[float, List[dict]]:
    key = "weight" if use_cost else "time_hr"
    dist: Dict[str, float] = {}
    prev: Dict[str, Tuple[str, dict]] = {}
    unv = set(graph.keys())
    if dst not in unv: unv.add(dst)
    for u in unv: dist[u] = inf
    dist[src] = 0.0
    for u, edges in graph.items():
        for e in edges:
            v = e["to"]
            if v not in dist:
                dist[v] = inf
                unv.add(v)
    while unv:
        u = min(unv, key=lambda n: dist.get(n, inf))
        unv.remove(u)
        if dist[u] == inf: break
        if u == dst: break
        for e in graph.get(u, []):
            v = e["to"]
            alt = dist[u] + (e.get(key, inf))
            if alt < dist.get(v, inf):
                dist[v] = alt
                prev[v] = (u, e)
    if dist.get(dst, inf) == inf:
        return inf, []
    path = []
    cur = dst
    while cur != src:
        pu, pe = prev[cur]
        path.append(pe)
        cur = pu
    path.reverse()
    return dist[dst], path

def _segment_electrifications(path_edges: List[dict]) -> set:
    types = set()
    for e in path_edges:
        seg = e["segment"]
        t = _get(seg, "electrification_type")
        if t: types.add(str(t))
    return types

def _loco_can_run_path(loco, path_edges: List[dict], constraints: Dict[str, Any]) -> bool:
    if constraints.get("ignore_electrification_match"):
        return True
    loco_type = str(_get(loco, "type"))
    if loco_type.lower() == "diesel":
        return True
    seg_types = _segment_electrifications(path_edges)
    return seg_types <= {loco_type}

def _loco_capacity_ok(loco, cargo, constraints: Dict[str, Any]) -> bool:
    if constraints.get("ignore_loco_capacity"):
        return True
    haul = float(_get(loco, "haulage_capacity_tons", 0) or 0.0)
    mwag = int(_get(loco, "max_wagons", 0) or 0)
    cwt  = float(_get(cargo, "cargo_weight_tons", 0) or 0.0)
    wag  = int(_get(cargo, "wagons_required", 0) or 0)
    return (cwt <= haul) and (wag <= mwag if mwag else True)

def _loco_status_ok(loco, constraints: Dict[str, Any]) -> bool:
    if constraints.get("ignore_loco_status"):
        return True
    return str(_get(loco, "availability_status", "available")).lower() == "available"

def _diagnose_loco_failures(locomotives, cargo, path_edges, constraints):
    counts = {"status": 0, "capacity": 0, "electrification": 0}
    for loco in (locomotives or []):
        if not _loco_status_ok(loco, constraints):
            counts["status"] += 1
            continue
        if not _loco_capacity_ok(loco, cargo, constraints):
            counts["capacity"] += 1
            continue
        if not _loco_can_run_path(loco, path_edges, constraints):
            counts["electrification"] += 1
            continue
    reasons = []
    if counts["status"]:
        reasons.append("no available locomotive (status)")
    if counts["capacity"]:
        reasons.append("no locomotive with sufficient capacity")
    if counts["electrification"]:
        reasons.append("no locomotive matching electrification")
    if not any(counts.values()):
        reasons.append("no feasible locomotive (unknown filter)")
    return reasons

def _pick_loco_for_path(locomotives, cargo, path_edges: List[dict], constraints: Dict[str, Any]):
    origin = _get(cargo, "origin_node")
    feasible = []
    for loco in locomotives:
        if not _loco_status_ok(loco, constraints): continue
        if not _loco_capacity_ok(loco, cargo, constraints): continue
        if not _loco_can_run_path(loco, path_edges, constraints): continue
        feasible.append(loco)
    if not feasible:
        return None
    for loco in feasible:
        if str(_get(loco, "current_location")) == str(origin):
            return loco
    return feasible[0]

def _filter_graph_for_cargo(base_graph: Dict[str, List[dict]], cargo, constraints: Dict[str, Any]) -> Dict[str, List[dict]]:
    must_elec = bool(_get(cargo, "must_use_electric", False))
    ignore_elec = bool(constraints.get("ignore_electrification_match"))
    g: Dict[str, List[dict]] = {}
    for u, edges in base_graph.items():
        kept = []
        for e in edges:
            seg = e["segment"]
            seg_elec = str(_get(seg, "electrification_type") or "")
            if must_elec and not ignore_elec and seg_elec.lower() == "diesel":
                kept = None; break
            if kept is not None:
                kept.append(e)
        if kept:
            g[u] = kept
    return g

def _headway_minutes(seg_row) -> float:
    val = _get(seg_row, "headway_min", 0) or 0
    try:
        return float(val)
    except Exception:
        return 0.0

def _path_to_legs(path_edges: List[dict], depart_ts: datetime,
                  seg_free_after: dict | None = None,
                  enforce_headway: bool = True):
    if seg_free_after is None:
        seg_free_after = {}
    legs = []
    now = depart_ts
    total_dist = 0.0
    total_time = 0.0
    for e in path_edges:
        seg = e["segment"]
        seg_id = _get(seg, "segment_id")
        u = _get(seg, "origin_node")
        v = _get(seg, "destination_node")
        dist = float(_get(seg, "distance_km", 0) or 0.0)
        speed = float(_get(seg, "speed_limit_kph", 0) or 0.0)
        headway_min = _headway_minutes(seg)

        depart = now
        if enforce_headway:
            busy_until = seg_free_after.get(seg_id)
            if busy_until:
                depart = max(depart, busy_until)

        hours = (dist / speed) if (speed and speed > 0) else 0.0
        arrive = depart + timedelta(hours=hours)

        legs.append({
            "segment_id": seg_id,
            "from_node": u,
            "to_node": v,
            "depart_ts": depart,
            "arrive_ts": arrive,
            "distance_km": dist,
        })

        total_dist += dist
        total_time += hours

        if enforce_headway and headway_min and headway_min > 0:
            seg_free_after[seg_id] = arrive + timedelta(minutes=headway_min)
        else:
            seg_free_after[seg_id] = arrive

        now = arrive

    return legs, total_dist, total_time, now

def _path_nodes(path_edges):
    nodes = []
    for i, e in enumerate(path_edges):
        seg = e["segment"]
        u = str(_get(seg, "origin_node"))
        v = str(_get(seg, "destination_node"))
        if i == 0:
            nodes.append(u)
        nodes.append(v)
    return nodes

def _diesel_range_ok(loco, path_edges, node_lookup, constraints):
    if constraints.get("ignore_loco_range"):
        return True, None
    if str(_get(loco, "type")).lower() != "diesel":
        return True, None
    rng = _get(loco, "range_km")
    if not rng or float(rng) <= 0:
        return True, None
    total_dist = sum(float(_get(e["segment"], "distance_km", 0) or 0.0) for e in path_edges)
    if total_dist <= float(rng):
        return True, None
    for nid in _path_nodes(path_edges):
        n = node_lookup.get(str(nid))
        if n and bool(_get(n, "has_refuel", False)):
            return True, None
    return False, f"needs refuel stop (> range_km {rng})"

def run(data: Dict[str, Any], constraints: Dict[str, Any]):
    segments = data.get("segments") or []
    locomotives = data.get("locomotives") or []
    cargoes = data.get("cargo") or []
    node_avail_rows = data.get("node_availability") or []
    seg_avail_rows  = data.get("segment_availability") or []
    corridor_nodes  = set(str(n.node_id) for n in (data.get("corridor_nodes") or [])) if data.get("corridor_nodes") else None

    nodes = data.get("nodes") or []
    node_lookup = { str(_get(n, "node_id")): n for n in nodes }

    horizon = data.get("horizon") or {}
    t_start = _parse_iso(horizon.get("start"))
    t_end   = _parse_iso(horizon.get("end"))
    global_depart_base = t_start or datetime.now()

    closed_nodes, closed_segs, node_close_reasons, seg_close_reasons = _compute_closed_sets_with_reasons(
        segments=segments,
        node_avail_rows=node_avail_rows,
        seg_avail_rows=seg_avail_rows,
        constraints=constraints,
        horizon_start=t_start,
        horizon_end=t_end,
    )

    usable_segments, pruned_segment_reasons = _filter_segments_for_scope(
        segments=segments,
        corridor_allowed_nodes=corridor_nodes,
        closed_nodes=closed_nodes,
        closed_segs=closed_segs,
        constraints=constraints,
    )

    objective = str(constraints.get("objective") or "time").lower()
    est_loco_cost_per_km = _estimate_loco_cost_per_km(locomotives)
    base_graph = _build_graph(usable_segments, objective, est_loco_cost_per_km)
    use_cost = (objective == "cost")

    schedule = []
    unscheduled = []
    ignore_ready_due = bool(constraints.get("ignore_cargo_time_windows"))
    seg_free_after: dict = {}

    base_nodes = set(base_graph.keys()) | {e["to"] for edges in base_graph.values() for e in edges}

    for c in cargoes:
        cid = _get(c, "cargo_id")
        origin = str(_get(c, "origin_node"))
        dest   = str(_get(c, "destination_node"))
        reasons = []

        if not origin or not dest:
            reasons.append("missing origin/destination")
            unscheduled.append({"cargo_id": cid, "reasons": reasons})
            continue

        if origin not in base_nodes:
            detail = []
            if corridor_nodes is not None and origin not in corridor_nodes:
                detail.append("excluded by corridor mapping")
            if origin in closed_nodes:
                rs = "; ".join(node_close_reasons.get(origin, []))
                detail.append(f"closed by node availability ({rs})")
            if not detail:
                detail.append("no usable segments from/to origin after filtering")
            reasons.append(f"origin not in scoped network ({origin}: " + ", ".join(detail) + ")")
            unscheduled.append({"cargo_id": cid, "reasons": reasons})
            continue

        if dest not in base_nodes:
            detail = []
            if corridor_nodes is not None and dest not in corridor_nodes:
                detail.append("excluded by corridor mapping")
            if dest in closed_nodes:
                rs = "; ".join(node_close_reasons.get(dest, []))
                detail.append(f"closed by node availability ({rs})")
            if not detail:
                detail.append("no usable segments to reach destination after filtering")
            reasons.append(f"destination not in scoped network ({dest}: " + ", ".join(detail) + ")")
            unscheduled.append({"cargo_id": cid, "reasons": reasons})
            continue

        if origin == dest:
            reasons.append("origin equals destination")
            unscheduled.append({"cargo_id": cid, "reasons": reasons})
            continue

        ready_ts = _parse_iso(_get(c, "ready_time"))
        due_ts   = _parse_iso(_get(c, "due_time"))
        depart_base = global_depart_base
        if not ignore_ready_due and ready_ts:
            if t_end and ready_ts > t_end:
                reasons.append("ready after horizon")
                unscheduled.append({"cargo_id": cid, "reasons": reasons})
                continue
            depart_base = max(global_depart_base, ready_ts)

        g = _filter_graph_for_cargo(base_graph, c, constraints)

        total_weight, path_edges = _shortest_path(g, origin, dest, use_cost)
        if total_weight == inf or not path_edges:
            culprit_msgs = []
            for s in (segments or []):
                sid = str(_get(s, "segment_id"))
                u = str(_get(s, "origin_node"))
                v = str(_get(s, "destination_node"))
                if u == origin or v == origin or u == dest or v == dest:
                    if sid in pruned_segment_reasons:
                        msg = "; ".join(pruned_segment_reasons.get(sid, []))
                        culprit_msgs.append(f"{sid}: {msg}")
                    if sid in seg_close_reasons:
                        msg = "; ".join(seg_close_reasons.get(sid, []))
                        culprit_msgs.append(f"{sid}: {msg}")
            if culprit_msgs:
                reasons.append("disconnected in scoped network due to: " + " | ".join(sorted(set(culprit_msgs))))
            else:
                zero_ids = _collect_zero_speed_segments(base_graph)
                if zero_ids:
                    reasons.append("zero/unknown speed on required edges: " + ", ".join(zero_ids))
                else:
                    reasons.append("filtered by electrification policy or no connecting segments remain")
            unscheduled.append({"cargo_id": cid, "reasons": reasons})
            continue

        loco = _pick_loco_for_path(locomotives, c, path_edges, constraints)
        if not loco:
            reasons.extend(_diagnose_loco_failures(locomotives, c, path_edges, constraints))
            unscheduled.append({"cargo_id": cid, "reasons": reasons})
            continue

        ok_range, range_reason = _diesel_range_ok(loco, path_edges, node_lookup, constraints)
        if not ok_range:
            reasons.append(range_reason or "range/refuel constraint")
            unscheduled.append({"cargo_id": cid, "reasons": reasons})
            continue

        enforce_headway = not bool(constraints.get("ignore_single_track_headway"))
        legs, total_dist, total_time, final_arrival = _path_to_legs(
            path_edges, depart_base, seg_free_after=seg_free_after, enforce_headway=enforce_headway
        )

        if not ignore_ready_due and due_ts and final_arrival > due_ts:
            reasons.append("late vs due_time")
            unscheduled.append({"cargo_id": cid, "reasons": reasons})
            continue

        loco_cost_km = float(_get(loco, "operating_cost_per_km", 0) or 0.0)
        total_access = sum(float(_get(e["segment"], "access_charge_per_km", 0) or 0.0) * float(_get(e["segment"], "distance_km", 0) or 0.0) for e in path_edges)
        total_oper  = total_dist * loco_cost_km
        total_cost  = total_access + total_oper

        schedule.append({
            "cargo_id": cid,
            "loco_id": _get(loco, "loco_id"),
            "depart_ts": depart_base,
            "arrive_ts": final_arrival,
            "total_distance_km": total_dist,
            "travel_time_hours": total_time,
            "objective": objective,
            "objective_weight": float(total_weight),
            "total_cost": total_cost,
            "legs": legs,
        })

    return schedule, unscheduled
