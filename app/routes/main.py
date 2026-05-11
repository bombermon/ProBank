from collections import defaultdict
from datetime import date, datetime, timedelta

from flask import Blueprint, flash, redirect, render_template, request, send_file, url_for
from sqlalchemy import func
from sqlalchemy.orm import selectinload

from ..extensions import db
from ..forms import UserForm
from ..lookups import PRIORITY_LABELS, ROLE_LABELS, STATUS_LABELS
from ..models import (
    AuditLog,
    ChangeRequest,
    CommitteeAssignment,
    CommitteeDecision,
    DocumentAttachment,
    Initiative,
    Project,
    ProjectApproval,
    ProjectClosure,
    ProjectRisk,
    Task,
    User,
)
from ..services.analytics import build_analytics_dashboard
from ..services.committee_assignments import assignment_effective_status
from ..services.current_user import current_user_return_url, get_current_user, set_current_user, user_display
from ..utils import attachment_path

bp = Blueprint("main", __name__)

APPROVAL_ROLE_MAP = {
    "finance": "finance",
    "business": "business",
    "project_office": "project_office",
}


@bp.route("/current-user", methods=["POST"])
def switch_current_user():
    user = set_current_user(request.form.get("current_user_id"))
    if user is None:
        flash("Не удалось выбрать текущего пользователя.", "error")
    else:
        flash(f"Текущий пользователь: {user.full_name}.", "success")
    return redirect(current_user_return_url(url_for("main.dashboard")))


def _build_analytics_data():
    def grouped_counts(model, field_name, order=None):
        field = getattr(model, field_name)
        rows = dict(db.session.query(field, func.count(model.id)).group_by(field).all())
        keys = order or list(rows.keys())
        labels = [STATUS_LABELS.get(key, key) for key in keys]
        values = [int(rows.get(key, 0)) for key in keys]
        return labels, values

    task_status_labels, task_status_values = grouped_counts(
        Task,
        "status",
        order=["todo", "in_progress", "review", "done"],
    )
    initiative_status_labels, initiative_status_values = grouped_counts(
        Initiative,
        "status",
        order=["draft", "review", "approved", "project_created", "rework", "rejected", "closed"],
    )
    project_status_labels, project_status_values = grouped_counts(
        Project,
        "status",
        order=["draft", "internal_review", "office_review", "committee_review", "active", "on_hold", "closing", "closed"],
    )
    approval_status_labels, approval_status_values = grouped_counts(
        ProjectApproval,
        "status",
        order=["pending", "in_review", "approved", "rework", "rejected"],
    )
    change_status_labels, change_status_values = grouped_counts(
        ChangeRequest,
        "status",
        order=["draft", "review", "approved", "implemented", "rejected"],
    )
    risk_status_labels, risk_status_values = grouped_counts(
        ProjectRisk,
        "status",
        order=["open", "monitoring", "mitigated", "closed"],
    )

    budget_projects = Project.query.order_by(Project.budget_amount.desc()).limit(8).all()
    budget_labels = [project.code for project in budget_projects]
    budget_totals = [float(project.budget_amount or 0) for project in budget_projects]
    budget_lines = [float(project.total_budget_lines() or 0) for project in budget_projects]

    week_start = date.today() - timedelta(weeks=10)
    week_dt = datetime.combine(week_start, datetime.min.time())
    audit_rows = AuditLog.query.filter(AuditLog.created_at >= week_dt).all()
    week_bucket = defaultdict(int)
    for row in audit_rows:
        iso = row.created_at.isocalendar()
        week_bucket[f"{iso[0]}-W{iso[1]:02d}"] += 1
    week_labels = sorted(week_bucket.keys())[-8:]
    week_values = [week_bucket[key] for key in week_labels]

    priority_rows = dict(
        db.session.query(Task.priority, func.count(Task.id)).group_by(Task.priority).all()
    )
    priority_order = ["critical", "high", "medium", "low"]
    priority_labels = [PRIORITY_LABELS.get(item, item) for item in priority_order]
    priority_values = [int(priority_rows.get(item, 0)) for item in priority_order]

    return {
        "task_status_labels": task_status_labels,
        "task_status_values": task_status_values,
        "initiative_status_labels": initiative_status_labels,
        "initiative_status_values": initiative_status_values,
        "project_status_labels": project_status_labels,
        "project_status_values": project_status_values,
        "approval_status_labels": approval_status_labels,
        "approval_status_values": approval_status_values,
        "change_status_labels": change_status_labels,
        "change_status_values": change_status_values,
        "risk_status_labels": risk_status_labels,
        "risk_status_values": risk_status_values,
        "budget_labels": budget_labels,
        "budget_totals": budget_totals,
        "budget_lines": budget_lines,
        "week_labels": week_labels,
        "week_values": week_values,
        "priority_labels": priority_labels,
        "priority_values": priority_values,
    }


@bp.route("/")
def dashboard():
    current_user = get_current_user()
    stats = {
        "initiatives": Initiative.query.count(),
        "projects": Project.query.count(),
        "tasks_open": Task.query.filter(Task.status != "done").count(),
        "pending_approvals": ProjectApproval.query.filter(
            ProjectApproval.status.in_(["pending", "in_review", "rework"])
        ).count(),
        "changes": ChangeRequest.query.count(),
        "closures": ProjectClosure.query.count(),
        "high_risks": ProjectRisk.query.filter_by(impact="high").count(),
        "team_size": User.query.count(),
    }
    initiatives = (
        Initiative.query.options(selectinload(Initiative.projects))
        .order_by(Initiative.updated_at.desc())
        .limit(6)
        .all()
    )
    projects = (
        Project.query.options(selectinload(Project.initiative))
        .order_by(Project.updated_at.desc())
        .limit(6)
        .all()
    )
    pending_approvals = (
        ProjectApproval.query.filter(
            ProjectApproval.status.in_(["pending", "in_review", "rework"])
        )
        .order_by(ProjectApproval.updated_at.desc())
        .limit(8)
        .all()
    )
    recent_changes = ChangeRequest.query.order_by(ChangeRequest.updated_at.desc()).limit(6).all()
    high_risks = (
        ProjectRisk.query.filter(ProjectRisk.status != "closed")
        .order_by(ProjectRisk.created_at.desc())
        .limit(6)
        .all()
    )
    recent_audit = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(10).all()
    return render_template(
        "home.html",
        stats=stats,
        initiatives=initiatives,
        projects=projects,
        pending_approvals=pending_approvals,
        recent_changes=recent_changes,
        high_risks=high_risks,
        recent_audit=recent_audit,
        status_labels=STATUS_LABELS,
        chart_data=_build_analytics_data(),
        primary_user=current_user,
    )


@bp.route("/profile")
def profile():
    employee = get_current_user()
    active_tab = request.args.get("tab", "about")
    if active_tab not in {"about", "projects", "tasks", "assignments", "settings", "support"}:
        active_tab = "about"

    all_projects = (
        Project.query.options(
            selectinload(Project.initiative),
            selectinload(Project.tasks),
            selectinload(Project.approvals),
            selectinload(Project.committee_assignments),
        )
        .order_by(Project.updated_at.desc())
        .all()
    )
    all_initiatives = (
        Initiative.query.options(
            selectinload(Initiative.projects).selectinload(Project.tasks),
            selectinload(Initiative.projects).selectinload(Project.approvals),
            selectinload(Initiative.projects).selectinload(Project.committee_assignments),
            selectinload(Initiative.committee_assignments),
        )
        .order_by(Initiative.updated_at.desc())
        .all()
    )

    employee_projects = [project for project in all_projects if _project_related_to_user(project, employee)]
    employee_initiatives = [
        initiative for initiative in all_initiatives if _initiative_related_to_user(initiative, employee)
    ]
    employee_tasks = (
        Task.query.options(selectinload(Task.project).selectinload(Project.initiative))
        .filter_by(assignee_id=employee.id)
        .order_by(Task.due_date.is_(None), Task.due_date, Task.updated_at.desc())
        .limit(10)
        .all()
        if employee
        else []
    )
    employee_assignments = (
        CommitteeAssignment.query.options(
            selectinload(CommitteeAssignment.project),
            selectinload(CommitteeAssignment.initiative),
        )
        .filter(
            (CommitteeAssignment.assignee_user_id == employee.id)
            | (CommitteeAssignment.assignee_role == employee.role)
        )
        .order_by(
            CommitteeAssignment.due_date.is_(None),
            CommitteeAssignment.due_date,
            CommitteeAssignment.updated_at.desc(),
        )
        .limit(10)
        .all()
        if employee
        else []
    )
    employee_approvals = _user_approvals(employee, limit=10)
    active_assignments = [
        item
        for item in employee_assignments
        if assignment_effective_status(item) not in {"completed", "removed"}
    ]

    employee_metrics = {
        "assigned_tasks": Task.query.filter_by(assignee_id=employee.id).count() if employee else 0,
        "overdue_tasks": Task.query.filter(
            Task.assignee_id == employee.id,
            Task.status != "done",
            Task.due_date < date.today(),
        ).count()
        if employee
        else 0,
        "projects": len(employee_projects),
        "initiatives": len(employee_initiatives),
        "pending_approvals": len(employee_approvals),
        "active_assignments": len(active_assignments),
    }

    return render_template(
        "profile.html",
        employee=employee,
        employee_profile=user_display(employee),
        employee_metrics=employee_metrics,
        employee_projects=employee_projects[:8],
        employee_initiatives=employee_initiatives[:8],
        employee_tasks=employee_tasks,
        employee_assignments=employee_assignments,
        employee_approvals=employee_approvals,
        active_tab=active_tab,
        role_labels=ROLE_LABELS,
        status_labels=STATUS_LABELS,
        demo_mode=False,
    )


@bp.route("/portfolio")
def portfolio():
    current_user = get_current_user()
    view = request.args.get("view", "initiatives")
    if view not in {"initiatives", "projects"}:
        view = "initiatives"
    scope = request.args.get("scope", "mine")
    if scope not in {"mine", "all"}:
        scope = "mine"
    if current_user is None:
        scope = "all"

    initiatives = (
        Initiative.query.options(
            selectinload(Initiative.projects).selectinload(Project.tasks),
            selectinload(Initiative.projects).selectinload(Project.approvals),
            selectinload(Initiative.projects).selectinload(Project.committee_assignments),
            selectinload(Initiative.committee_assignments),
        )
        .order_by(Initiative.updated_at.desc())
        .all()
    )
    projects = (
        Project.query.options(
            selectinload(Project.initiative),
            selectinload(Project.tasks),
            selectinload(Project.approvals),
            selectinload(Project.committee_assignments),
        )
        .order_by(Project.updated_at.desc())
        .all()
    )

    if scope == "mine" and current_user is not None:
        projects = [project for project in projects if _project_related_to_user(project, current_user)]
        initiatives = [
            initiative for initiative in initiatives if _initiative_related_to_user(initiative, current_user)
        ]

    portfolio_stats = {
        "initiatives_total": len(initiatives),
        "initiatives_approved": sum(
            1 for item in initiatives if item.status in ("approved", "project_created")
        ),
        "projects_total": len(projects),
        "projects_active": sum(
            1
            for item in projects
            if item.status
            in ("active", "internal_review", "office_review", "committee_review", "closing")
        ),
    }

    return render_template(
        "portfolio.html",
        view=view,
        scope=scope,
        current_employee=current_user,
        initiatives=initiatives,
        projects=projects,
        portfolio_stats=portfolio_stats,
    )


def _project_related_to_user(project, user):
    if user is None:
        return True
    if any(task.assignee_id == user.id for task in project.tasks):
        return True
    if any(_assignment_related_to_user(assignment, user) for assignment in project.committee_assignments):
        return True
    if any(_approval_related_to_user(approval, user) for approval in project.approvals):
        return True
    if user.role in {"project_office", "administrator"} and project.status in {
        "internal_review",
        "office_review",
        "committee_review",
        "active",
        "closing",
    }:
        return True
    return False


def _initiative_related_to_user(initiative, user):
    if user is None:
        return True
    if _name_matches(initiative.business_owner, user) or _name_matches(initiative.sponsor_name, user):
        return True
    if any(_assignment_related_to_user(assignment, user) for assignment in initiative.committee_assignments):
        return True
    return any(_project_related_to_user(project, user) for project in initiative.projects)


def _assignment_related_to_user(assignment, user):
    return bool(
        user
        and (
            assignment.assignee_user_id == user.id
            or (assignment.assignee_role and assignment.assignee_role == user.role)
        )
    )


def _approval_related_to_user(approval, user):
    return bool(user and APPROVAL_ROLE_MAP.get(approval.approval_type) == user.role)


def _name_matches(value, user):
    if not value or user is None:
        return False
    return user.full_name.lower() in value.lower()


def _user_approvals(user, limit=None):
    if user is None:
        return []
    approval_types = [
        approval_type
        for approval_type, role in APPROVAL_ROLE_MAP.items()
        if role == user.role
    ]
    if not approval_types:
        return []
    query = (
        ProjectApproval.query.options(selectinload(ProjectApproval.project))
        .filter(
            ProjectApproval.approval_type.in_(approval_types),
            ProjectApproval.status.in_(["pending", "in_review", "rework"]),
        )
        .order_by(ProjectApproval.updated_at.desc())
    )
    return query.limit(limit).all() if limit else query.all()


@bp.route("/knowledge")
def knowledge():
    guides = [
        {
            "title": "Как оформить инициативу",
            "summary": "Будущая статья по структуре инициативы, обязательным полям и маршруту согласования.",
            "state": "Заглушка",
        },
        {
            "title": "Как сопровождать проект",
            "summary": "Будущая инструкция по бюджету, рискам, календарному плану и изменениям проекта.",
            "state": "Заглушка",
        },
        {
            "title": "Как работать с задачами и решениями",
            "summary": "Будущий раздел с правилами приоритизации задач, фиксации решений и закрытия проекта.",
            "state": "Заглушка",
        },
    ]
    return render_template("knowledge.html", guides=guides, demo_mode=True)


@bp.route("/analytics")
def analytics():
    return render_template(
        "dashboard.html",
        dashboard=build_analytics_dashboard(request.args, current_user=get_current_user()),
    )


@bp.route("/approvals")
def approvals():
    approvals_rows = (
        ProjectApproval.query.order_by(ProjectApproval.updated_at.desc()).all()
    )
    decisions = (
        CommitteeDecision.query.order_by(CommitteeDecision.created_at.desc()).limit(20).all()
    )
    return render_template(
        "approvals.html",
        approvals_rows=approvals_rows,
        decisions=decisions,
        status_labels=STATUS_LABELS,
    )


@bp.route("/team", methods=["GET", "POST"])
def team():
    form = UserForm()
    if form.validate_on_submit():
        if User.query.filter_by(email=form.email.data.strip().lower()).first():
            flash("Пользователь с таким email уже есть.", "error")
        else:
            user = User(
                full_name=form.full_name.data.strip(),
                email=form.email.data.strip().lower(),
                role=form.role.data,
                employee_number=form.employee_number.data or "",
                department=form.department.data or "",
                position=form.position.data or "",
                status="active",
            )
            db.session.add(user)
            db.session.commit()
            flash("Участник добавлен.", "success")
            return redirect(url_for("main.team"))
    users = User.query.order_by(User.full_name).all()
    role_counts = defaultdict(int)
    for user in users:
        role_counts[ROLE_LABELS.get(user.role, user.role)] += 1
    recent_audit = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(15).all()
    return render_template(
        "team.html",
        form=form,
        users=users,
        role_counts=dict(role_counts),
        recent_audit=recent_audit,
        role_labels=ROLE_LABELS,
    )


@bp.route("/documents/<int:document_id>/download")
def download_document(document_id):
    attachment = DocumentAttachment.query.get_or_404(document_id)
    return send_file(
        attachment_path(attachment),
        as_attachment=True,
        download_name=attachment.original_name,
    )
