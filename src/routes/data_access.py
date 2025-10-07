# src/routes/data_access.py
from typing import Dict, Any
from models import (
    db,
    RouteNode,
    RouteSegment,
    RouteLocomotive,
    RouteCargo,
    RouteNodeAvailability,
    RouteSegmentAvailability,
    RouteCorridorNode,
    RouteCorridorSegment,
)

def load_data(constraints: Dict[str, Any]) -> Dict[str, Any]:
    """
    Data loader used by the runner/solver.

    If constraints['corridor_code'] is set:
      - nodes, segments are strictly limited to that corridor
      - locomotives are kept only if home_depot OR current_location is in the corridor nodes
      - cargo is kept only if BOTH origin AND destination are in the corridor nodes (strict)

    If corridor_code is empty/None:
      - full network is loaded (current behavior)

    Availability rows are always loaded (solver will decide whether to ignore).
    """

    # ----------------------------
    # Horizon & workday passthrough
    # ----------------------------
    horizon = {
        "start": constraints.get("t_start"),
        "end":   constraints.get("t_end"),
    }
    workday = {
        "start": constraints.get("workday_start"),  # fix: your form uses workday_start/workday_end
        "end":   constraints.get("workday_end"),
    }

    # ----------------------------
    # Corridor scope (optional)
    # ----------------------------
    corridor_code = (constraints.get("corridor_code") or "").strip()
    corridor_node_ids: set[str] | None = None
    corridor_seg_ids: set[str] | None = None

    if corridor_code:
        corridor_node_ids = {
            row.node_id for row in
            db.session.query(RouteCorridorNode.node_id)
            .filter_by(corridor_code=corridor_code)
            .all()
        }
        corridor_seg_ids = {
            row.segment_id for row in
            db.session.query(RouteCorridorSegment.segment_id)
            .filter_by(corridor_code=corridor_code)
            .all()
        }

    # ----------------------------
    # Nodes
    # ----------------------------
    q_nodes = db.session.query(RouteNode)
    if corridor_node_ids is not None:
        if corridor_node_ids:
            q_nodes = q_nodes.filter(RouteNode.node_id.in_(list(corridor_node_ids)))
        else:
            q_nodes = q_nodes.filter(False)  # empty corridor → no nodes
    nodes = q_nodes.all()

    # ----------------------------
    # Segments
    # ----------------------------
    q_segs = db.session.query(RouteSegment)
    if corridor_seg_ids is not None:
        if corridor_seg_ids:
            q_segs = q_segs.filter(RouteSegment.segment_id.in_(list(corridor_seg_ids)))
        else:
            q_segs = q_segs.filter(False)
    segments = q_segs.all()

    # ----------------------------
    # Locomotives
    # keep only those that live inside the corridor footprint
    # (home_depot OR current_location inside corridor nodes)
    # ----------------------------
    q_locos = db.session.query(RouteLocomotive)
    locomotives_all = q_locos.all()
    if corridor_node_ids is None:
        locomotives = locomotives_all
    else:
        locomotives = []
        for l in locomotives_all:
            home = getattr(l, "home_depot", None)
            cur  = getattr(l, "current_location", None)
            if home in corridor_node_ids or cur in corridor_node_ids:
                locomotives.append(l)

    # ----------------------------
    # Cargo (STRICT)
    # keep only if BOTH origin AND destination are corridor nodes
    # ----------------------------
    q_cargo = db.session.query(RouteCargo)
    cargo_all = q_cargo.all()
    if corridor_node_ids is None:
        cargo = cargo_all
    else:
        cargo = []
        for g in cargo_all:
            o = getattr(g, "origin_node", None)
            d = getattr(g, "destination_node", None)
            if (o in corridor_node_ids) and (d in corridor_node_ids):
                cargo.append(g)

    # ----------------------------
    # Availability (always loaded)
    # ----------------------------
    node_availability = db.session.query(RouteNodeAvailability).all()
    segment_availability = db.session.query(RouteSegmentAvailability).all()

    # ----------------------------
    # Package & return
    # ----------------------------
    return {
        "horizon": horizon,
        "workday": workday,
        "constraints": constraints,
        "corridor_code": corridor_code or None,
        "nodes": nodes,
        "segments": segments,
        "locomotives": locomotives,
        "cargo": cargo,
        "node_availability": node_availability,
        "segment_availability": segment_availability,
    }
