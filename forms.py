# forms.py
from flask_wtf import FlaskForm
from wtforms import (
    StringField, IntegerField, FloatField, TextAreaField,
    SelectField, SelectMultipleField, SubmitField, FieldList, FormField
)
from wtforms.fields import TimeField
from wtforms.validators import DataRequired, Length, NumberRange, Optional, Email








# ----- simple masters -----
class EquipmentForm(FlaskForm):
    equipment_id = StringField('Equipment ID', validators=[DataRequired(), Length(max=10)])
    name = StringField('Name', validators=[DataRequired(), Length(max=100)])
    priority = IntegerField('Priority', validators=[Optional()])
    submit = SubmitField('Save')

class SkillForm(FlaskForm):
    skill = StringField('Skill', validators=[DataRequired(), Length(max=50)])
    submit = SubmitField('Save')

class ToolForm(FlaskForm):
    tool_id = StringField('Tool ID', validators=[DataRequired(), Length(max=10)])
    name = StringField('Name', validators=[DataRequired(), Length(max=100)])
    quantity = IntegerField('Quantity', validators=[Optional(), NumberRange(min=0)])
    submit = SubmitField('Save')

class MaterialForm(FlaskForm):
    material_id = StringField('Material ID', validators=[DataRequired(), Length(max=10)])
    name = StringField('Name', validators=[DataRequired(), Length(max=100)])
    quantity = IntegerField('Quantity', validators=[Optional(), NumberRange(min=0)])
    submit = SubmitField('Save')

# ----- technician + availability -----
WEEKDAY_CHOICES = [
    (0, "Mon"), (1, "Tue"), (2, "Wed"),
    (3, "Thu"), (4, "Fri"), (5, "Sat"), (6, "Sun"),
]

class AvailabilityEntryForm(FlaskForm):
    class Meta:
        csrf = False   # <- add this line
    weekday = SelectField('Day', choices=WEEKDAY_CHOICES, coerce=int, validators=[Optional()])
    start_time = TimeField('Start', validators=[Optional()])
    end_time = TimeField('End', validators=[Optional()])

class TechnicianForm(FlaskForm):
    tech_id = StringField('Technician ID', validators=[DataRequired(), Length(max=10)])
    name = StringField('Name', validators=[DataRequired(), Length(max=100)])
    email = StringField('Email', validators=[Optional(), Email(), Length(max=100)])
    phone_number = StringField('Phone', validators=[Optional(), Length(max=20)])
    hourly_rate = FloatField('Hourly Rate', validators=[DataRequired(), NumberRange(min=0)])
    skills = SelectMultipleField('Skills', choices=[], validators=[Optional()])
    availability = FieldList(FormField(AvailabilityEntryForm), min_entries=0)
    submit = SubmitField('Save')

# ----- jobs -----

# --- nested subforms for job requirements ---
class ToolRequirementForm(FlaskForm):
    class Meta:
        csrf = False  # nested form
    tool_id  = SelectField('Tool', choices=[], validators=[Optional()])
    quantity = IntegerField('Quantity', validators=[Optional(), NumberRange(min=1)])

class MaterialRequirementForm(FlaskForm):
    class Meta:
        csrf = False
    material_id = SelectField('Material', choices=[], validators=[Optional()])
    quantity    = IntegerField('Quantity', validators=[Optional(), NumberRange(min=1)])

# --- extend JobForm ---


# near the top of forms.py
JOB_STATUS_CHOICES = [
    ("PENDING", "Pending"),
    ("APPROVED", "Approved"),
    ("IN_PROGRESS", "In Progress"),
    ("COMPLETED", "Completed"),
    ("CANCELLED", "Cancelled"),
]



class JobForm(FlaskForm):

    # put this inside class JobForm(FlaskForm): ... (near the bottom)

    def apply_nested_choices(self, *, tool_choices=None, material_choices=None):
        """Used by routes after adding/removing rows to refresh the select choices."""
        if tool_choices is not None:
            for entry in self.required_tools:
                entry.form.tool_id.choices = tool_choices
        if material_choices is not None:
            for entry in self.required_materials:
                entry.form.material_id.choices = material_choices

    job_id = StringField('Job ID', validators=[DataRequired(), Length(max=10)])
    description = TextAreaField('Description', validators=[DataRequired()])
    duration = IntegerField('Duration (hours)', validators=[DataRequired(), NumberRange(min=1)])
    equipment_id = SelectField('Equipment', choices=[], validators=[DataRequired()])
    required_skills = SelectMultipleField('Required Skills', choices=[], validators=[Optional()])
    # inside class JobForm(FlaskForm):
    status = SelectField("Status", choices=JOB_STATUS_CHOICES, default="PENDING", validators=[DataRequired()])


    # NEW fields the route/template expect:
    precedence = SelectMultipleField('Precedence (jobs before this one)', choices=[], validators=[Optional()])
    required_tools = FieldList(FormField(ToolRequirementForm), min_entries=1)
    required_materials = FieldList(FormField(MaterialRequirementForm), min_entries=1)

    submit = SubmitField('Save')

    def __init__(self, *args, equipment_choices=None, skill_choices=None,
                 job_choices=None, tool_choices=None, material_choices=None, **kwargs):
        super().__init__(*args, **kwargs)
        if equipment_choices is not None:
            self.equipment_id.choices = equipment_choices
        if skill_choices is not None:
            self.required_skills.choices = skill_choices
        if job_choices is not None:
            self.precedence.choices = job_choices
        # set choices on nested rows (existing entries & any new ones)
        if tool_choices is not None:
            for entry in self.required_tools:
                entry.form.tool_id.choices = tool_choices
        if material_choices is not None:
            for entry in self.required_materials:
                entry.form.material_id.choices = material_choices
