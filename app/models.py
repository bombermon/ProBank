from datetime import datetime
from decimal import Decimal

from .extensions import db


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    role = db.Column(db.String(64), nullable=False, default="participant")
    employee_number = db.Column(db.String(32), default="")
    department = db.Column(db.String(120), default="")
    position = db.Column(db.String(120), default="")
    status = db.Column(db.String(32), nullable=False, default="active")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    tasks_assigned = db.relationship("Task", back_populates="assignee")
    remarks_authored = db.relationship(
        "Remark",
        back_populates="author",
        foreign_keys="Remark.author_user_id",
    )
    remarks_assigned = db.relationship(
        "Remark",
        back_populates="assignee",
        foreign_keys="Remark.assignee_user_id",
    )
    committee_assignments = db.relationship(
        "CommitteeAssignment",
        back_populates="assignee",
        foreign_keys="CommitteeAssignment.assignee_user_id",
    )

    def __repr__(self):
        return f"<User {self.email}>"


class Initiative(db.Model):
    __tablename__ = "initiatives"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default="")
    sponsor_name = db.Column(db.String(120), default="")
    business_owner = db.Column(db.String(120), default="")
    expected_budget = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    currency = db.Column(db.String(8), nullable=False, default="RUB")
    expected_effect = db.Column(db.Text, default="")
    target_start_date = db.Column(db.Date, nullable=True)
    target_end_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(32), nullable=False, default="draft")
    priority = db.Column(db.String(16), nullable=False, default="medium")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    projects = db.relationship("Project", back_populates="initiative")
    committee_assignments = db.relationship(
        "CommitteeAssignment",
        back_populates="initiative",
        cascade="all, delete-orphan",
    )
    remarks = db.relationship("Remark", back_populates="initiative")
    document_records = db.relationship("DocumentRecord", back_populates="initiative")
    management_outputs = db.relationship("ManagementOutput", back_populates="initiative")

    def __repr__(self):
        return f"<Initiative {self.code}>"


class Project(db.Model):
    __tablename__ = "projects"

    id = db.Column(db.Integer, primary_key=True)
    initiative_id = db.Column(
        db.Integer, db.ForeignKey("initiatives.id"), nullable=True, index=True
    )
    code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default="")
    expected_effect = db.Column(db.Text, default="")
    risk_summary = db.Column(db.Text, default="")
    scope_summary = db.Column(db.Text, default="")

    budget_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    currency = db.Column(db.String(8), nullable=False, default="RUB")
    cost_center = db.Column(db.String(64), default="")
    department = db.Column(db.String(120), default="")

    start_date = db.Column(db.Date, nullable=True)
    end_date = db.Column(db.Date, nullable=True)

    status = db.Column(db.String(32), nullable=False, default="draft")
    risk_level = db.Column(db.String(16), nullable=False, default="medium")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    initiative = db.relationship("Initiative", back_populates="projects")
    tasks = db.relationship(
        "Task", back_populates="project", cascade="all, delete-orphan"
    )
    approvals = db.relationship(
        "ProjectApproval", back_populates="project", cascade="all, delete-orphan"
    )
    versions = db.relationship(
        "ProjectVersion", back_populates="project", cascade="all, delete-orphan"
    )
    change_requests = db.relationship(
        "ChangeRequest", back_populates="project", cascade="all, delete-orphan"
    )
    closure = db.relationship(
        "ProjectClosure",
        back_populates="project",
        cascade="all, delete-orphan",
        uselist=False,
    )
    risks = db.relationship(
        "ProjectRisk", back_populates="project", cascade="all, delete-orphan"
    )
    budget_lines = db.relationship(
        "BudgetLine", back_populates="project", cascade="all, delete-orphan"
    )
    effect_metrics = db.relationship(
        "EffectMetric", back_populates="project", cascade="all, delete-orphan"
    )
    committee_assignments = db.relationship(
        "CommitteeAssignment",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    remarks = db.relationship("Remark", back_populates="project")
    document_records = db.relationship("DocumentRecord", back_populates="project")
    management_outputs = db.relationship("ManagementOutput", back_populates="project")

    def spent_ratio(self):
        total = sum((t.estimated_cost or Decimal("0")) for t in self.tasks)
        if not self.budget_amount or self.budget_amount == 0:
            return None
        return float(total / self.budget_amount * 100)

    def total_budget_lines(self):
        return sum((line.amount or Decimal("0")) for line in self.budget_lines)

    def latest_version(self):
        if not self.versions:
            return None
        return max(self.versions, key=lambda x: x.version_number or 0)

    def __repr__(self):
        return f"<Project {self.code}>"


class ProjectApproval(db.Model):
    __tablename__ = "project_approvals"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False)
    approval_type = db.Column(db.String(32), nullable=False, index=True)
    status = db.Column(db.String(32), nullable=False, default="pending")
    reviewer_name = db.Column(db.String(120), default="")
    comment = db.Column(db.Text, default="")
    reviewed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    project = db.relationship("Project", back_populates="approvals")


class CommitteeDecision(db.Model):
    __tablename__ = "committee_decisions"

    id = db.Column(db.Integer, primary_key=True)
    entity_type = db.Column(db.String(32), nullable=False, index=True)
    entity_id = db.Column(db.Integer, nullable=False, index=True)
    decision_type = db.Column(db.String(32), nullable=False)
    committee_name = db.Column(db.String(120), default="")
    protocol_number = db.Column(db.String(64), default="")
    meeting_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(32), nullable=False, default="pending")
    summary = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    assignments = db.relationship(
        "CommitteeAssignment",
        back_populates="committee_decision",
        cascade="all, delete-orphan",
        order_by="CommitteeAssignment.sort_order.asc()",
    )


class CommitteeAssignment(db.Model):
    __tablename__ = "committee_assignments"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=True, index=True)
    initiative_id = db.Column(
        db.Integer,
        db.ForeignKey("initiatives.id"),
        nullable=True,
        index=True,
    )
    committee_decision_id = db.Column(
        db.Integer,
        db.ForeignKey("committee_decisions.id"),
        nullable=False,
        index=True,
    )
    related_output_type = db.Column(db.String(32), nullable=True, index=True)
    related_output_id = db.Column(db.Integer, nullable=True, index=True)
    title = db.Column(db.String(300), nullable=False)
    description = db.Column(db.Text, default="")
    assignee_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    assignee_role = db.Column(db.String(64), default="")
    due_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(32), nullable=False, default="new", index=True)
    priority = db.Column(db.String(16), nullable=False, default="medium")
    created_by = db.Column(db.String(120), default="system")
    source = db.Column(db.String(64), default="committee_decision")
    resolution_note = db.Column(db.Text, default="")
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    completed_at = db.Column(db.DateTime, nullable=True)
    completed_by = db.Column(db.String(120), default="")
    verification_status = db.Column(db.String(32), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    project = db.relationship("Project", back_populates="committee_assignments")
    initiative = db.relationship("Initiative", back_populates="committee_assignments")
    committee_decision = db.relationship("CommitteeDecision", back_populates="assignments")
    assignee = db.relationship(
        "User",
        back_populates="committee_assignments",
        foreign_keys=[assignee_user_id],
    )


class ProjectVersion(db.Model):
    __tablename__ = "project_versions"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False)
    change_request_id = db.Column(
        db.Integer, db.ForeignKey("change_requests.id"), nullable=True
    )
    version_number = db.Column(db.Integer, nullable=False, default=1)
    version_type = db.Column(db.String(32), nullable=False, default="baseline")
    budget_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    start_date = db.Column(db.Date, nullable=True)
    end_date = db.Column(db.Date, nullable=True)
    expected_effect = db.Column(db.Text, default="")
    risk_summary = db.Column(db.Text, default="")
    scope_summary = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    project = db.relationship("Project", back_populates="versions")
    change_request = db.relationship("ChangeRequest", back_populates="versions")


class ChangeRequest(db.Model):
    __tablename__ = "change_requests"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False)
    code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default="")
    status = db.Column(db.String(32), nullable=False, default="draft")

    old_budget_amount = db.Column(
        db.Numeric(14, 2), nullable=False, default=Decimal("0")
    )
    new_budget_amount = db.Column(
        db.Numeric(14, 2), nullable=False, default=Decimal("0")
    )
    old_start_date = db.Column(db.Date, nullable=True)
    new_start_date = db.Column(db.Date, nullable=True)
    old_end_date = db.Column(db.Date, nullable=True)
    new_end_date = db.Column(db.Date, nullable=True)
    old_effect = db.Column(db.Text, default="")
    new_effect = db.Column(db.Text, default="")
    old_risk_summary = db.Column(db.Text, default="")
    new_risk_summary = db.Column(db.Text, default="")
    old_scope_summary = db.Column(db.Text, default="")
    new_scope_summary = db.Column(db.Text, default="")

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    project = db.relationship("Project", back_populates="change_requests")
    versions = db.relationship("ProjectVersion", back_populates="change_request")


class ProjectClosure(db.Model):
    __tablename__ = "project_closures"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(
        db.Integer, db.ForeignKey("projects.id"), nullable=False, unique=True
    )
    status = db.Column(db.String(32), nullable=False, default="draft")
    actual_start_date = db.Column(db.Date, nullable=True)
    actual_end_date = db.Column(db.Date, nullable=True)
    actual_budget_amount = db.Column(
        db.Numeric(14, 2), nullable=False, default=Decimal("0")
    )
    actual_effect = db.Column(db.Text, default="")
    result_summary = db.Column(db.Text, default="")
    lessons_learned = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    project = db.relationship("Project", back_populates="closure")


class ProjectRisk(db.Model):
    __tablename__ = "project_risks"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default="")
    probability = db.Column(db.String(16), nullable=False, default="medium")
    impact = db.Column(db.String(16), nullable=False, default="medium")
    status = db.Column(db.String(32), nullable=False, default="open")
    mitigation_plan = db.Column(db.Text, default="")
    owner_name = db.Column(db.String(120), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    project = db.relationship("Project", back_populates="risks")


class BudgetLine(db.Model):
    __tablename__ = "budget_lines"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False)
    category = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, default="")
    amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    project = db.relationship("Project", back_populates="budget_lines")


class EffectMetric(db.Model):
    __tablename__ = "effect_metrics"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False)
    metric_name = db.Column(db.String(120), nullable=False)
    baseline_value = db.Column(db.String(120), default="")
    target_value = db.Column(db.String(120), default="")
    actual_value = db.Column(db.String(120), default="")
    unit = db.Column(db.String(32), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    project = db.relationship("Project", back_populates="effect_metrics")


class DocumentAttachment(db.Model):
    __tablename__ = "document_attachments"

    id = db.Column(db.Integer, primary_key=True)
    entity_type = db.Column(db.String(32), nullable=False, index=True)
    entity_id = db.Column(db.Integer, nullable=False, index=True)
    group_key = db.Column(db.String(64), nullable=True, index=True)
    document_type = db.Column(db.String(64), nullable=False, default="other", index=True)
    document_status = db.Column(db.String(32), nullable=False, default="draft", index=True)
    version = db.Column(db.String(32), nullable=False, default="v1")
    title = db.Column(db.String(255), default="")
    related_output_type = db.Column(db.String(64), nullable=True, index=True)
    related_output_id = db.Column(db.Integer, nullable=True, index=True)
    original_name = db.Column(db.String(255), nullable=False)
    stored_name = db.Column(db.String(255), nullable=False)
    uploaded_by = db.Column(db.String(120), default="system")
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow)

    document_records = db.relationship("DocumentRecord", back_populates="attachment")


class ManagementOutput(db.Model):
    __tablename__ = "management_outputs"

    id = db.Column(db.Integer, primary_key=True)
    output_type = db.Column(db.String(64), nullable=False, index=True)
    related_entity_type = db.Column(db.String(32), nullable=False, index=True)
    related_entity_id = db.Column(db.Integer, nullable=False, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=True, index=True)
    initiative_id = db.Column(db.Integer, db.ForeignKey("initiatives.id"), nullable=True, index=True)
    committee_decision_id = db.Column(
        db.Integer,
        db.ForeignKey("committee_decisions.id"),
        nullable=True,
        index=True,
    )
    title = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(32), nullable=False, default="draft", index=True)
    version = db.Column(db.String(32), nullable=False, default="v1")
    created_by = db.Column(db.String(120), default="system")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    project = db.relationship("Project", back_populates="management_outputs")
    initiative = db.relationship("Initiative", back_populates="management_outputs")
    committee_decision = db.relationship("CommitteeDecision")
    documents = db.relationship("DocumentRecord", back_populates="output")
    remarks = db.relationship("Remark", back_populates="output")


class DocumentRecord(db.Model):
    __tablename__ = "document_records"

    id = db.Column(db.Integer, primary_key=True)
    document_type = db.Column(db.String(64), nullable=False, default="other", index=True)
    related_entity_type = db.Column(db.String(32), nullable=False, index=True)
    related_entity_id = db.Column(db.Integer, nullable=False, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=True, index=True)
    initiative_id = db.Column(db.Integer, db.ForeignKey("initiatives.id"), nullable=True, index=True)
    output_id = db.Column(db.Integer, db.ForeignKey("management_outputs.id"), nullable=True, index=True)
    related_output_type = db.Column(db.String(64), nullable=True, index=True)
    related_output_id = db.Column(db.Integer, nullable=True, index=True)
    attachment_id = db.Column(
        db.Integer,
        db.ForeignKey("document_attachments.id"),
        nullable=True,
        index=True,
    )
    title = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(32), nullable=False, default="draft", index=True)
    version = db.Column(db.String(32), nullable=False, default="v1")
    created_by = db.Column(db.String(120), default="system")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    project = db.relationship("Project", back_populates="document_records")
    initiative = db.relationship("Initiative", back_populates="document_records")
    output = db.relationship("ManagementOutput", back_populates="documents")
    attachment = db.relationship("DocumentAttachment", back_populates="document_records")
    remarks = db.relationship("Remark", back_populates="document")


class Remark(db.Model):
    __tablename__ = "remarks"

    id = db.Column(db.Integer, primary_key=True)
    related_entity_type = db.Column(db.String(32), nullable=False, index=True)
    related_entity_id = db.Column(db.Integer, nullable=False, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=True, index=True)
    initiative_id = db.Column(db.Integer, db.ForeignKey("initiatives.id"), nullable=True, index=True)
    output_id = db.Column(db.Integer, db.ForeignKey("management_outputs.id"), nullable=True, index=True)
    related_output_type = db.Column(db.String(64), nullable=True, index=True)
    related_output_id = db.Column(db.Integer, nullable=True, index=True)
    document_id = db.Column(db.Integer, db.ForeignKey("document_records.id"), nullable=True, index=True)
    section_key = db.Column(db.String(64), nullable=False, default="general", index=True)
    author_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    assignee_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    text = db.Column(db.Text, nullable=False, default="")
    status = db.Column(db.String(32), nullable=False, default="new", index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )
    due_date = db.Column(db.Date, nullable=True, index=True)
    resolution_comment = db.Column(db.Text, default="")

    project = db.relationship("Project", back_populates="remarks")
    initiative = db.relationship("Initiative", back_populates="remarks")
    output = db.relationship("ManagementOutput", back_populates="remarks")
    document = db.relationship("DocumentRecord", back_populates="remarks")
    author = db.relationship(
        "User",
        back_populates="remarks_authored",
        foreign_keys=[author_user_id],
    )
    assignee = db.relationship(
        "User",
        back_populates="remarks_assigned",
        foreign_keys=[assignee_user_id],
    )


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    entity_type = db.Column(db.String(32), nullable=False, index=True)
    entity_id = db.Column(db.Integer, nullable=False, index=True)
    action = db.Column(db.String(120), nullable=False)
    actor = db.Column(db.String(120), nullable=False, default="system")
    details = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Task(db.Model):
    __tablename__ = "tasks"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False)
    assignee_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    parent_task_id = db.Column(db.Integer, db.ForeignKey("tasks.id"), nullable=True)

    key = db.Column(db.String(16), unique=True, nullable=False, index=True)
    title = db.Column(db.String(300), nullable=False)
    description = db.Column(db.Text, default="")

    type_ = db.Column("type", db.String(32), nullable=False, default="task")
    status = db.Column(db.String(32), nullable=False, default="todo")
    priority = db.Column(db.String(16), nullable=False, default="medium")

    story_points = db.Column(db.Integer, nullable=True)
    estimated_cost = db.Column(db.Numeric(14, 2), nullable=True)
    start_date = db.Column(db.Date, nullable=True)
    due_date = db.Column(db.Date, nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    project = db.relationship("Project", back_populates="tasks")
    assignee = db.relationship("User", back_populates="tasks_assigned")
    comments = db.relationship(
        "TaskComment", back_populates="task", cascade="all, delete-orphan"
    )
    parent_task = db.relationship(
        "Task",
        remote_side=[id],
        foreign_keys=[parent_task_id],
        backref=db.backref("subtasks", lazy="dynamic"),
    )

    def story_points_workdays(self):
        return self.story_points

    def story_points_hours(self):
        if self.story_points is None:
            return None
        return int(self.story_points) * 8


class TaskComment(db.Model):
    __tablename__ = "task_comments"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("tasks.id"), nullable=False, index=True)
    author_name = db.Column(db.String(120), nullable=False, default="system")
    body = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    task = db.relationship("Task", back_populates="comments")
