# app.py — DB-only routes (CRUD + run optimizer)

from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from sqlalchemy import text
from sqlalchemy.orm import subqueryload, joinedload
from sqlalchemy import desc 
from sqlalchemy.orm import joinedload
from flask_migrate import Migrate

import pandas as pd
import plotly.express as px
import plotly.io as pio


from datetime import datetime, date, time as dtime
import datetime as dt
import time
import io
import csv

# config & models
from config import Config
from models import (
    db,
    # master data
    Equipment, Skill, Tool, Material,
    Technician, TechnicianSkill, TechnicianAvailability,
    Job, JobSkill, JobTool, JobMaterial, JobPrecedence,
    # results layer
    ConstraintSet, Run, RunAssignment, RunAssignmentTechnician,
    RunUnscheduledJob, RunUnscheduledReason,

    RouteNode, RouteSegment, RouteLocomotive, RouteCargo,
    RouteCrew, RouteCrewLocoQual, RouteCrewSegmentQual, RouteCrewAvailability, 
    RouteLocoMaintenance,RouteNodeAvailability,
    RouteSegmentAvailability, RouteCorridor, RouteCorridorNode, 
    RouteCorridorSegment,RouteRun,RouteAssignment, RouteUnscheduledCargo
)
from src.runner import run_all
from src.registry import REGISTRY 

# forms
from forms import (
    EquipmentForm, SkillForm, ToolForm, MaterialForm,
    TechnicianForm, WEEKDAY_CHOICES, JobForm
)


app = Flask(__name__)
app.config.from_object(Config)
app.secret_key = "dev"  # replace in production

db.init_app(app)
migrate = Migrate(app, db)

# ----------------------- helpers -----------------------

# ---- concurrent runner (each thread gets its own app+db context) ----


def safe_commit():
    try:
        db.session.commit()
        return True
    except Exception as e:
        db.session.rollback()
        flash(f"Database error: {e}", "danger")
        return False

def flash_form_errors(form, header="Please fix the errors below"):
    if form.errors:
        flash(header, "warning")
        for field, errors in form.errors.items():
            for err in errors:
                flash(f"{field}: {err}", "danger")

def _choices_equipment():
    return [(e.equipment_id, f"{e.equipment_id} — {e.name}") for e in Equipment.query.order_by(Equipment.equipment_id)]
def _choices_skills():
    return [(s.skill, s.skill) for s in Skill.query.order_by(Skill.skill)]
def _choices_tools():
    return [(t.tool_id, f"{t.tool_id} — {t.name}") for t in Tool.query.order_by(Tool.tool_id)]
def _choices_materials():
    return [(m.material_id, f"{m.material_id} — {m.name}") for m in Material.query.order_by(Material.material_id)]
def _choices_jobs(exclude_id=None):
    q = Job.query.order_by(Job.job_id)
    if exclude_id:
        q = q.filter(Job.job_id != exclude_id)
    return [(j.job_id, j.job_id) for j in q]

# ----------------------- app lifecycle -----------------------
@app.cli.command("init-db")
def init_db():
    with app.app_context():
        db.create_all()
        print("✅ tables created")





#=============================================================================
# === GENERAL | INDEX PAGE ==================================================
#=============================================================================

@app.route('/')
def index():
    return render_template('index.html')



#=============================================================================
# === JOB OPTIMIZATION ROUTES ===============================================
#=============================================================================


#=============================================================================
# === JOB OPTIMIZATION |EQUIPMENT ROUTES =======================================
#=============================================================================

@app.get("/jobs-opt/equipments")
def view_equipments():
    items = Equipment.query.order_by(Equipment.equipment_id).all()
    return render_template("jobs-opt/equipments/equipments.html", equipments=items)

@app.route("/jobs-opt/equipments/add", methods=["GET", "POST"])
def add_equipment():
    form = EquipmentForm()
    if form.validate_on_submit():
        if Equipment.query.get(form.equipment_id.data):
            flash("Equipment ID already exists.", "warning")
            return render_template("jobs-opt/equipments/add_equipment.html", form=form)
        db.session.add(Equipment(
            equipment_id=form.equipment_id.data,
            name=form.name.data,
            priority=form.priority.data
        ))
        if safe_commit():
            flash("Equipment added.", "success")
            return redirect(url_for("view_equipments"))
    else:
        flash_form_errors(form)
    return render_template("jobs-opt/equipments/add_equipment.html", form=form)

@app.route("/jobs-opt/equipments/edit/<equipment_id>", methods=["GET", "POST"])
def edit_equipment(equipment_id):
    e = Equipment.query.get_or_404(equipment_id)
    form = EquipmentForm(obj=e)
    if form.validate_on_submit():
        new_id = form.equipment_id.data
        if new_id != e.equipment_id and Equipment.query.get(new_id):
            flash("New Equipment ID already exists.", "warning")
            return render_template("jobs-opt/equipments/edit_equipment.html", form=form, equipment_id=equipment_id)
        e.equipment_id = new_id
        e.name = form.name.data
        e.priority = form.priority.data
        if safe_commit():
            flash("Equipment updated.", "success")
            return redirect(url_for("view_equipments"))
    else:
        flash_form_errors(form)
    return render_template("jobs-opt/equipments/edit_equipment.html", form=form, equipment_id=equipment_id)

@app.post("/jobs-opt/equipments/delete/<equipment_id>")
def delete_equipment(equipment_id):
    e = Equipment.query.get_or_404(equipment_id)
    db.session.delete(e)
    safe_commit()
    flash("Equipment deleted.", "success")
    return redirect(url_for("view_equipments"))

#=============================================================================
# === JOB OPTIMIZATION | SKILLs ROUTES =======================================
#=============================================================================
@app.get("/skills")
def view_skills():
    items = Skill.query.order_by(Skill.skill).all()
    return render_template("jobs-opt/skills/skills.html", skills=items)

@app.route("/jobs-opt/skills/add", methods=["GET", "POST"])
def add_skill():
    form = SkillForm()
    if form.validate_on_submit():
        if Skill.query.get(form.skill.data):
            flash("Skill already exists.", "warning")
            return render_template("jobs-opt/skills/add_skill.html", form=form)
        db.session.add(Skill(skill=form.skill.data))
        if safe_commit():
            flash("Skill added.", "success")
            return redirect(url_for("view_skills"))
    else:
        flash_form_errors(form)
    return render_template("jobs-opt/skills/add_skill.html", form=form)

@app.route("/jobs-opt/skills/edit/<skill>", methods=["GET", "POST"])
def edit_skill(skill):
    s = Skill.query.get_or_404(skill)
    form = SkillForm(obj=s)
    if form.validate_on_submit():
        new = form.skill.data
        if new != s.skill and Skill.query.get(new):
            flash("Skill name already exists.", "warning")
            return render_template("jobs-opt/skills/edit_skill.html", form=form, skill=skill)
        # simple rename: delete + insert
        db.session.delete(s); db.session.flush()
        db.session.add(Skill(skill=new))
        if safe_commit():
            flash("Skill updated.", "success")
            return redirect(url_for("view_skills"))
    else:
        flash_form_errors(form)
    return render_template("jobs-opt/skills/edit_skill.html", form=form, skill=skill)

@app.post("/jobs-opt/skills/delete/<skill>")
def delete_skill(skill):
    s = Skill.query.get_or_404(skill)
    db.session.delete(s)
    safe_commit()
    flash("Skill deleted.", "success")
    return redirect(url_for("view_skills"))

#=============================================================================
# === JOB OPTIMIZATION | TOOL ROUTES ========================================
#=============================================================================
@app.get("/tools")
def view_tools():
    items = Tool.query.order_by(Tool.tool_id).all()
    return render_template("jobs-opt/tools/tools.html", tools=items)

@app.route("/jobs-opt/tools/add", methods=["GET", "POST"])
def add_tool():
    form = ToolForm()
    if form.validate_on_submit():
        if Tool.query.get(form.tool_id.data):
            flash("Tool ID already exists.", "warning")
            return render_template("jobs-opt/tools/add_tool.html", form=form)
        db.session.add(Tool(
            tool_id=form.tool_id.data,
            name=form.name.data,
            quantity=form.quantity.data
        ))
        if safe_commit():
            flash("Tool added.", "success")
            return redirect(url_for("view_tools"))
    else:
        flash_form_errors(form)
    return render_template("jobs-opt/tools/add_tool.html", form=form)

@app.route("/jobs-opt/tools/edit/<tool_id>", methods=["GET", "POST"])
def edit_tool(tool_id):
    t = Tool.query.get_or_404(tool_id)
    form = ToolForm(obj=t)
    if form.validate_on_submit():
        new = form.tool_id.data
        if new != t.tool_id and Tool.query.get(new):
            flash("New Tool ID already exists.", "warning")
            return render_template("jobs-opt/tools/edit_tool.html", form=form, tool_id=tool_id)
        t.tool_id = new
        t.name = form.name.data
        t.quantity = form.quantity.data
        if safe_commit():
            flash("Tool updated.", "success")
            return redirect(url_for("view_tools"))
    else:
        flash_form_errors(form)
    return render_template("jobs-opt/tools/edit_tool.html", form=form, tool_id=tool_id)

@app.post("/jobs-opt/tools/delete/<tool_id>")
def delete_tool(tool_id):
    t = Tool.query.get_or_404(tool_id)
    db.session.delete(t)
    safe_commit()
    flash("Tool deleted.", "success")
    return redirect(url_for("view_tools"))

#=============================================================================
# === JOB OPTIMIZATION | MATERIAL ROUTES ====================================
#=============================================================================
@app.get("/materials")
def view_materials():
    items = Material.query.order_by(Material.material_id).all()
    return render_template("jobs-opt/materials/materials.html", materials=items)

@app.route("/jobs-opt/materials/add", methods=["GET", "POST"])
def add_material():
    form = MaterialForm()
    if form.validate_on_submit():
        if Material.query.get(form.material_id.data):
            flash("Material ID already exists.", "warning")
            return render_template("jobs-opt/materials/add_material.html", form=form)
        db.session.add(Material(
            material_id=form.material_id.data,
            name=form.name.data,
            quantity=form.quantity.data
        ))
        if safe_commit():
            flash("Material added.", "success")
            return redirect(url_for("view_materials"))
    else:
        flash_form_errors(form)
    return render_template("jobs-opt/materials/add_material.html", form=form)

@app.route("/jobs-opt/materials/edit/<material_id>", methods=["GET", "POST"])
def edit_material(material_id):
    m = Material.query.get_or_404(material_id)
    form = MaterialForm(obj=m)
    if form.validate_on_submit():
        new = form.material_id.data
        if new != m.material_id and Material.query.get(new):
            flash("New Material ID already exists.", "warning")
            return render_template("jobs-opt/materials/edit_material.html", form=form, material_id=material_id)
        m.material_id = new
        m.name = form.name.data
        m.quantity = form.quantity.data
        if safe_commit():
            flash("Material updated.", "success")
            return redirect(url_for("view_materials"))
    else:
        flash_form_errors(form)
    return render_template("jobs-opt/materials/edit_material.html", form=form, material_id=material_id)

@app.post("/jobs-opt/materials/delete/<material_id>")
def delete_material(material_id):
    m = Material.query.get_or_404(material_id)
    db.session.delete(m)
    safe_commit()
    flash("Material deleted.", "success")
    return redirect(url_for("view_materials"))

#=============================================================================
# === JOB OPTIMIZATION | TECHNICIAN ROUTES ==================================
#=============================================================================
def _availability_summary(tech_id: str) -> str:
    slots = (TechnicianAvailability.query
             .filter_by(technician_id=tech_id)
             .order_by(TechnicianAvailability.weekday, TechnicianAvailability.start_time)
             .all())
    if not slots:
        return "—"
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    by = {}
    for s in slots:
        by.setdefault(s.weekday, []).append(f"{s.start_time.strftime('%H:%M')}-{s.end_time.strftime('%H:%M')}")
    return ", ".join(f"{names[d]} ({'; '.join(by[d])})" for d in sorted(by))

@app.get("/technicians")
def view_technicians():
    techs = Technician.query.options(subqueryload(Technician.skills)).order_by(Technician.tech_id).all()
    formatted = []
    for t in techs:
        formatted.append({
            "tech_id": t.tech_id,
            "name": t.name,
            "skills": ", ".join([s.skill for s in t.skills]) or "No skills",
            "hourly_rate": f"{(t.hourly_rate or 0):.2f}",
            "email": t.email,
            "phone_number": t.phone_number,
            "availability": _availability_summary(t.tech_id),
        })
    return render_template("jobs-opt/technicians/technicians.html", technicians=formatted)

@app.route("/jobs-opt/technicians/add", methods=["GET", "POST"])
def add_technician():
    form = TechnicianForm(skill_choices=_choices_skills())
    if request.method == "GET" and len(form.availability.entries) == 0:
        form.availability.append_entry()
    if form.validate_on_submit():
        if Technician.query.get(form.tech_id.data):
            flash("Technician ID already exists.", "warning")
            return render_template("jobs-opt/technicians/add_technician.html", form=form, weekday_choices=WEEKDAY_CHOICES)
        t = Technician(
            tech_id=form.tech_id.data.strip(),
            name=form.name.data.strip(),
            phone_number=(form.phone_number.data or "").strip() or None,
            email=(form.email.data or "").strip() or None,
            hourly_rate=form.hourly_rate.data
        )
        db.session.add(t)
        for s in form.skills.data:
            db.session.add(TechnicianSkill(tech_id=t.tech_id, skill=s))
        for entry in form.availability.entries:
            wd = entry.form.weekday.data
            st = entry.form.start_time.data
            et = entry.form.end_time.data
            if wd is None or not st or not et:
                continue
            if et == st:
                flash("Start and end time cannot be the same.", "warning")
                return render_template("jobs-opt/technicians/add_technician.html", form=form, weekday_choices=WEEKDAY_CHOICES)
            db.session.add(TechnicianAvailability(
                technician_id=t.tech_id, weekday=wd, start_time=st, end_time=et
            ))
        if safe_commit():
            flash("Technician added.", "success")
            return redirect(url_for("view_technicians"))
    else:
        flash_form_errors(form)
    return render_template("jobs-opt/technicians/add_technician.html", form=form, weekday_choices=WEEKDAY_CHOICES)

@app.route("/jobs-opt/technicians/edit/<tech_id>", methods=["GET", "POST"])
def edit_technician(tech_id):
    t = Technician.query.options(subqueryload(Technician.skills)).get_or_404(tech_id)
    form = TechnicianForm(skill_choices=_choices_skills(), obj=t)

    if request.method == "GET":
        form.skills.data = [s.skill for s in t.skills]
        slots = (TechnicianAvailability.query
                 .filter_by(technician_id=t.tech_id)
                 .order_by(TechnicianAvailability.weekday, TechnicianAvailability.start_time)
                 .all())
        if not slots:
            if len(form.availability.entries) == 0:
                form.availability.append_entry()
        else:
            while len(form.availability.entries) < len(slots):
                form.availability.append_entry()
            for entry, s in zip(form.availability.entries, slots):
                entry.form.weekday.data = s.weekday
                entry.form.start_time.data = s.start_time
                entry.form.end_time.data = s.end_time

    if form.validate_on_submit():
        old_id = t.tech_id
        new_id = form.tech_id.data.strip()
        if new_id != old_id and Technician.query.get(new_id):
            flash("New Technician ID already exists.", "warning")
            return render_template("jobs-opt/technicians/edit_technician.html", form=form, tech_id=old_id, weekday_choices=WEEKDAY_CHOICES)

        def _add_slots(for_id):
            for entry in form.availability.entries:
                wd = entry.form.weekday.data
                st = entry.form.start_time.data
                et = entry.form.end_time.data
                if wd is None or not st or not et:
                    continue
                if et == st:
                    flash("Start and end time cannot be the same.", "warning")
                    return False
                db.session.add(TechnicianAvailability(
                    technician_id=for_id, weekday=wd, start_time=st, end_time=et
                ))
            return True

        if new_id != old_id:
            new_t = Technician(
                tech_id=new_id,
                name=form.name.data.strip(),
                phone_number=(form.phone_number.data or "").strip() or None,
                email=(form.email.data or "").strip() or None,
                hourly_rate=form.hourly_rate.data
            )
            db.session.add(new_t); db.session.flush()
            for s in form.skills.data:
                db.session.add(TechnicianSkill(tech_id=new_id, skill=s))
            if not _add_slots(new_id):
                return render_template("jobs-opt/technicians/edit_technician.html", form=form, tech_id=old_id, weekday_choices=WEEKDAY_CHOICES)

            TechnicianSkill.query.filter_by(tech_id=old_id).delete()
            TechnicianAvailability.query.filter_by(technician_id=old_id).delete()
            db.session.delete(t)
            if safe_commit():
                flash("Technician ID changed and technician updated.", "success")
                return redirect(url_for("view_technicians"))
            return render_template("jobs-opt/technicians/edit_technician.html", form=form, tech_id=new_id, weekday_choices=WEEKDAY_CHOICES)

        # update in place
        t.name = form.name.data.strip()
        t.phone_number = (form.phone_number.data or "").strip() or None
        t.email = (form.email.data or "").strip() or None
        t.hourly_rate = form.hourly_rate.data
        TechnicianSkill.query.filter_by(tech_id=t.tech_id).delete()
        for s in form.skills.data:
            db.session.add(TechnicianSkill(tech_id=t.tech_id, skill=s))
        TechnicianAvailability.query.filter_by(technician_id=t.tech_id).delete()
        if not _add_slots(t.tech_id):
            return render_template("jobs-opt/technicians/edit_technician.html", form=form, tech_id=t.tech_id, weekday_choices=WEEKDAY_CHOICES)
        if safe_commit():
            flash("Technician updated.", "success")
            return redirect(url_for("view_technicians"))

    else:
        flash_form_errors(form)
    return render_template("jobs-opt/technicians/edit_technician.html", form=form, tech_id=tech_id, weekday_choices=WEEKDAY_CHOICES)

@app.post("/jobs-opt/technicians/delete/<tech_id>")
def delete_technician(tech_id):
    t = Technician.query.get_or_404(tech_id)
    db.session.delete(t)
    safe_commit()
    flash("Technician deleted.", "success")
    return redirect(url_for("view_technicians"))

@app.get("/technician/<tech_id>")
def view_technician(tech_id):
    tech = Technician.query.options(subqueryload(Technician.skills)).filter_by(tech_id=tech_id).first_or_404()
    hourly = f"{(tech.hourly_rate or 0):.2f}"
    return render_template("jobs-opt/technicians/technician-details.html", tech=tech, hourly_rate_str=hourly)


@app.route('/upload_technicians', methods=['GET', 'POST'])
def upload_technicians():
    if request.method == 'POST':
        if not (file := request.files.get('file')):
            flash('No file selected', 'error')
            return redirect(url_for('upload_technicians'))
            
        if not file.filename.endswith('.csv'):
            flash('Only CSV files allowed', 'error')
            return redirect(url_for('upload_technicians'))

        try:
            file.stream.seek(0)
            csv_data = file.stream.read().decode('utf-8')
            csv_file = io.StringIO(csv_data)
            reader = csv.DictReader(csv_file)
            
            # Track results
            counts = {
                'added': 0,
                'duplicates': 0,
                'invalid_data': 0,
                'missing_skills': 0
            }

            with db.session.begin():
                existing_tech = {t.tech_id for t in Technician.query.with_entities(Technician.tech_id)}
                existing_skills = {s.skill for s in Skill.query.with_entities(Skill.skill)}
                
                for row in reader:
                    tech_id = (row.get('tech_id') or '').strip()
                    name = (row.get('name') or '').strip()
                    skills_str = (row.get('skills') or '').strip()
                    hourly_rate_str = (row.get('hourly_rate') or '').strip()
                    
                    # Validate required fields
                    if not all([tech_id, name, skills_str, hourly_rate_str]):
                        counts['invalid_data'] += 1
                        continue
                        
                    # Check duplicate
                    if tech_id in existing_tech:
                        counts['duplicates'] += 1
                        continue
                        
                    # Validate skills
                    skills = [s.strip() for s in skills_str.split(',') if s.strip()]
                    if not skills or any(s not in existing_skills for s in skills):
                        counts['missing_skills'] += 1
                        continue
                        
                    # Validate hourly rate
                    try:
                        hourly_rate = float(hourly_rate_str)
                        if hourly_rate <= 0:
                            raise ValueError
                    except ValueError:
                        counts['invalid_data'] += 1
                        continue
                        
                    # Add technician
                    technician = Technician(
                        tech_id=tech_id,
                        name=name,
                        hourly_rate=hourly_rate
                    )
                    db.session.add(technician)
                    
                    # Add skills
                    for skill in skills:
                        db.session.add(TechnicianSkill(
                            tech_id=tech_id,
                            skill=skill
                        ))
                    
                    counts['added'] += 1
                    existing_tech.add(tech_id)  # Update cache

            # Generate concise flash message
            message = (
                f"You have successfully Added: {counts['added']} | "
                f"Duplicates: {counts['duplicates']} | "
                f"Invalid data: {counts['invalid_data']} | "
                f"Missing skills: {counts['missing_skills']}"
            )
            
            flash(message, 'info' if counts['added'] else 'warning')
            return redirect(url_for('view_technicians'))
            
        except Exception as e:
            db.session.rollback()
            flash(f'Import failed: {str(e)}', 'error')
            return redirect(url_for('upload_technicians'))
    
    return render_template('technicians/upload_technicians.html')

#=============================================================================
# === JOB OPTIMIZATION | JOB ROUTES =========================================
#=============================================================================
@app.get("/jobs")
def view_jobs():
    jobs = Job.query.options(
        joinedload(Job.equipment),
        subqueryload(Job.skills),
        subqueryload(Job.precedes)
    ).order_by(Job.job_id).all()
    rows = []
    for j in jobs:
        rows.append({
            "job_id": j.job_id,
            "description": j.description,
            "duration": j.duration,
            "equipment_id": j.equipment.equipment_id if j.equipment else "",
            "required_skills": ", ".join([s.skill for s in j.skills]),
            "precedence": ", ".join([p.precedes_job_id for p in j.precedes]),
        })
    return render_template("jobs-opt/jobs/jobs.html", jobs=rows)

@app.route("/jobs-opt/jobs/add", methods=["GET", "POST"])
def add_job():
    form = JobForm(
        equipment_choices=_choices_equipment(),
        skill_choices=_choices_skills(),
        job_choices=_choices_jobs(),
    )
    # ensure at least one blank row to clone on GET
    if request.method == "GET":
        if len(form.required_tools.entries) == 0:
            form.required_tools.append_entry()
        if len(form.required_materials.entries) == 0:
            form.required_materials.append_entry()

    # (re)apply nested choices
    tool_choices = _choices_tools()
    material_choices = _choices_materials()
    form.apply_nested_choices(tool_choices=tool_choices, material_choices=material_choices)

    if form.validate_on_submit():
        if Job.query.get(form.job_id.data):
            flash("Job ID already exists.", "warning")
            return render_template("jobs-opt/jobs/add_job.html", form=form)
        j = Job(
            job_id=form.job_id.data,
            description=form.description.data,
            duration=form.duration.data,
            equipment_id=form.equipment_id.data,
            status=form.status.data
        )
        db.session.add(j)
        for s in form.required_skills.data:
            db.session.add(JobSkill(job_id=j.job_id, skill=s))
        for sub in form.required_tools.entries:
            tid, qty = sub.form.tool_id.data, sub.form.quantity.data
            if tid and qty:
                db.session.add(JobTool(job_id=j.job_id, tool_id=tid, quantity=int(qty)))
        for sub in form.required_materials.entries:
            mid, qty = sub.form.material_id.data, sub.form.quantity.data
            if mid and qty:
                db.session.add(JobMaterial(job_id=j.job_id, material_id=mid, quantity=int(qty)))
        for pid in form.precedence.data:
            db.session.add(JobPrecedence(job_id=j.job_id, precedes_job_id=pid))
        if safe_commit():
            flash("Job added.", "success")
            return redirect(url_for("view_jobs"))
    else:
        flash_form_errors(form)
    return render_template("jobs-opt/jobs/add_job.html", form=form)

@app.route("/jobs/edit/<job_id>", methods=["GET", "POST"])
def edit_job(job_id):
    j = Job.query.options(
        subqueryload(Job.skills),
        subqueryload(Job.tools),
        subqueryload(Job.materials),
        subqueryload(Job.precedes),
    ).get_or_404(job_id)

    form = JobForm(
        equipment_choices=_choices_equipment(),
        skill_choices=_choices_skills(),
        job_choices=_choices_jobs(exclude_id=j.job_id),
        obj=j
    )

    if request.method == "GET":
        form.required_skills.data = [s.skill for s in j.skills]
        form.precedence.data = [p.precedes_job_id for p in j.precedes]
        existing_tools = j.tools or []
        existing_mats = j.materials or []
        if not existing_tools:
            form.required_tools.append_entry()
        else:
            while len(form.required_tools.entries) < len(existing_tools):
                form.required_tools.append_entry()
            for entry, jt in zip(form.required_tools.entries, existing_tools):
                entry.form.tool_id.data = jt.tool_id
                entry.form.quantity.data = jt.quantity
        if not existing_mats:
            form.required_materials.append_entry()
        else:
            while len(form.required_materials.entries) < len(existing_mats):
                form.required_materials.append_entry()
            for entry, jm in zip(form.required_materials.entries, existing_mats):
                entry.form.material_id.data = jm.material_id
                entry.form.quantity.data = jm.quantity

    tool_choices = _choices_tools()
    material_choices = _choices_materials()
    form.apply_nested_choices(tool_choices=tool_choices, material_choices=material_choices)

    if form.validate_on_submit():
        old_id = j.job_id
        new_id = form.job_id.data
        if new_id != old_id and Job.query.get(new_id):
            flash("New Job ID already exists.", "warning")
            return render_template("jobs-opt/jobs/edit_job.html", form=form, job_id=old_id)

        # if PK changed, create new and reattach, then delete old
        if new_id != old_id:
            new_job = Job(
                job_id=new_id,
                description=form.description.data,
                duration=form.duration.data,
                equipment_id=form.equipment_id.data,
                status=form.status.data
            )
            db.session.add(new_job); db.session.flush()
            for s in form.required_skills.data:
                db.session.add(JobSkill(job_id=new_id, skill=s))
            for sub in form.required_tools.entries:
                tid, qty = sub.form.tool_id.data, sub.form.quantity.data
                if tid and qty:
                    db.session.add(JobTool(job_id=new_id, tool_id=tid, quantity=int(qty)))
            for sub in form.required_materials.entries:
                mid, qty = sub.form.material_id.data, sub.form.quantity.data
                if mid and qty:
                    db.session.add(JobMaterial(job_id=new_id, material_id=mid, quantity=int(qty)))
            for pid in form.precedence.data:
                db.session.add(JobPrecedence(job_id=new_id, precedes_job_id=pid))
            # inbound precedence edges
            db.session.execute(text(
                "UPDATE jobs_precedence SET precedes_job_id = :new WHERE precedes_job_id = :old"
            ), {"new": new_id, "old": old_id})
            # remove old
            JobSkill.query.filter_by(job_id=old_id).delete()
            JobTool.query.filter_by(job_id=old_id).delete()
            JobMaterial.query.filter_by(job_id=old_id).delete()
            JobPrecedence.query.filter_by(job_id=old_id).delete()
            db.session.delete(j)
            if safe_commit():
                flash("Job ID changed and job updated.", "success")
                return redirect(url_for("view_jobs"))
            return render_template("jobs-opt/jobs/edit_job.html", form=form, job_id=new_id)

        # update same PK
        j.description = form.description.data
        j.duration = form.duration.data
        j.equipment_id = form.equipment_id.data
        j.status = form.status.data

        JobSkill.query.filter_by(job_id=j.job_id).delete()
        for s in form.required_skills.data:
            db.session.add(JobSkill(job_id=j.job_id, skill=s))
        JobTool.query.filter_by(job_id=j.job_id).delete()
        for sub in form.required_tools.entries:
            tid, qty = sub.form.tool_id.data, sub.form.quantity.data
            if tid and qty:
                db.session.add(JobTool(job_id=j.job_id, tool_id=tid, quantity=int(qty)))
        JobMaterial.query.filter_by(job_id=j.job_id).delete()
        for sub in form.required_materials.entries:
            mid, qty = sub.form.material_id.data, sub.form.quantity.data
            if mid and qty:
                db.session.add(JobMaterial(job_id=j.job_id, material_id=mid, quantity=int(qty)))
        JobPrecedence.query.filter_by(job_id=j.job_id).delete()
        for pid in form.precedence.data:
            db.session.add(JobPrecedence(job_id=j.job_id, precedes_job_id=pid))
        if safe_commit():
            flash("Job updated.", "success")
            return redirect(url_for("view_jobs"))
    else:
        flash_form_errors(form)
    return render_template("jobs-opt/jobs/edit_job.html", form=form, job_id=job_id)

@app.post("/jobs-opt/jobs/delete/<job_id>")
def delete_job(job_id):
    j = Job.query.get_or_404(job_id)
    db.session.delete(j)
    safe_commit()
    flash("Job deleted.", "success")
    return redirect(url_for("view_jobs"))


# upload jobs route
@app.route('/jobs-opt/jobs/upload', methods=['GET', 'POST'])
def upload_jobs():
    equipment = db.session.execute(text("SELECT equipment_id, name FROM equipment")).fetchall()
    
    if request.method == 'POST':
        if not (file := request.files.get('file')):
            flash('No file selected', 'error')
            return redirect(url_for('upload_jobs'))
        
        if not file.filename.endswith('.csv'):
            flash('Only CSV files allowed', 'error')
            return redirect(url_for('upload_jobs'))
        
        try:
            equipment_id = request.form['equipment_id']
            
            # Validate equipment exists
            if not db.session.execute(text(
                "SELECT 1 FROM equipment WHERE equipment_id = :equipment_id"),
                {'equipment_id': equipment_id}
            ).fetchone():
                flash('Invalid equipment selected!', 'danger')
                return redirect(url_for('upload_jobs'))

            file.stream.seek(0)  # Rewind the file pointer
            csv_data = file.stream.read().decode('utf-8')
            csv_file = io.StringIO(csv_data)
            reader = csv.DictReader(csv_file)
            valid_rows = []
            errors = []
            
            for row_num, row in enumerate(reader, 1):
                row_errors = []
                
                # Validate required fields
                if not all(key in row for key in ['job_id', 'description', 'duration']):
                    row_errors.append("Missing required fields")
                    errors.append(f"Row {row_num}: Missing required fields")
                    continue
                
                # Validate skills
                skills = [s.strip() for s in row.get('required_skills', '').split(',') if s.strip()]
                for skill in skills:
                    if not db.session.execute(text(
                        "SELECT 1 FROM skills WHERE skill = :skill"),
                        {'skill': skill}
                    ).fetchone():
                        row_errors.append(f"Invalid skill: {skill}")
                
                # Validate tools
                tools = []
                tool_entries = [t.strip() for t in row.get('required_tools', '').split(',') if t.strip()]
                for tool_entry in tool_entries:
                    try:
                        tool_id, quantity = tool_entry.split(':')
                        if not db.session.execute(text(
                            "SELECT 1 FROM tools WHERE tool_id = :tool_id"),
                            {'tool_id': tool_id}
                        ).fetchone():
                            row_errors.append(f"Invalid tool ID: {tool_id}")
                        else:
                            tools.append((tool_id, int(quantity)))
                    except ValueError:
                        row_errors.append(f"Invalid tool format: {tool_entry}")
                
                # Validate materials
                materials = []
                material_entries = [m.strip() for m in row.get('required_materials', '').split(',') if m.strip()]
                for material_entry in material_entries:
                    try:
                        material_id, quantity = material_entry.split(':')
                        if not db.session.execute(text(
                            "SELECT 1 FROM materials WHERE material_id = :material_id"),
                            {'material_id': material_id}
                        ).fetchone():
                            row_errors.append(f"Invalid material ID: {material_id}")
                        else:
                            materials.append((material_id, int(quantity)))
                    except ValueError:
                        row_errors.append(f"Invalid material format: {material_entry}")
                
                # Validate precedence jobs
                precedence_jobs = [p.strip() for p in row.get('precedence', '').split(',') if p.strip()]
                for job_id in precedence_jobs:
                    if not db.session.execute(text(
                        "SELECT 1 FROM jobs WHERE job_id = :job_id"),
                        {'job_id': job_id}
                    ).fetchone():
                        row_errors.append(f"Invalid precedence job ID: {job_id}")
                
                if row_errors:
                    errors.append(f"Row {row_num} errors: {'; '.join(row_errors)}")
                else:
                    valid_rows.append((row, skills, tools, materials, precedence_jobs))
            
            if errors:
                flash('Errors found in CSV: ' + ' | '.join(errors[:3]) + ('...' if len(errors) > 3 else ''), 'danger')
            skipped_jobs = 0
            if valid_rows:
                for row, skills, tools, materials, precedence_jobs in valid_rows:
                    
                     # Skip if job already exists
                    if db.session.execute(
                        text("SELECT 1 FROM jobs WHERE job_id = :job_id"),
                        {'job_id': row['job_id']}
                    ).fetchone():
                        skipped_jobs += 1
                        continue  # Skip to next row

                    if 'equipment_id' in row:
                        # Remove or ignore the CSV's equipment_id
                        del row['equipment_id']
                    
                    # Insert job
                    db.session.execute(text(
                        """INSERT INTO jobs (job_id, description, equipment_id, duration)
                        VALUES (:job_id, :description, :equipment_id, :duration)"""),
                        {
                            'job_id': row['job_id'],
                            'description': row['description'],
                            'equipment_id': equipment_id,
                            'duration': int(row['duration'])
                        }
                    )
                    
                    # Insert skills
                    for skill in skills:
                        db.session.execute(text(
                            """INSERT INTO jobs_skills (job_id, skill)
                            VALUES (:job_id, :skill)"""),
                            {'job_id': row['job_id'], 'skill': skill}
                        )
                    
                    # Insert tools
                    for tool_id, quantity in tools:
                        db.session.execute( text(
                            """INSERT INTO jobs_tools (job_id, tool_id, quantity)
                            VALUES (:job_id, :tool_id, :quantity)"""),
                            {'job_id': row['job_id'], 'tool_id': tool_id, 'quantity': quantity}
                        )
                    
                    # Insert materials
                    for material_id, quantity in materials:
                        db.session.execute(text(
                            """INSERT INTO jobs_materials (job_id, material_id, quantity)
                            VALUES (:job_id, :material_id, :quantity)"""),
                            {'job_id': row['job_id'], 'material_id': material_id, 'quantity': quantity}
                        )
                    
                    # Insert precedence
                    for precedes_job_id in precedence_jobs:
                        db.session.execute(text(
                            """INSERT INTO jobs_precedence (job_id, precedes_job_id)
                            VALUES (:job_id, :precedes_job_id)"""),
                            {'job_id': row['job_id'], 'precedes_job_id': precedes_job_id}
                        )
                
                db.session.commit()
                flash(f'Successfully imported {len(valid_rows)-skipped_jobs} new jobs (skipped {skipped_jobs} duplicates)', 'success')
                #flash(f'Successfully imported {len(valid_rows)} job(s)!', 'success')
                return redirect(url_for('view_jobs'))
            
            return redirect(url_for('upload_jobs'))
        
        except Exception as e:
            db.session.rollback()
            flash(f'Import failed: {str(e)}', 'error')
            return redirect(url_for('upload_jobs'))
    
    return render_template('jobs-opt/jobs/upload_jobs.html', equipment=equipment)



#=============================================================================
# === JOB OPTIMIZATION | LEGACY RUN API =====================================
#=============================================================================

# view results from DB
@app.get("/runs/<int:run_id>/assignments")
def list_assignments(run_id):
    rows = RunAssignment.query.filter_by(run_id=run_id).all()
    payload = []
    for a in rows:
        techs = [t.technician_id for t in a.technicians]
        payload.append({
            "job_id": a.job_id,
            "equipment_id": a.equipment_id,
            "start": a.start_ts.isoformat(),
            "end": a.end_ts.isoformat(),
            "duration_h": float(a.duration_hours),
            "technicians": techs
        })
    return jsonify(payload)

@app.get("/runs/<int:run_id>/unscheduled")
def list_unscheduled(run_id):
    rows = RunUnscheduledJob.query.filter_by(run_id=run_id).all()
    payload = []
    for u in rows:
        reasons = [r.reason_text for r in u.reasons]
        payload.append({"job_id": u.job_id, "reasons": reasons})
    return jsonify(payload)


#=============================================================================
# === JOB OPTIMIZATION | OPTIMIZER LAUNCHPAD ================================
#=============================================================================

@app.route("/optimize", methods=["GET", "POST"])
@app.route("/optimize/jobs", methods=["GET", "POST"])
def optimize_jobs():
    if request.method == "POST":
        constraints = request.form.to_dict(flat=True)
        app.logger.info("Optimize[JOBS] constraints: %r", constraints)
        # Run and persist — this writes ConstraintSet + Run rows + results
        run_all(domain="jobs", constraints=constraints)
        # Redirect to a page that reads the latest ConstraintSet and its runs
        return redirect(url_for("jobs_results_latest"))
    # GET -> show the form
    try:
        return render_template("Jobs-opt/form.html")
    except:
        return render_template("optimize.html")


#=============================================================================
# === JOB OPTIMIZATION | RESULTS OVERVIEW ===================================
#=============================================================================



def _format_time(t):
    return t.strftime("%H:%M") if t else "—"

def _format_date(d):
    return d.isoformat() if d else "—"

@app.get("/optimize/jobs/results")
def jobs_results_latest():
    cs = ConstraintSet.query.order_by(ConstraintSet.id.desc()).first()
    if not cs:
        flash("No optimizer run found yet. Run one first.", "warning")
        return redirect(url_for("optimize_jobs"))
    return jobs_results(cs.id)

@app.get("/optimize/jobs/results/<int:cs_id>")
def jobs_results(cs_id: int):
    cs = ConstraintSet.query.get_or_404(cs_id)

    # all runs linked to this constraint set
    runs = (Run.query
            .filter_by(constraint_set_id=cs.id)
            .order_by(Run.started_at.asc())
            .all())

    results = []
    for r in runs:
        results.append({
            "id": r.id,  # <-- add this
            "algorithm": r.optimizer_code,
            "runtime_sec": float(r.solve_time_seconds or 0),
            "scheduled": len(r.assignments),
            "unscheduled": len(r.unscheduled),
            "assignments_url": url_for("list_assignments", run_id=r.id),
            "unscheduled_url": url_for("list_unscheduled", run_id=r.id),
        })


    constraints = {
        "t_start": _format_date(cs.horizon_start),
        "t_end": _format_date(cs.horizon_end),
        "workday_start": _format_time(cs.daily_window_start),
        "workday_end": _format_time(cs.daily_window_end),
    }

    # This template just renders constraints + the table of runs
    return render_template("Jobs-opt/results.html",
                           constraints=constraints,
                           results=results,
                           cs_id=cs.id)

#=============================================================================
# === JOB OPTIMIZATION | REPORT AND SCHEDULE ================================
#=============================================================================


def _group_assignments_by_day(assignments):
    by_day = {}
    for a in assignments:
        day = a.start_ts.date().isoformat()
        by_day.setdefault(day, []).append(a)
    # sort jobs within day by start
    for day, arr in by_day.items():
        arr.sort(key=lambda x: x.start_ts)
    return [(d, by_day[d]) for d in sorted(by_day.keys())]

@app.get("/optimize/jobs/report/<int:run_id>")
def jobs_report(run_id: int):
    run = (Run.query.options(
            joinedload(Run.assignments).joinedload(RunAssignment.technicians),
            joinedload(Run.unscheduled).joinedload(RunUnscheduledJob.reasons),
        ).get_or_404(run_id))

    # Unscheduled with reasons
    unscheduled = []
    for u in run.unscheduled:
        unscheduled.append({
            "job_id": u.job_id,
            "reasons": ", ".join(r.reason_text for r in u.reasons) or "—"
        })

    # Idle technicians = all techs minus any assigned in this run
    all_tech_ids = {t.tech_id for t in Technician.query.with_entities(Technician.tech_id)}
    busy_tech_ids = {rt.technician_id for a in run.assignments for rt in a.technicians}
    idle_ids = sorted(all_tech_ids - busy_tech_ids)
    idle = Technician.query.filter(Technician.tech_id.in_(idle_ids)).order_by(Technician.tech_id).all()

    return render_template(
        "Jobs-opt/results_report.html",
        run=run,
        unscheduled=unscheduled,
        idle=idle
    )

@app.get("/optimize/jobs/schedule/<int:run_id>")
def jobs_schedule(run_id: int):
    run = (Run.query.options(
            joinedload(Run.assignments).joinedload(RunAssignment.technicians)
        ).get_or_404(run_id))

    grouped = _group_assignments_by_day(run.assignments)

    # quick counts per technician
    counts = {}
    for a in run.assignments:
        for rt in a.technicians:
            counts[rt.technician_id] = counts.get(rt.technician_id, 0) + 1

    techs = {t.tech_id: t for t in Technician.query.all()}

    return render_template(
        "Jobs-opt/results_schedule.html",
        run=run,
        grouped_days=grouped,
        tech_counts=counts,
        techs=techs
    )





@app.get("/optimize/jobs/schedule/<int:run_id>/tech/<tech_id>")
def jobs_schedule_tech(run_id: int, tech_id: str):
    # load run and technician
    run = (Run.query.options(
            joinedload(Run.assignments).joinedload(RunAssignment.technicians)
        ).get_or_404(run_id))
    tech = Technician.query.get_or_404(tech_id)

    # filter assignments that include this technician
    mine = [a for a in run.assignments if any(t.technician_id == tech_id for t in a.technicians)]

    # group for the bottom table (by day)
    grouped_map = {}
    for a in mine:
        day = a.start_ts.date().isoformat()
        grouped_map.setdefault(day, []).append(a)
    grouped_days = sorted(grouped_map.items(), key=lambda kv: kv[0])  # [(day, [assignments...]), ...]

    # ---- Build Plotly GANTT data (ALL jobs for this tech) ----
    gantt_chart_all = None
    if mine:
        rows = [{
            "Task": a.job_id,
            "Start": a.start_ts,      # datetime OK; Plotly handles ISO serialization
            "Finish": a.end_ts,
            "Resource": a.equipment_id
        } for a in mine]
        df = pd.DataFrame(rows)
        fig = px.timeline(
            df,
            x_start="Start", x_end="Finish",
            y="Task",
            color="Resource",
            title=None
        )
        fig.update_yaxes(autorange="reversed")  # job list top-to-bottom
        fig.update_layout(height=500, margin=dict(l=120, r=20, t=10, b=60), legend_title_text="Equipment")
        gantt_chart_all_json = pio.to_json(fig, validate=False)

    # ---- Optional: "View by Day" mode (like your old UI) ----
    view_mode = request.args.get("view", "all")
    selected_day = request.args.get("day")
    gantt_chart_day = None
    schedule_day = []
    if view_mode == "day":
        # if no day chosen, default to first day we have
        if not selected_day and grouped_days:
            selected_day = grouped_days[0][0]
        if selected_day:
            day_items = [a for a in mine if a.start_ts.date().isoformat() == selected_day]
            if day_items:
                rows_day = [{
                    "Task": a.job_id,
                    "Start": a.start_ts,
                    "Finish": a.end_ts,
                    "Resource": a.equipment_id
                } for a in day_items]
                dfd = pd.DataFrame(rows_day)
                figd = px.timeline(
                    dfd,
                    x_start="Start", x_end="Finish",
                    y="Task",
                    color="Resource",
                    title=None
                )
                figd.update_yaxes(autorange="reversed")
                figd.update_layout(height=500, margin=dict(l=120, r=20, t=10, b=60), legend_title_text="Equipment")
                gantt_chart_day_json = pio.to_json(figd, validate=False)


                # simple table rows under the day chart (strings for neat display)
                schedule_day = [{
                    "job_id": a.job_id,
                    "equipment_id": a.equipment_id,
                    "scheduled_start_time": a.start_ts.strftime("%Y-%m-%d %H:%M"),
                    "scheduled_end_time": a.end_ts.strftime("%Y-%m-%d %H:%M"),
                } for a in day_items]

    return render_template(
        "Jobs-opt/technicians/technician_schedule_db.html",
        run=run,
        tech=tech,
        grouped_days=grouped_days,
        gantt_chart_all_json=gantt_chart_all_json if mine else None,
        gantt_chart_day_json=gantt_chart_day_json if view_mode == "day" else None,
        view_mode=view_mode,
        selected_day=selected_day,
        schedule_day=schedule_day,
        tech_id=tech_id
    )



@app.get("/optimize/jobs/schedule/<int:run_id>/techs")
def jobs_schedule_tech_list(run_id: int):
    run = (Run.query.options(
            joinedload(Run.assignments).joinedload(RunAssignment.technicians)
        ).get_or_404(run_id))

    # Build per-tech summary: count + distinct days
    summary = {}  # tech_id -> {"count": int, "days": set()}
    for a in run.assignments:
        day = a.start_ts.date().isoformat()
        for rt in a.technicians:
            s = summary.setdefault(rt.technician_id, {"count": 0, "days": set()})
            s["count"] += 1
            s["days"].add(day)

    techs = {t.tech_id: t for t in Technician.query.all()}
    rows = []
    for tid, s in sorted(summary.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        rows.append({
            "tech_id": tid,
            "name": techs.get(tid).name if techs.get(tid) else tid,
            "count": s["count"],
            "days": sorted(s["days"]),
        })

    return render_template(
        "Jobs-opt/technicians/technician_schedules_db_list.html",
        run=run,
        rows=rows
    )


#=============================================================================
# === ROUTE OPTIMIZATION ROUTES =============================================
#=============================================================================


#=============================================================================
# === ROUTE OPTIMIZATION | CORRIDORS =========================================
#=============================================================================

@app.get("/route-opt/corridors")
def route_corridors_list():
    # aggregate counts
    rows = (
        db.session.query(
            RouteCorridor.code,
            RouteCorridor.name,
            db.func.count(db.distinct(RouteCorridorNode.node_id)).label("node_count"),
            db.func.count(db.distinct(RouteCorridorSegment.segment_id)).label("segment_count"),
        )
        .outerjoin(RouteCorridorNode, RouteCorridorNode.corridor_code == RouteCorridor.code)
        .outerjoin(RouteCorridorSegment, RouteCorridorSegment.corridor_code == RouteCorridor.code)
        .group_by(RouteCorridor.code, RouteCorridor.name)
        .order_by(RouteCorridor.code)
        .all()
    )

    # rows is a list of tuples; make it easy for Jinja
    corridors = [
        {"code": r[0], "name": r[1], "node_count": r[2], "segment_count": r[3]}
        for r in rows
    ]
    return render_template("route-opt/corridors/list.html", corridors=corridors)


@app.get("/route-opt/corridors")
def route_corridors_add():
    return True


@app.get("/route-opt/corridors")
def route_corridors_edit():
    return True

#=============================================================================
# === ROUTE OPTIMIZATION | NODE ROUTES  =====================
#=============================================================================
def _get_avail_triplets(req, base="avail"):
    """Collect parallel lists from the form: {base}_start_ts[], {base}_end_ts[], {base}_reason[]"""
    starts = req.form.getlist(f"{base}_start_ts[]") or req.form.getlist(f"{base}_start_ts")
    ends   = req.form.getlist(f"{base}_end_ts[]")   or req.form.getlist(f"{base}_end_ts")
    reas   = req.form.getlist(f"{base}_reason[]")   or req.form.getlist(f"{base}_reason")
    return starts, ends, reas

@app.get("/route-opt/nodes")
def route_nodes_list():
    items = RouteNode.query.order_by(RouteNode.node_id).all()

    # availability summaries per node (like you did for locos)
    rows = RouteNodeAvailability.query.order_by(RouteNodeAvailability.start_ts).all()
    by_node = {}
    for r in rows:
        by_node.setdefault(r.node_id, []).append(r)

    def _sum(rows, limit=2):
        parts = []
        for r in rows[:limit]:
            st = r.start_ts.strftime("%d %b %H:%M")
            en = r.end_ts.strftime("%H:%M")
            parts.append(f"{st}–{en}" + (f" ({r.reason})" if r.reason else ""))
        if len(rows) > limit:
            parts.append(f"+{len(rows)-limit} more")
        return ", ".join(parts) if parts else "—"

    avail_counts = {k: len(v) for k, v in by_node.items()}
    avail_map = {k: _sum(v) for k, v in by_node.items()}

    return render_template(
        "route-opt/nodes/list.html",
        nodes=items,
        avail_counts=avail_counts,
        avail_map=avail_map
    )


@app.route("/route-opt/nodes/add", methods=["GET","POST"])
def route_nodes_add():
    if request.method == "POST":
        node = RouteNode(
            name=(request.form.get("name","").strip()),
            is_depot=bool(request.form.get("is_depot")),
            has_refuel=bool(request.form.get("has_refuel")),
            is_crew_change=bool(request.form.get("is_crew_change")),
        )
        db.session.add(node)
        db.session.commit()   # ensure node_id is generated (NODE000x)

        # availability windows
        starts, ends, reasons = _get_avail_triplets(request, base="avail")
        created = 0
        for i in range(max(len(starts), len(ends))):
            st = _parse_dt(starts[i] if i < len(starts) else None)
            en = _parse_dt(ends[i] if i < len(ends) else None)
            rs = (reasons[i].strip() if i < len(reasons) and reasons[i] else None)
            if st and en and en > st:
                db.session.add(RouteNodeAvailability(
                    node_id=node.node_id, start_ts=st, end_ts=en, reason=rs
                ))
                created += 1
        db.session.commit()

        flash(f"Node added. {created} availability window(s) saved.", "success")
        return redirect(url_for("route_nodes_list"))
    return render_template("route-opt/nodes/add.html")


@app.route("/route-opt/nodes/edit/<node_id>", methods=["GET","POST"])
def route_nodes_edit(node_id):
    n = RouteNode.query.filter_by(node_id=node_id).first_or_404()

    if request.method == "POST":
        n.name = (request.form.get("name","").strip())
        n.is_depot = bool(request.form.get("is_depot"))
        n.has_refuel = bool(request.form.get("has_refuel"))
        n.is_crew_change = bool(request.form.get("is_crew_change"))

        # replace availability set
        RouteNodeAvailability.query.filter_by(node_id=n.node_id).delete()
        starts, ends, reasons = _get_avail_triplets(request, base="avail")
        created = 0
        for i in range(max(len(starts), len(ends))):
            st = _parse_dt(starts[i] if i < len(starts) else None)
            en = _parse_dt(ends[i] if i < len(ends) else None)
            rs = (reasons[i].strip() if i < len(reasons) and reasons[i] else None)
            if st and en and en > st:
                db.session.add(RouteNodeAvailability(
                    node_id=n.node_id, start_ts=st, end_ts=en, reason=rs
                ))
                created += 1

        if safe_commit():
            flash(f"Node updated. {created} availability window(s) saved.", "success")
            return redirect(url_for("route_nodes_list"))

    # GET -> preload current availability for the template
    current_avail = (RouteNodeAvailability.query
                     .filter_by(node_id=n.node_id)
                     .order_by(RouteNodeAvailability.start_ts).all())
    return render_template("route-opt/nodes/edit.html", node=n, current_avail=current_avail)


@app.post("/route-opt/nodes/delete/<node_id>")
def route_nodes_delete(node_id):
    n = RouteNode.query.filter_by(node_id=node_id).first_or_404()
    RouteNodeAvailability.query.filter_by(node_id=n.node_id).delete()
    db.session.delete(n)
    safe_commit()
    flash("Node deleted.", "success")
    return redirect(url_for("route_nodes_list"))







#=============================================================================
# === ROUTE OPTIMIZATION | SEGMENT ROUTES AND AVAILABILITY ==================
#=============================================================================

@app.get("/route-opt/segments")
def route_segments_list():
    segs = RouteSegment.query.order_by(RouteSegment.segment_id).all()
    nodes = {n.node_id: n.name for n in RouteNode.query.with_entities(RouteNode.node_id, RouteNode.name)}

    # availability summaries per segment
    rows = RouteSegmentAvailability.query.order_by(RouteSegmentAvailability.start_ts).all()
    by_seg = {}
    for r in rows:
        by_seg.setdefault(r.segment_id, []).append(r)

    def _sum(rows, limit=2):
        parts = []
        for r in rows[:limit]:
            st = r.start_ts.strftime("%d %b %H:%M")
            en = r.end_ts.strftime("%H:%M")
            parts.append(f"{st}–{en}" + (f" ({r.reason})" if r.reason else ""))
        if len(rows) > limit:
            parts.append(f"+{len(rows)-limit} more")
        return ", ".join(parts) if parts else "—"

    avail_counts = {k: len(v) for k, v in by_seg.items()}
    avail_map = {k: _sum(v) for k, v in by_seg.items()}

    return render_template(
        "route-opt/segments/list.html",
        segments=segs,
        nodes=nodes,
        avail_counts=avail_counts,
        avail_map=avail_map
    )


#=============================================================================
# === ROUTE OPTIMIZATION | SEGMENT ROUTES ADD OR EDIT =======================
#=============================================================================
from datetime import datetime

def _iso_dt(s: str):
    """Parse 'YYYY-MM-DDTHH:MM' (or 'YYYY-MM-DD HH:MM') to datetime, else None."""
    if not s:
        return None
    s = s.strip().replace(" ", "T", 1)  # accept space or 'T'
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return None


@app.route("/route-opt/segments/add", methods=["GET", "POST"])
def route_segments_add():
    nodes = RouteNode.query.order_by(RouteNode.node_id).all()

    if request.method == "POST":
        try:
            seg = RouteSegment(
                origin_node=request.form.get("origin_node"),
                destination_node=request.form.get("destination_node"),
                distance_km=request.form.get("distance_km") or 0,
                speed_limit_kph=request.form.get("speed_limit_kph") or None,
                track_type=request.form.get("track_type"),
                electrification_type=request.form.get("electrification_type"),
                gradient_pct=request.form.get("gradient_pct") or None,
                axle_load_limit_tons=request.form.get("axle_load_limit_tons") or None,
                headway_min=request.form.get("headway_min") or None,
                passing_loop=bool(request.form.get("passing_loop")),
                siding_capacity=request.form.get("siding_capacity") or None,
                access_charge_per_km=request.form.get("access_charge_per_km") or None,
                disruption_flag=bool(request.form.get("disruption_flag")),
                maintenance_window=request.form.get("maintenance_window") or None,
            )
            db.session.add(seg)
            # ensure seg.segment_id is available (SEGM000x)
            db.session.flush()

            # --- availability windows (dynamic rows) ---
            created = 0
            n = int(request.form.get("seg_avail_len") or 0)
            for i in range(n):
                st = _iso_dt(request.form.get(f"seg_avail_{i}_start"))
                et = _iso_dt(request.form.get(f"seg_avail_{i}_end"))
                rs = (request.form.get(f"seg_avail_{i}_reason") or "").strip() or None
                if st and et and et > st:
                    db.session.add(RouteSegmentAvailability(
                        segment_id=seg.segment_id,
                        start_ts=st,
                        end_ts=et,
                        reason=rs,
                    ))
                    created += 1

            db.session.commit()
            flash(f"Segment added. {created} availability window(s) saved.", "success")
            return redirect(url_for("route_segments_list"))

        except Exception as e:
            db.session.rollback()
            flash(f"Database error: {e}", "danger")

    return render_template("route-opt/segments/add.html", nodes=nodes)


@app.route("/route-opt/segments/edit/<segment_id>", methods=["GET", "POST"])
def route_segments_edit(segment_id):
    s = RouteSegment.query.filter_by(segment_id=segment_id).first_or_404()
    nodes = RouteNode.query.order_by(RouteNode.node_id).all()

    if request.method == "POST":
        try:
            s.origin_node = request.form.get("origin_node")
            s.destination_node = request.form.get("destination_node")
            s.distance_km = request.form.get("distance_km") or 0
            s.speed_limit_kph = request.form.get("speed_limit_kph") or None
            s.track_type = request.form.get("track_type")
            s.electrification_type = request.form.get("electrification_type")
            s.gradient_pct = request.form.get("gradient_pct") or None
            s.axle_load_limit_tons = request.form.get("axle_load_limit_tons") or None
            s.headway_min = request.form.get("headway_min") or None
            s.passing_loop = bool(request.form.get("passing_loop"))
            s.siding_capacity = request.form.get("siding_capacity") or None
            s.access_charge_per_km = request.form.get("access_charge_per_km") or None
            s.disruption_flag = bool(request.form.get("disruption_flag"))
            s.maintenance_window = request.form.get("maintenance_window") or None

            # replace availability windows
            RouteSegmentAvailability.query.filter_by(segment_id=s.segment_id).delete()

            created = 0
            n = int(request.form.get("seg_avail_len") or 0)
            for i in range(n):
                st = _iso_dt(request.form.get(f"seg_avail_{i}_start"))
                et = _iso_dt(request.form.get(f"seg_avail_{i}_end"))
                rs = (request.form.get(f"seg_avail_{i}_reason") or "").strip() or None
                if st and et and et > st:
                    db.session.add(RouteSegmentAvailability(
                        segment_id=s.segment_id,
                        start_ts=st,
                        end_ts=et,
                        reason=rs,
                    ))
                    created += 1

            db.session.commit()
            flash(f"Segment updated. {created} availability window(s) saved.", "success")
            return redirect(url_for("route_segments_list"))

        except Exception as e:
            db.session.rollback()
            flash(f"Database error: {e}", "danger")

    # GET → preload windows for the template
    current_avail = (RouteSegmentAvailability.query
                     .filter_by(segment_id=s.segment_id)
                     .order_by(RouteSegmentAvailability.start_ts).all())

    return render_template(
        "route-opt/segments/edit.html",
        seg=s,
        nodes=nodes,
        current_avail=current_avail,
    )


@app.post("/route-opt/segments/delete/<segment_id>")
def route_segments_delete(segment_id):
    s = RouteSegment.query.filter_by(segment_id=segment_id).first_or_404()
    RouteSegmentAvailability.query.filter_by(segment_id=s.segment_id).delete()
    db.session.delete(s)
    safe_commit()
    flash("Segment deleted.", "success")
    return redirect(url_for("route_segments_list"))


#=============================================================================
# === ROUTE OPTIMIZATION | LOCOMOTIVE ROUTES ================================
#=============================================================================
ALLOWED_LOCO_TYPES = {"diesel", "3kV_DC", "25kV_AC"}
ALLOWED_LOCO_STATUS = {"available", "maintenance", "out_of_service"}

def _parse_dt(val: str):
    if not val:
        return None
    v = val.strip()
    # Accept HTML datetime-local format "YYYY-MM-DDTHH:MM"
    try:
        return dt.fromisoformat(v)
    except Exception:
        return None


#=============================================================================
# === ROUTE OPTIMIZATION | LOCOMOTIVE ROUTES LIST ===========================
#=============================================================================

LOCO_TYPES = {"diesel", "3kV_DC", "25kV_AC"}
LOCO_STATUSES = {"available", "maintenance", "out_of_service"}

def _num(val, cast=float):
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        return cast(s)
    except Exception:
        return None

def _parse_dt(s):
    # HTML datetime-local → 2025-10-03T09:00
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M")
    except Exception:
        return None

def _get_maint_triplets(req):
    # Accept both "[]" and non "[]" names to be robust
    starts = req.form.getlist("maint_start_ts[]") or req.form.getlist("maint_start_ts")
    ends   = req.form.getlist("maint_end_ts[]")   or req.form.getlist("maint_end_ts")
    reas   = req.form.getlist("maint_reason[]")   or req.form.getlist("maint_reason")
    return starts, ends, reas

def _summarize_windows(rows, limit=2):
    parts = []
    for r in rows[:limit]:
        st = r.start_ts.strftime("%d %b %H:%M")
        en = r.end_ts.strftime("%H:%M")
        if r.reason:
            parts.append(f"{st}–{en} ({r.reason})")
        else:
            parts.append(f"{st}–{en}")
    if len(rows) > limit:
        parts.append(f"+{len(rows)-limit} more")
    return ", ".join(parts) if parts else "—"

@app.get("/route-opt/locomotives")
def route_locomotives_list():
    locos = RouteLocomotive.query.order_by(RouteLocomotive.loco_id).all()
    # node_id -> name for display
    nodes = {n.node_id: n.name for n in RouteNode.query.with_entities(RouteNode.node_id, RouteNode.name)}
    # prefetch all maintenance and build summaries
    maint_rows = RouteLocoMaintenance.query.order_by(RouteLocoMaintenance.start_ts).all()
    by_loco = {}
    for r in maint_rows:
        by_loco.setdefault(r.loco_id, []).append(r)
    maint_counts = {lid: len(rows) for lid, rows in by_loco.items()}
    maint_map = {lid: _summarize_windows(rows) for lid, rows in by_loco.items()}

    return render_template(
        "route-opt/locomotives/list.html",
        locomotives=locos,
        nodes=nodes,
        maint_counts=maint_counts,
        maint_map=maint_map,
    )



@app.route("/route-opt/locomotives/add", methods=["GET", "POST"])
def route_locomotives_add():
    nodes = RouteNode.query.order_by(RouteNode.name).all()
    if request.method == "GET":
        return render_template("route-opt/locomotives/add.html", nodes=nodes)

    loco = RouteLocomotive(
        type=(request.form.get("type") if request.form.get("type") in LOCO_TYPES else "diesel"),
        home_depot=request.form.get("home_depot") or None,
        min_required_crew=_num(request.form.get("min_required_crew"), int) or 1,
        max_crew_allowed=_num(request.form.get("max_crew_allowed"), int) or 2,
        haulage_capacity_tons=_num(request.form.get("haulage_capacity_tons")),
        max_wagons=_num(request.form.get("max_wagons"), int),
        grade_limit_pct=_num(request.form.get("grade_limit_pct")),
        fuel_per_km=_num(request.form.get("fuel_per_km")),
        energy_per_km=_num(request.form.get("energy_per_km")),
        operating_cost_per_km=_num(request.form.get("operating_cost_per_km")),
        crew_cost_per_hr=_num(request.form.get("crew_cost_per_hr")),
        range_km=_num(request.form.get("range_km"), int),
        maintenance_interval_km=_num(request.form.get("maintenance_interval_km"), int),
        availability_status=(request.form.get("availability_status") if request.form.get("availability_status") in LOCO_STATUSES else "available"),
        current_location=request.form.get("current_location") or None,
    )
    db.session.add(loco)
    db.session.commit()  # ensure loco.id and business code are set
    loco = RouteLocomotive.query.get(loco.id)  # re-fetch to guarantee loco.loco_id

    starts, ends, reasons = _get_maint_triplets(request)
    created = 0
    for i in range(max(len(starts), len(ends))):
        st = _parse_dt(starts[i] if i < len(starts) else None)
        en = _parse_dt(ends[i] if i < len(ends) else None)
        rs = (reasons[i].strip() if i < len(reasons) and reasons[i] else None)
        if st and en and en > st:
            db.session.add(RouteLocoMaintenance(loco_id=loco.loco_id, start_ts=st, end_ts=en, reason=rs))
            created += 1
    db.session.commit()
    flash(f"Locomotive {loco.loco_id} created. {created} maintenance window(s) saved.", "success")
    return redirect(url_for("route_locomotives_list"))

@app.route("/route-opt/locomotives/edit/<loco_id>", methods=["GET", "POST"])
def route_locomotives_edit(loco_id):
    loco = RouteLocomotive.query.filter_by(loco_id=loco_id).first_or_404()
    nodes = RouteNode.query.order_by(RouteNode.name).all()

    if request.method == "GET":
        current_maint = RouteLocoMaintenance.query.filter_by(loco_id=loco.loco_id)\
                                                 .order_by(RouteLocoMaintenance.start_ts).all()
        return render_template("route-opt/locomotives/edit.html",
                               loco=loco, nodes=nodes, current_maint=current_maint)

    # update loco core fields
    t = request.form.get("type")
    if t in LOCO_TYPES:
        loco.type = t
    loco.home_depot = request.form.get("home_depot") or None
    loco.min_required_crew = _num(request.form.get("min_required_crew"), int) or loco.min_required_crew
    loco.max_crew_allowed  = _num(request.form.get("max_crew_allowed"), int) or loco.max_crew_allowed
    loco.haulage_capacity_tons = _num(request.form.get("haulage_capacity_tons"))
    loco.max_wagons = _num(request.form.get("max_wagons"), int)
    loco.grade_limit_pct = _num(request.form.get("grade_limit_pct"))
    loco.fuel_per_km = _num(request.form.get("fuel_per_km"))
    loco.energy_per_km = _num(request.form.get("energy_per_km"))
    loco.operating_cost_per_km = _num(request.form.get("operating_cost_per_km"))
    loco.crew_cost_per_hr = _num(request.form.get("crew_cost_per_hr"))
    loco.range_km = _num(request.form.get("range_km"), int)
    loco.maintenance_interval_km = _num(request.form.get("maintenance_interval_km"), int)
    s = request.form.get("availability_status")
    if s in LOCO_STATUSES:
        loco.availability_status = s
    loco.current_location = request.form.get("current_location") or None

    # replace maintenance with the posted set
    RouteLocoMaintenance.query.filter_by(loco_id=loco.loco_id).delete()
    starts, ends, reasons = _get_maint_triplets(request)
    created = 0
    for i in range(max(len(starts), len(ends))):
        st = _parse_dt(starts[i] if i < len(starts) else None)
        en = _parse_dt(ends[i] if i < len(ends) else None)
        rs = (reasons[i].strip() if i < len(reasons) and reasons[i] else None)
        if st and en and en > st:
            db.session.add(RouteLocoMaintenance(loco_id=loco.loco_id, start_ts=st, end_ts=en, reason=rs))
            created += 1

    db.session.commit()
    flash(f"Locomotive {loco.loco_id} updated. {created} maintenance window(s) saved.", "success")
    return redirect(url_for("route_locomotives_list"))

@app.post("/route-opt/locomotives/delete/<loco_id>")
def route_locomotives_delete(loco_id):
    loco = RouteLocomotive.query.filter_by(loco_id=loco_id).first_or_404()
    RouteLocoMaintenance.query.filter_by(loco_id=loco.loco_id).delete()
    db.session.delete(loco)
    db.session.commit()
    flash(f"Locomotive {loco_id} deleted.", "success")
    return redirect(url_for("route_locomotives_list"))


#=============================================================================
# === ROUTE OPTIMIZATION | LOCOMOTIVE ROUTES END ============================
#=============================================================================


#=============================================================================
# === ROUTE OPTIMIZATION | CARGO ROUTES =====================================
#=============================================================================
@app.get("/route-opt/cargo")
def route_cargo_list():
    rows = RouteCargo.query.order_by(RouteCargo.cargo_id).all()
    nodes = {n.node_id: n.name for n in RouteNode.query.with_entities(RouteNode.node_id, RouteNode.name)}
    return render_template("route-opt/cargo/list.html", cargo=rows, nodes=nodes)

@app.route("/route-opt/cargo/add", methods=["GET","POST"])
def route_cargo_add():
    nodes = RouteNode.query.order_by(RouteNode.node_id).all()

    def f_or_none(v):
        v = (v or "").strip()
        return float(v) if v != "" else None
    def i_or_none(v):
        v = (v or "").strip()
        return int(v) if v != "" else None
    def dt_or_none(v):
        v = (v or "").strip()
        # leave as string; PG can parse ISO-like "YYYY-MM-DDTHH:MM"
        return v if v != "" else None

    if request.method == "POST":
        errors = []
        origin = request.form.get("origin_node")
        dest   = request.form.get("destination_node")

        if not origin: errors.append("Please select an origin.")
        if not dest:   errors.append("Please select a destination.")
        if origin and dest and origin == dest:
            errors.append("Origin and destination cannot be the same.")

        if errors:
            for e in errors: flash(e, "danger")
            return render_template("route-opt/cargo/add.html", nodes=nodes, form=request.form), 400

        row = RouteCargo(
            cargo_type=(request.form.get("cargo_type") or None),
            origin_node=origin,
            destination_node=dest,
            cargo_weight_tons=f_or_none(request.form.get("cargo_weight_tons")),
            wagons_required=i_or_none(request.form.get("wagons_required")),
            ready_time=dt_or_none(request.form.get("ready_time")),
            due_time=dt_or_none(request.form.get("due_time")),
            priority_level=(request.form.get("priority_level") or "medium"),
            late_penalty_per_hr=f_or_none(request.form.get("late_penalty_per_hr")),
            must_use_electric=bool(request.form.get("must_use_electric")),
        )
        db.session.add(row)
        if safe_commit():
            flash("Cargo saved.", "success")
            return redirect(url_for("route_cargo_list"))

        flash("Could not save cargo (DB error).", "danger")
        return render_template("route-opt/cargo/add.html", nodes=nodes, form=request.form), 500

    return render_template("route-opt/cargo/add.html", nodes=nodes)

@app.route("/route-opt/cargo/edit/<cargo_id>", methods=["GET","POST"])
def route_cargo_edit(cargo_id):
    row = RouteCargo.query.filter_by(cargo_id=cargo_id).first_or_404()
    nodes = RouteNode.query.order_by(RouteNode.node_id).all()

    def f_or_none(v):
        v = (v or "").strip()
        return float(v) if v != "" else None
    def i_or_none(v):
        v = (v or "").strip()
        return int(v) if v != "" else None
    def dt_or_none(v):
        v = (v or "").strip()
        return v if v != "" else None

    if request.method == "POST":
        errors = []
        origin = request.form.get("origin_node")
        dest   = request.form.get("destination_node")

        if not origin: errors.append("Please select an origin.")
        if not dest:   errors.append("Please select a destination.")
        if origin and dest and origin == dest:
            errors.append("Origin and destination cannot be the same.")

        if errors:
            for e in errors: flash(e, "danger")
            return render_template("route-opt/cargo/edit.html", cargo=row, nodes=nodes, form=request.form), 400

        row.cargo_type = (request.form.get("cargo_type") or None)
        row.origin_node = origin
        row.destination_node = dest
        row.cargo_weight_tons = f_or_none(request.form.get("cargo_weight_tons"))
        row.wagons_required = i_or_none(request.form.get("wagons_required"))
        row.ready_time = dt_or_none(request.form.get("ready_time"))
        row.due_time = dt_or_none(request.form.get("due_time"))
        row.priority_level = (request.form.get("priority_level") or "medium")
        row.late_penalty_per_hr = f_or_none(request.form.get("late_penalty_per_hr"))
        row.must_use_electric = bool(request.form.get("must_use_electric"))

        if safe_commit():
            flash("Cargo updated.", "success")
            return redirect(url_for("route_cargo_list"))

    return render_template("route-opt/cargo/edit.html", cargo=row, nodes=nodes)

@app.post("/route-opt/cargo/delete/<cargo_id>")
def route_cargo_delete(cargo_id):
    j = RouteCargo.query.filter_by(cargo_id=cargo_id).first_or_404()
    db.session.delete(j)
    safe_commit()
    flash("Cargo job deleted.", "success")
    return redirect(url_for("route_cargo_list"))


#=============================================================================
# === ROUTE OPTIMIZATION | CREW ROUTES ======================================
#=============================================================================
from sqlalchemy import and_
from datetime import time

@app.route("/route-opt/crew")
def route_crew_list():
    crew = RouteCrew.query.order_by(RouteCrew.crew_id.asc()).all()
    nodes = RouteNode.query.with_entities(RouteNode.node_id, RouteNode.name).all()
    nodes_map = {n.node_id: n.name for n in nodes}

    # Build qualifications dicts for display
    quals = {}
    for c in crew:
        loco_types = [q.loco_type for q in RouteCrewLocoQual.query.filter_by(crew_id=c.crew_id).all()]
        seg_ids = [q.segment_id for q in RouteCrewSegmentQual.query.filter_by(crew_id=c.crew_id).all()]
        quals[c.crew_id] = {
            "loco_types": loco_types,
            "segments": seg_ids
        }

    # Compact availability summary per crew (e.g., "Mon 06:00–18:00; Tue 06:00–18:00")
    avail = {}
    for c in crew:
        rows = RouteCrewAvailability.query.filter_by(crew_id=c.crew_id).order_by(
            RouteCrewAvailability.weekday.asc(), RouteCrewAvailability.start_time.asc()
        ).all()
        def wk(d): return ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"][d]
        avail[c.crew_id] = "; ".join(
            f"{wk(r.weekday)} {r.start_time.strftime('%H:%M')}–{r.end_time.strftime('%H:%M')}"
            for r in rows
        )

    return render_template(
        "route-opt/crew/list.html",
        crew=crew, nodes_map=nodes_map, quals=quals, avail=avail
    )



@app.route("/route-opt/crew/add", methods=["GET", "POST"])
def route_crew_add():
    nodes = RouteNode.query.order_by(RouteNode.name).all()
    segments = RouteSegment.query.order_by(RouteSegment.segment_id).all()

    if request.method == "POST":
        try:
            # --- required inputs ---
            base_depot = request.form.get("crew_base_depot")
            if not base_depot:                       # <- enforce NOT NULL from DB
                flash("Please select a base depot.", "danger")
                return render_template("route-opt/crew/add.html", nodes=nodes, segments=segments)

            # parse numeric fields (default to 0 if empty)
            max_shift = int(request.form.get("max_shift_hours") or 0)
            mand_rest = int(request.form.get("mandatory_rest_hours") or 0)

            # Create crew core row
            obj = RouteCrew(
                crew_base_depot=base_depot,
                max_shift_hours=max_shift,
                mandatory_rest_hours=mand_rest,
            )
            db.session.add(obj)
            db.session.flush()   # get autoinc id; after_insert will write crew_id

            # Ensure the Python object now has crew_id before creating children
            try:
                db.session.refresh(obj)
            except Exception:
                pass
            if not obj.crew_id:
                obj.crew_id = f"CREW{obj.id:04d}"

            # Loco type quals (checkboxes)
            for opt in ["diesel","3kV_DC","25kV_AC"]:
                if request.form.get(f"qual_loco_{opt}"):
                    db.session.add(RouteCrewLocoQual(crew_id=obj.crew_id, loco_type=opt))

            # Segment quals (multi-select)
            for seg_id in request.form.getlist("qual_segments"):
                if seg_id:
                    db.session.add(RouteCrewSegmentQual(crew_id=obj.crew_id, segment_id=seg_id))

            # Availability rows (dynamic slots)
            from datetime import time
            n = int(request.form.get("avail_len") or 0)
            for i in range(n):
                wd = request.form.get(f"avail_{i}_weekday")
                st = request.form.get(f"avail_{i}_start")
                et = request.form.get(f"avail_{i}_end")
                if wd and st and et:
                    db.session.add(RouteCrewAvailability(
                        crew_id=obj.crew_id,
                        weekday=int(wd),
                        start_time=time.fromisoformat(st),
                        end_time=time.fromisoformat(et),
                    ))

            db.session.commit()
            flash("Crew added.", "success")
            return redirect(url_for("route_crew_list"))

        except Exception as e:
            db.session.rollback()
            flash(f"Database error: {e}", "danger")


        return render_template("route-opt/crew/add.html", nodes=nodes, segments=segments)


@app.route("/route-opt/crew/<crew_id>/edit", methods=["GET", "POST"])
def route_crew_edit(crew_id):
    crew = RouteCrew.query.filter_by(crew_id=crew_id).first_or_404()
    nodes = RouteNode.query.order_by(RouteNode.name).all()
    segments = RouteSegment.query.order_by(RouteSegment.segment_id).all()

    if request.method == "POST":
        try:
            crew.crew_base_depot = request.form.get("crew_base_depot") or None
            crew.max_shift_hours = int(request.form.get("max_shift_hours") or 0)
            crew.mandatory_rest_hours = int(request.form.get("mandatory_rest_hours") or 0)

            # Replace quals
            RouteCrewLocoQual.query.filter_by(crew_id=crew.crew_id).delete()
            for opt in ["diesel","3kV_DC","25kV_AC"]:
                if request.form.get(f"qual_loco_{opt}"):
                    db.session.add(RouteCrewLocoQual(crew_id=crew.crew_id, loco_type=opt))

            RouteCrewSegmentQual.query.filter_by(crew_id=crew.crew_id).delete()
            for seg_id in request.form.getlist("qual_segments"):
                db.session.add(RouteCrewSegmentQual(crew_id=crew.crew_id, segment_id=seg_id))

            # Replace availability
            RouteCrewAvailability.query.filter_by(crew_id=crew.crew_id).delete()
            n = int(request.form.get("avail_len") or 0)
            for i in range(n):
                wd = request.form.get(f"avail_{i}_weekday")
                st = request.form.get(f"avail_{i}_start")
                et = request.form.get(f"avail_{i}_end")
                if wd and st and et:
                    db.session.add(RouteCrewAvailability(
                        crew_id=crew.crew_id,
                        weekday=int(wd),
                        start_time=time.fromisoformat(st),
                        end_time=time.fromisoformat(et),
                    ))

            db.session.commit()
            flash("Crew updated.", "success")
            return redirect(url_for("route_crew_list"))
        except Exception as e:
            db.session.rollback()
            flash(f"Database error: {e}", "danger")

    # Preload current quals + availability for template
    current_loco_types = [q.loco_type for q in RouteCrewLocoQual.query.filter_by(crew_id=crew.crew_id).all()]
    current_seg_ids = [q.segment_id for q in RouteCrewSegmentQual.query.filter_by(crew_id=crew.crew_id).all()]
    availability = RouteCrewAvailability.query.filter_by(crew_id=crew.crew_id).order_by(
        RouteCrewAvailability.weekday.asc(), RouteCrewAvailability.start_time.asc()
    ).all()

    return render_template(
        "route-opt/crew/edit.html",
        crew=crew, nodes=nodes, segments=segments,
        current_loco_types=current_loco_types, current_seg_ids=current_seg_ids,
        availability=availability
    )


@app.route("/route-opt/crew/<crew_id>/delete", methods=["POST"])
def route_crew_delete(crew_id):
    crew = RouteCrew.query.filter_by(crew_id=crew_id).first_or_404()

    try:
        # child rows cascade (FK on delete) or explicit deletes if needed:
        RouteCrewLocoQual.query.filter_by(crew_id=crew.crew_id).delete()
        RouteCrewSegmentQual.query.filter_by(crew_id=crew.crew_id).delete()
        RouteCrewAvailability.query.filter_by(crew_id=crew.crew_id).delete()
        db.session.delete(crew)
        db.session.commit()
        flash("Crew deleted.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Database error: {e}", "danger")
    return redirect(url_for("route_crew_list"))


#=============================================================================
# === ROUTE OPTIMIZATION | LAUNCH =============================================
#=============================================================================

@app.route("/optimize/route", methods=["GET", "POST"])
def optimize_route():
    if request.method == "GET":
        corridors = db.session.query(RouteCorridor).order_by(RouteCorridor.code).all()
        return render_template("route-opt/optimize.html", corridors=corridors)

    # --- POST: normalize corridor_code before sending to runner ---
    form = request.form

    # copy everything as you did
    constraints = {k: v for k, v in form.items()}

    # normalize corridor_code: "" -> None (so DB stores NULL and FK is happy)
    corridor_val = (form.get("corridor_code") or "").strip()
    if corridor_val == "":
        corridor_val = None
    constraints["corridor_code"] = corridor_val

    run_all(domain="route", constraints=constraints)

    flash("Route optimization run completed.", "success")
    return redirect(url_for("optimize_route"))



######################################################

#############################################
def _fmt_time(t): return t.strftime("%H:%M") if t else "—"
def _fmt_date(d): return d.isoformat() if d else "—"

@app.get("/optimize/route/results")
def route_results_latest():
    cs = ConstraintSet.query.order_by(ConstraintSet.id.desc()).first()
    if not cs:
        flash("No optimizer run found yet. Run one first.", "warning")
        return redirect(url_for("optimize_route"))
    return route_results(cs.id)

@app.get("/optimize/route/results/<int:cs_id>")
def route_results(cs_id: int):
    cs = ConstraintSet.query.get_or_404(cs_id)
    runs = (RouteRun.query
            .filter_by(constraint_set_id=cs.id)
            .order_by(RouteRun.started_at.asc())
            .all())

    # Aggregate makespan per run (latest arrive minus earliest depart)
    results = []
    for r in runs:
        ass = RouteAssignment.query.filter_by(route_run_id=r.id).all()
        makespan_h = None
        if ass:
            start = min([a.depart_ts for a in ass])
            end = max([a.arrive_ts for a in ass])
            if start and end:
                makespan_h = (end - start).total_seconds()/3600.0

        results.append({
            "id": r.id,
            "algorithm": r.optimizer_code,
            "runtime_sec": float(r.solve_time_seconds or 0),
            "scheduled": len(ass),
            "unscheduled": RouteUnscheduledCargo.query.filter_by(route_run_id=r.id).count(),
            "makespan_hours": round(makespan_h, 2) if makespan_h is not None else None,
        })

    constraints = {
        "t_start": _fmt_date(cs.horizon_start),
        "t_end": _fmt_date(cs.horizon_end),
        "workday_start": _fmt_time(cs.daily_window_start),
        "workday_end": _fmt_time(cs.daily_window_end),
        "corridor_code": (RouteRun.query.filter_by(constraint_set_id=cs.id)
                          .order_by(RouteRun.id.desc()).first().corridor_code
                          if RouteRun.query.filter_by(constraint_set_id=cs.id).count() else None)
    }

    return render_template("route-opt/results.html",
                           constraints=constraints,
                           results=results,
                           cs_id=cs.id)

@app.get("/optimize/route/report/<int:run_id>")
def route_report(run_id: int):
    run = (RouteRun.query.options(
            joinedload(RouteRun.unscheduled).joinedload(RouteUnscheduledCargo.reasons)
        ).get_or_404(run_id))

    # Unscheduled with reasons (list[str])
    unscheduled = []
    for u in run.unscheduled:
        unscheduled.append({
            "cargo_id": u.cargo_id,
            "reasons": [r.reason for r in u.reasons] or ["—"]
        })

    # Reason summary
    counts = {}
    for u in run.unscheduled:
        for r in u.reasons:
            counts[r.reason] = counts.get(r.reason, 0) + 1
    reason_counts = [{"reason": k, "count": v} for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]

    return render_template("route-opt/report.html",
                           run=run,
                           unscheduled=unscheduled,
                           reason_counts=reason_counts)

@app.get("/optimize/route/schedule/<int:run_id>")
def route_schedule(run_id: int):
    run = (RouteRun.query.options(
            joinedload(RouteRun.assignments).joinedload(RouteAssignment.legs)
        ).get_or_404(run_id))

    # Sort legs by leg_index within each assignment
    for a in run.assignments:
        a.legs.sort(key=lambda L: (L.leg_index or 0, L.depart_ts or dt.datetime.min))

    return render_template("route-opt/schedule.html",
                           run=run,
                           assignments=run.assignments)
