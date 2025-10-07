from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func, event
from sqlalchemy.orm import Session

"""
====================================================
 Transnet Route & Crew Optimization — Data Models
----------------------------------------------------
This file defines all SQLAlchemy ORM models used by
the application, grouped by feature area and with
clear comments to guide seeding and migrations.

Key additions in this version:
  • Corridor master & membership tables
  • Support for 50kV AC in segments/locomotives/crew-qual
  • Helpful notes where public codes (NODE/SEGM/LOCO/...) are
    expected when seeding via raw SQL (no ORM listeners)
  • Optional corridor tags on RouteLocomotive / RouteCargo
  • Optional corridor scoping on RouteRun
====================================================
"""

db = SQLAlchemy()


# ==================================================
# Core reference tables
# ==================================================

class Equipment(db.Model):
    __tablename__ = "equipment"
    equipment_id = db.Column(db.String(10), primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    priority = db.Column(db.Integer)

    def __repr__(self):
        return f"<Equipment {self.equipment_id}>"


class Skill(db.Model):
    __tablename__ = "skills"
    skill = db.Column(db.String(50), primary_key=True)

    def __repr__(self):
        return f"<Skill {self.skill}>"


class Tool(db.Model):
    __tablename__ = "tools"
    tool_id = db.Column(db.String(10), primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    quantity = db.Column(db.Integer)

    def __repr__(self):
        return f"<Tool {self.tool_id}>"


class Material(db.Model):
    __tablename__ = "materials"
    material_id = db.Column(db.String(10), primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    quantity = db.Column(db.Integer)

    def __repr__(self):
        return f"<Material {self.material_id}>"


# ==================================================
# Technicians & availability
# ==================================================

class Technician(db.Model):
    __tablename__ = "technicians"
    tech_id = db.Column(db.String(10), primary_key=True)
    name = db.Column(db.String(100), nullable=False)

    email = db.Column(db.String(100))
    phone_number = db.Column(db.String(20))
    hourly_rate = db.Column(db.Float, default=0.0)

    # relationships expected by routes
    skills = db.relationship(
        "TechnicianSkill",
        backref="technician",
        cascade="all, delete-orphan",
    )
    availability = db.relationship(
        "TechnicianAvailability",
        backref="technician",
        cascade="all, delete-orphan",
        lazy="dynamic",
        order_by="TechnicianAvailability.weekday",
    )

    def __repr__(self):
        return f"<Technician {self.tech_id}: {self.name}>"


class TechnicianAvailability(db.Model):
    __tablename__ = "technician_availability"

    id = db.Column(db.Integer, primary_key=True)
    technician_id = db.Column(
        db.String(10),
        db.ForeignKey("technicians.tech_id", ondelete="CASCADE"),
        nullable=False,
    )
    # 0=Mon … 6=Sun
    weekday = db.Column(db.SmallInteger, nullable=False)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)

    __table_args__ = (
        db.CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_avail_weekday_range"),
        db.CheckConstraint("start_time <> end_time", name="ck_avail_time_non_equal"),
        db.UniqueConstraint(
            "technician_id", "weekday", "start_time", "end_time", name="uq_avail_slot"
        ),
        db.Index("ix_avail_tech_weekday", "technician_id", "weekday"),
    )


class TechnicianSkill(db.Model):
    __tablename__ = "technician_skills"
    tech_id = db.Column(
        db.String(10),
        db.ForeignKey("technicians.tech_id", ondelete="CASCADE"),
        primary_key=True,
    )
    skill = db.Column(
        db.String(50),
        db.ForeignKey("skills.skill"),
        primary_key=True,
    )

    def __repr__(self):
        return f"<TechnicianSkill {self.tech_id}:{self.skill}>"


# ==================================================
# Jobs & link tables
# ==================================================

class Job(db.Model):
    __tablename__ = "jobs"

    job_id = db.Column(db.String(10), primary_key=True)
    description = db.Column(db.Text, nullable=False)
    duration = db.Column(db.Integer, nullable=False)  # hours
    equipment_id = db.Column(
        db.String(10), db.ForeignKey("equipment.equipment_id"), nullable=False
    )
    status = db.Column(db.String(20), nullable=False, server_default="PENDING")
    status_changed_at = db.Column(
        db.DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships the routes rely on
    equipment = db.relationship("Equipment", backref="jobs")
    skills = db.relationship("JobSkill", backref="job", cascade="all, delete-orphan")
    tools = db.relationship("JobTool", backref="job", cascade="all, delete-orphan")
    materials = db.relationship(
        "JobMaterial", backref="job", cascade="all, delete-orphan"
    )

    # Precedence (job -> precedes other jobs)
    precedes = db.relationship(
        "JobPrecedence",
        foreign_keys="JobPrecedence.job_id",
        backref="job",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    preceded_by = db.relationship(
        "JobPrecedence",
        foreign_keys="JobPrecedence.precedes_job_id",
        backref="precedes_job",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self):
        return f"<Job {self.job_id}>"


class JobSkill(db.Model):
    __tablename__ = "jobs_skills"  # note plural table name used by original/forms
    job_id = db.Column(db.String(10), db.ForeignKey("jobs.job_id"), primary_key=True)
    skill = db.Column(db.String(50), primary_key=True)

    def __repr__(self):
        return f"<JobSkill {self.job_id}:{self.skill}>"


class JobTool(db.Model):
    __tablename__ = "jobs_tools"
    job_id = db.Column(db.String(10), db.ForeignKey("jobs.job_id"), primary_key=True)
    tool_id = db.Column(db.String(10), db.ForeignKey("tools.tool_id"), primary_key=True)
    quantity = db.Column(db.Integer, nullable=False)

    def __repr__(self):
        return f"<JobTool {self.job_id}:{self.tool_id} x{self.quantity}>"


class JobMaterial(db.Model):
    __tablename__ = "jobs_materials"
    job_id = db.Column(db.String(10), db.ForeignKey("jobs.job_id"), primary_key=True)
    material_id = db.Column(
        db.String(10), db.ForeignKey("materials.material_id"), primary_key=True
    )
    quantity = db.Column(db.Integer, nullable=False)

    def __repr__(self):
        return f"<JobMaterial {self.job_id}:{self.material_id} x{self.quantity}>"


class JobPrecedence(db.Model):
    __tablename__ = "jobs_precedence"  # must match app.py raw SQL
    job_id = db.Column(db.String(10), db.ForeignKey("jobs.job_id"), primary_key=True)
    precedes_job_id = db.Column(
        db.String(10), db.ForeignKey("jobs.job_id"), primary_key=True
    )

    def __repr__(self):
        return f"<JobPrecedence {self.job_id} -> {self.precedes_job_id}>"


# ==================================================
# Results layer (constraints → run → assignments/unscheduled)
# ==================================================

class ConstraintSet(db.Model):
    __tablename__ = "constraint_set"
    id = db.Column(db.BigInteger, primary_key=True)
    name = db.Column(db.String(200))
    tz = db.Column(db.String(64), nullable=False, default="Africa/Johannesburg")
    daily_window_start = db.Column(db.Time, nullable=False)  # e.g., 08:00
    daily_window_end = db.Column(db.Time, nullable=False)  # e.g., 17:00
    horizon_start = db.Column(db.Date, nullable=False)
    horizon_end = db.Column(db.Date, nullable=False)

    runs = db.relationship(
        "Run", back_populates="constraint_set", cascade="all, delete-orphan"
    )


class Run(db.Model):
    __tablename__ = "run"
    id = db.Column(db.BigInteger, primary_key=True)
    constraint_set_id = db.Column(
        db.BigInteger, db.ForeignKey("constraint_set.id"), nullable=False
    )
    optimizer_code = db.Column(db.String(32), nullable=False)  # 'GA','SA','ORTOOLS','MILP'
    started_at = db.Column(
        db.DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at = db.Column(db.DateTime(timezone=True))
    solve_time_seconds = db.Column(db.Numeric)
    objective_json = db.Column(db.JSON)  # optional

    constraint_set = db.relationship("ConstraintSet", back_populates="runs")
    assignments = db.relationship(
        "RunAssignment", back_populates="run", cascade="all, delete-orphan"
    )
    unscheduled = db.relationship(
        "RunUnscheduledJob", back_populates="run", cascade="all, delete-orphan"
    )


class RunAssignment(db.Model):
    __tablename__ = "run_assignment"
    id = db.Column(db.BigInteger, primary_key=True)
    run_id = db.Column(db.BigInteger, db.ForeignKey("run.id"), nullable=False)
    job_id = db.Column(db.String(10), db.ForeignKey("jobs.job_id"), nullable=False)
    equipment_id = db.Column(
        db.String(10), db.ForeignKey("equipment.equipment_id"), nullable=False
    )
    start_ts = db.Column(db.DateTime(timezone=True), nullable=False)
    end_ts = db.Column(db.DateTime(timezone=True), nullable=False)
    duration_hours = db.Column(db.Numeric, nullable=False)

    run = db.relationship("Run", back_populates="assignments")
    technicians = db.relationship(
        "RunAssignmentTechnician",
        back_populates="assignment",
        cascade="all, delete-orphan",
    )
    __table_args__ = (
        db.UniqueConstraint(
            "run_id",
            "job_id",
            "equipment_id",
            "start_ts",
            "end_ts",
            name="uq_assignment_segment",
        ),
    )


class RunAssignmentTechnician(db.Model):
    __tablename__ = "run_assignment_technician"
    assignment_id = db.Column(
        db.BigInteger, db.ForeignKey("run_assignment.id", ondelete="CASCADE"), primary_key=True
    )
    technician_id = db.Column(
        db.String(10), db.ForeignKey("technicians.tech_id"), primary_key=True
    )
    assignment = db.relationship("RunAssignment", back_populates="technicians")


class RunUnscheduledJob(db.Model):
    __tablename__ = "run_unscheduled_job"
    id = db.Column(db.BigInteger, primary_key=True)
    run_id = db.Column(db.BigInteger, db.ForeignKey("run.id"), nullable=False)
    job_id = db.Column(db.String(10), db.ForeignKey("jobs.job_id"), nullable=False)

    run = db.relationship("Run", back_populates="unscheduled")
    reasons = db.relationship(
        "RunUnscheduledReason",
        back_populates="unscheduled",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        db.UniqueConstraint("run_id", "job_id", name="uq_unscheduled_run_job"),
    )


class RunUnscheduledReason(db.Model):
    __tablename__ = "run_unscheduled_reason"
    unscheduled_id = db.Column(
        db.BigInteger,
        db.ForeignKey("run_unscheduled_job.id", ondelete="CASCADE"),
        primary_key=True,
    )
    reason_text = db.Column(db.Text, primary_key=True)
    unscheduled = db.relationship("RunUnscheduledJob", back_populates="reasons")


# ==================================================
# Route Optimization — Core master data (auto-generated codes)
# ==================================================

def _code(prefix: str, n: int, width: int = 4) -> str:
    return f"{prefix}{n:0{width}d}"


# ---------------------------
# NODES
# ---------------------------
class RouteNode(db.Model):
    __tablename__ = "route_nodes"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # NOTE: When seeding via raw SQL (no ORM), you must provide node_id yourself.
    node_id = db.Column(db.String(40), unique=True, index=True)  # NODE0001 (auto via ORM)
    name = db.Column(db.String(120), nullable=False)
    is_depot = db.Column(db.Boolean, default=False, nullable=False)
    has_refuel = db.Column(db.Boolean, default=False, nullable=False)
    is_crew_change = db.Column(db.Boolean, default=False, nullable=False)

    def __repr__(self):
        return f"<RouteNode {self.node_id or self.id} {self.name}>"


@event.listens_for(RouteNode, "after_insert")
def _node_set_code(mapper, connection, target: "RouteNode"):
    # Auto-assign code only when ORM session is used.
    if not target.node_id:
        connection.execute(
            RouteNode.__table__.update()
            .where(RouteNode.id == target.id)
            .values(node_id=_code("NODE", target.id))
        )


# --- NODE AVAILABILITY (yard/depot/platform closures) ---
class RouteNodeAvailability(db.Model):
    __tablename__ = "route_node_availability"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    # FK uses the public code, e.g. "NODE0003"
    node_id = db.Column(
        db.String(40),
        db.ForeignKey("route_nodes.node_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Full timestamp window
    start_ts = db.Column(db.DateTime, nullable=False)
    end_ts   = db.Column(db.DateTime, nullable=False)

    # Free text: depot closed, power outage, congestion control, incident, etc.
    reason   = db.Column(db.String(200))

    # Relationship: node.availability -> list[RouteNodeAvailability]
    node = db.relationship(
        "RouteNode",
        backref=db.backref("availability", cascade="all, delete-orphan"),
    )

    __table_args__ = (
        db.CheckConstraint("end_ts > start_ts", name="ck_node_avail_time_order"),
        db.Index("ix_node_avail_window", "node_id", "start_ts", "end_ts"),
    )

    def __repr__(self):
        return f"<RouteNodeAvailability {self.node_id} {self.start_ts}–{self.end_ts} {self.reason or ''}>"


# ---------------------------
# SEGMENTS
# ---------------------------
class RouteSegment(db.Model):
    __tablename__ = "route_segments"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # NOTE: When seeding via raw SQL, you must provide segment_id yourself.
    segment_id = db.Column(db.String(50), unique=True, index=True)  # SEGM0001 (auto via ORM)

    origin_node = db.Column(db.String(40), db.ForeignKey("route_nodes.node_id"), nullable=False)
    destination_node = db.Column(db.String(40), db.ForeignKey("route_nodes.node_id"), nullable=False)

    distance_km = db.Column(db.Numeric(asdecimal=False), nullable=False)
    speed_limit_kph = db.Column(db.Numeric(asdecimal=False))
    track_type = db.Column(db.String(12), nullable=False)  # single|double|siding
    electrification_type = db.Column(db.String(12), nullable=False)  # diesel|3kV_DC|25kV_AC|50kV_AC
    gradient_pct = db.Column(db.Numeric(asdecimal=False))
    axle_load_limit_tons = db.Column(db.Numeric(asdecimal=False))
    headway_min = db.Column(db.Numeric(asdecimal=False))
    passing_loop = db.Column(db.Boolean, default=False, nullable=False)
    siding_capacity = db.Column(db.Integer)
    access_charge_per_km = db.Column(db.Numeric(asdecimal=False))
    disruption_flag = db.Column(db.Boolean, default=False, nullable=False)
    maintenance_window = db.Column(db.String(120))

    origin = db.relationship("RouteNode", foreign_keys=[origin_node])
    destination = db.relationship("RouteNode", foreign_keys=[destination_node])

    __table_args__ = (
        db.CheckConstraint("track_type in ('single','double','siding')", name="ck_route_seg_track_type"),
        db.CheckConstraint("electrification_type in ('diesel','3kV_DC','25kV_AC','50kV_AC')", name="ck_route_seg_elec"),
    )


@event.listens_for(RouteSegment, "after_insert")
def _segment_set_code(mapper, connection, target: "RouteSegment"):
    if not target.segment_id:
        connection.execute(
            RouteSegment.__table__.update()
            .where(RouteSegment.id == target.id)
            .values(segment_id=_code("SEGM", target.id))
        )


# --- SEGMENT AVAILABILITY (track closures/blocks/speed restrictions windows) ---
class RouteSegmentAvailability(db.Model):
    __tablename__ = "route_segment_availability"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    # FK uses the public code, e.g. "SEGM0001"
    segment_id = db.Column(
        db.String(50),
        db.ForeignKey("route_segments.segment_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Full timestamp window
    start_ts = db.Column(db.DateTime, nullable=False)
    end_ts   = db.Column(db.DateTime, nullable=False)

    # Free text: maintenance, derailment, flooding, planned outage, speed restriction, etc.
    reason   = db.Column(db.String(200))

    # Relationship: segment.availability -> list[RouteSegmentAvailability]
    segment = db.relationship(
        "RouteSegment",
        backref=db.backref("availability", cascade="all, delete-orphan"),
    )

    __table_args__ = (
        db.CheckConstraint("end_ts > start_ts", name="ck_seg_avail_time_order"),
        db.Index("ix_seg_avail_window", "segment_id", "start_ts", "end_ts"),
    )

    def __repr__(self):
        return f"<RouteSegmentAvailability {self.segment_id} {self.start_ts}–{self.end_ts} {self.reason or ''}>"


# ---------------------------
# LOCOMOTIVES
# ---------------------------
class RouteLocomotive(db.Model):
    __tablename__ = "route_locomotives"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # NOTE: When seeding via raw SQL, you must provide loco_id yourself.
    loco_id = db.Column(db.String(30), unique=True, index=True)  # LOCO0001 (auto via ORM)

    type = db.Column(db.String(10), nullable=False)  # diesel|3kV_DC|25kV_AC|50kV_AC
    home_depot = db.Column(db.String(40), db.ForeignKey("route_nodes.node_id"))
    min_required_crew = db.Column(db.Integer, default=1, nullable=False)
    max_crew_allowed = db.Column(db.Integer, default=2, nullable=False)

    haulage_capacity_tons = db.Column(db.Numeric(asdecimal=False))
    max_wagons = db.Column(db.Integer)
    grade_limit_pct = db.Column(db.Numeric(asdecimal=False))
    fuel_per_km = db.Column(db.Numeric(asdecimal=False))    # diesel (L/km)
    energy_per_km = db.Column(db.Numeric(asdecimal=False))  # electric (kWh/km)
    operating_cost_per_km = db.Column(db.Numeric(asdecimal=False))
    crew_cost_per_hr = db.Column(db.Numeric(asdecimal=False))
    range_km = db.Column(db.Numeric(asdecimal=False))
    maintenance_interval_km = db.Column(db.Numeric(asdecimal=False))
    availability_status = db.Column(db.String(20), default="available", nullable=False)
    current_location = db.Column(db.String(40), db.ForeignKey("route_nodes.node_id"))

    # Optional convenience tag for filtering/UX
    corridor_code = db.Column(db.String(20), db.ForeignKey("route_corridor.code"))

    # Maintenance windows
    maintenance = db.relationship(
        "RouteLocoMaintenance", backref="loco", cascade="all, delete-orphan"
    )

    __table_args__ = (
        db.CheckConstraint("type in ('diesel','3kV_DC','25kV_AC','50kV_AC')", name="ck_route_loco_type"),
        db.CheckConstraint(
            "availability_status in ('available','maintenance','out_of_service')",
            name="ck_route_loco_avail"
        ),
    )


@event.listens_for(RouteLocomotive, "after_insert")
def _loco_set_code(mapper, connection, target: "RouteLocomotive"):
    if not target.loco_id:
        connection.execute(
            RouteLocomotive.__table__.update()
            .where(RouteLocomotive.id == target.id)
            .values(loco_id=_code("LOCO", target.id))
        )


# ---------------------------
# CARGO
# ---------------------------
class RouteCargo(db.Model):
    __tablename__ = "route_cargo"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # NOTE: When seeding via raw SQL, you must provide cargo_id yourself.
    cargo_id = db.Column(db.String(30), unique=True, index=True)  # CARG0001 (auto via ORM)

    cargo_type = db.Column(db.String(40))
    origin_node = db.Column(db.String(40), db.ForeignKey("route_nodes.node_id"), nullable=False)
    destination_node = db.Column(db.String(40), db.ForeignKey("route_nodes.node_id"), nullable=False)
    cargo_weight_tons = db.Column(db.Numeric(asdecimal=False))
    wagons_required = db.Column(db.Integer)
    ready_time = db.Column(db.DateTime)
    due_time = db.Column(db.DateTime)
    priority_level = db.Column(db.String(10), server_default="medium")
    late_penalty_per_hr = db.Column(db.Numeric(asdecimal=False))
    must_use_electric = db.Column(db.Boolean, default=False, nullable=False)

    # Optional convenience tag for filtering/UX
    corridor_code = db.Column(db.String(20), db.ForeignKey("route_corridor.code"))

    __table_args__ = (
        db.CheckConstraint("priority_level in ('high','medium','low')", name="ck_route_cargo_priority"),
    )


@event.listens_for(RouteCargo, "after_insert")
def _cargo_set_code(mapper, connection, target: "RouteCargo"):
    if not target.cargo_id:
        connection.execute(
            RouteCargo.__table__.update()
            .where(RouteCargo.id == target.id)
            .values(cargo_id=_code("CARG", target.id))
        )


# ---------------------------
# CREW & qualifications
# ---------------------------
class RouteCrew(db.Model):
    __tablename__ = "route_crew"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # NOTE: When seeding via raw SQL, you must provide crew_id yourself.
    crew_id = db.Column(db.String(30), unique=True, index=True)  # CREW0001 (auto via ORM)

    crew_base_depot = db.Column(db.String(40), db.ForeignKey("route_nodes.node_id"), nullable=False)
    max_shift_hours = db.Column(db.Integer, nullable=False, default=12)
    mandatory_rest_hours = db.Column(db.Integer, nullable=False, default=12)
    availability_schedule = db.Column(db.String(160))  # legacy free-text

    availability = db.relationship(
        "RouteCrewAvailability", backref="crew", cascade="all, delete-orphan"
    )


@event.listens_for(RouteCrew, "after_insert")
def _crew_set_code(mapper, connection, target: "RouteCrew"):
    if not target.crew_id:
        connection.execute(
            RouteCrew.__table__.update()
            .where(RouteCrew.id == target.id)
            .values(crew_id=_code("CREW", target.id))
        )


class RouteCrewLocoQual(db.Model):
    __tablename__ = "route_crew_loco_qual"
    crew_id = db.Column(db.String(30), db.ForeignKey("route_crew.crew_id", ondelete="CASCADE"), primary_key=True)
    loco_type = db.Column(db.String(10), primary_key=True)  # diesel|3kV_DC|25kV_AC|50kV_AC
    __table_args__ = (
        db.CheckConstraint("loco_type in ('diesel','3kV_DC','25kV_AC','50kV_AC')", name="ck_crew_loco_qual_type"),
    )


class RouteCrewSegmentQual(db.Model):
    __tablename__ = "route_crew_segment_qual"
    crew_id = db.Column(db.String(30), db.ForeignKey("route_crew.crew_id", ondelete="CASCADE"), primary_key=True)
    segment_id = db.Column(db.String(50), db.ForeignKey("route_segments.segment_id"), primary_key=True)


# NEW: normalized crew availability rows (like technician availability)
class RouteCrewAvailability(db.Model):
    __tablename__ = "route_crew_availability"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    crew_id = db.Column(db.String(30), db.ForeignKey("route_crew.crew_id", ondelete="CASCADE"), nullable=False)
    weekday = db.Column(db.SmallInteger, nullable=False)  # 0=Mon … 6=Sun
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    __table_args__ = (
        db.CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_crew_avail_weekday_range"),
        db.CheckConstraint("start_time <> end_time", name="ck_crew_avail_time_non_equal"),
        db.UniqueConstraint("crew_id", "weekday", "start_time", "end_time", name="uq_crew_avail_slot"),
        db.Index("ix_crew_avail_weekday", "crew_id", "weekday"),
    )


# NEW: locomotive maintenance windows (multi-day)
class RouteLocoMaintenance(db.Model):
    __tablename__ = "route_loco_maintenance"
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    loco_id = db.Column(db.String(30), db.ForeignKey("route_locomotives.loco_id", ondelete="CASCADE"), nullable=False)
    start_ts = db.Column(db.DateTime, nullable=False)
    end_ts = db.Column(db.DateTime, nullable=False)
    reason = db.Column(db.String(200))
    __table_args__ = (
        db.CheckConstraint("end_ts > start_ts", name="ck_loco_maint_window_valid"),
        db.Index("ix_loco_maint_loco_window", "loco_id", "start_ts", "end_ts"),
    )


# ==================================================
# Corridors (master + membership)
# ==================================================

class RouteCorridor(db.Model):
    __tablename__ = "route_corridor"
    code = db.Column(db.String(20), primary_key=True)      # e.g., 'OreCor'
    name = db.Column(db.String(120), nullable=False)       # 'Ore Corridor'
    notes = db.Column(db.Text)

    # convenience relationships
    nodes = db.relationship("RouteCorridorNode", back_populates="corridor", cascade="all, delete-orphan")
    segments = db.relationship("RouteCorridorSegment", back_populates="corridor", cascade="all, delete-orphan")


class RouteCorridorNode(db.Model):
    __tablename__ = "route_corridor_node"
    corridor_code = db.Column(db.String(20), db.ForeignKey("route_corridor.code", ondelete="CASCADE"), primary_key=True)
    node_id = db.Column(db.String(40), db.ForeignKey("route_nodes.node_id", ondelete="CASCADE"), primary_key=True)  # uses public code
    role = db.Column(db.String(20))  # e.g., 'port','depot','junction','mine'

    corridor = db.relationship("RouteCorridor", back_populates="nodes")
    node = db.relationship("RouteNode")

    __table_args__ = (
        db.Index("ix_corridor_node_corridor", "corridor_code"),
        db.Index("ix_corridor_node_node", "node_id"),
    )


class RouteCorridorSegment(db.Model):
    __tablename__ = "route_corridor_segment"
    corridor_code = db.Column(db.String(20), db.ForeignKey("route_corridor.code", ondelete="CASCADE"), primary_key=True)
    segment_id = db.Column(db.String(50), db.ForeignKey("route_segments.segment_id", ondelete="CASCADE"), primary_key=True)  # uses public code

    corridor = db.relationship("RouteCorridor", back_populates="segments")
    segment = db.relationship("RouteSegment")

    __table_args__ = (
        db.Index("ix_corridor_segment_corridor", "corridor_code"),
        db.Index("ix_corridor_segment_segment", "segment_id"),
    )


# ==================================================
# Route results layer (per-route optimizer)
# ==================================================

class RouteRun(db.Model):
    __tablename__ = "route_run"
    id = db.Column(db.BigInteger, primary_key=True)
    constraint_set_id = db.Column(db.BigInteger, db.ForeignKey("constraint_set.id"), nullable=False)
    optimizer_code = db.Column(db.String(32), nullable=False)  # e.g., 'ROUTE_ORTOOLS'
    started_at = db.Column(db.DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at = db.Column(db.DateTime(timezone=True))
    solve_time_seconds = db.Column(db.Numeric)
    objective_json = db.Column(db.JSON)

    # Optional corridor scoping
    corridor_code = db.Column(db.String(20), db.ForeignKey("route_corridor.code"))

    constraint_set = db.relationship("ConstraintSet", backref="route_runs")
    assignments = db.relationship("RouteAssignment", back_populates="run", cascade="all, delete-orphan")
    unscheduled = db.relationship("RouteUnscheduledCargo", back_populates="run", cascade="all, delete-orphan")


class RouteAssignment(db.Model):
    __tablename__ = "route_run_assignment"
    id = db.Column(db.BigInteger, primary_key=True)
    route_run_id = db.Column(db.BigInteger, db.ForeignKey("route_run.id", ondelete="CASCADE"), nullable=False)

    cargo_id = db.Column(db.String(30), db.ForeignKey("route_cargo.cargo_id"))
    loco_id = db.Column(db.String(30), db.ForeignKey("route_locomotives.loco_id"))

    depart_ts = db.Column(db.DateTime, nullable=False)
    arrive_ts = db.Column(db.DateTime, nullable=False)
    total_distance_km = db.Column(db.Numeric)
    travel_time_hours = db.Column(db.Numeric)

    run = db.relationship("RouteRun", back_populates="assignments")
    legs = db.relationship("RouteAssignmentLeg", back_populates="assignment", cascade="all, delete-orphan")
    crew = db.relationship("RouteAssignmentCrew", back_populates="assignment", cascade="all, delete-orphan")


class RouteAssignmentLeg(db.Model):
    __tablename__ = "route_run_assignment_leg"
    id = db.Column(db.BigInteger, primary_key=True)
    assignment_id = db.Column(db.BigInteger, db.ForeignKey("route_run_assignment.id", ondelete="CASCADE"), nullable=False)

    segment_id = db.Column(db.String(30), db.ForeignKey("route_segments.segment_id"))
    from_node = db.Column(db.String(30), db.ForeignKey("route_nodes.node_id"))
    to_node = db.Column(db.String(30), db.ForeignKey("route_nodes.node_id"))

    depart_ts = db.Column(db.DateTime, nullable=False)
    arrive_ts = db.Column(db.DateTime, nullable=False)
    distance_km = db.Column(db.Numeric)
    leg_index = db.Column(db.Integer, nullable=False)  # 0,1,2,...

    assignment = db.relationship("RouteAssignment", back_populates="legs")


class RouteAssignmentCrew(db.Model):
    __tablename__ = "route_run_assignment_crew"
    assignment_id = db.Column(db.BigInteger, db.ForeignKey("route_run_assignment.id", ondelete="CASCADE"), primary_key=True)
    crew_id = db.Column(db.String(30), db.ForeignKey("route_crew.crew_id"), primary_key=True)

    assignment = db.relationship("RouteAssignment", back_populates="crew")


class RouteUnscheduledCargo(db.Model):
    __tablename__ = "route_run_unscheduled_cargo"
    id = db.Column(db.BigInteger, primary_key=True)
    route_run_id = db.Column(db.BigInteger, db.ForeignKey("route_run.id", ondelete="CASCADE"), nullable=False)
    cargo_id = db.Column(db.String(30), db.ForeignKey("route_cargo.cargo_id"))

    run = db.relationship("RouteRun", back_populates="unscheduled")
    reasons = db.relationship("RouteUnscheduledReason", back_populates="unscheduled", cascade="all, delete-orphan")


class RouteUnscheduledReason(db.Model):
    __tablename__ = "route_run_unscheduled_reason"
    id = db.Column(db.BigInteger, primary_key=True)
    unscheduled_id = db.Column(db.BigInteger, db.ForeignKey("route_run_unscheduled_cargo.id", ondelete="CASCADE"), nullable=False)
    reason = db.Column(db.Text, nullable=False)

    unscheduled = db.relationship("RouteUnscheduledCargo", back_populates="reasons")
