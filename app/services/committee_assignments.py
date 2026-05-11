from __future__ import annotations

from datetime import date, datetime

from flask import url_for
from sqlalchemy.orm import selectinload

from ..lookups import OUTPUT_TYPE_LABELS, PRIORITY_LABELS, ROLE_LABELS, STATUS_LABELS
from ..models import (
    ChangeRequest,
    CommitteeAssignment,
    CommitteeDecision,
    Initiative,
    Project,
    ProjectClosure,
    User,
)

MANAGER_ROLES = {"project_office", "administrator", "project_manager"}
DONE_ASSIGNMENT_STATUSES = {"completed", "removed"}
ACTIVE_ASSIGNMENT_STATUSES = {"new", "in_progress", "overdue"}


def build_assignment_form_choices(form):
    users = User.query.order_by(User.full_name).all()
    form.assignee_user_id.choices = [(None, "Не назначен")] + [
        (user.id, f"{user.full_name} · {ROLE_LABELS.get(user.role, user.role)}")
        for user in users
    ]


def resolve_demo_actor(current_user=None, requested_user_id=None):
    if current_user is not None:
        return current_user

    if requested_user_id not in (None, ""):
        actor = User.query.get(requested_user_id)
        if actor is not None:
            return actor

    for role in ("project_office", "administrator", "project_manager"):
        actor = User.query.filter_by(role=role).order_by(User.full_name).first()
        if actor is not None:
            return actor
    return User.query.order_by(User.full_name).first()


def can_manage_assignment(assignment, actor):
    if actor is None:
        return False
    if actor.role in MANAGER_ROLES:
        return True
    return bool(assignment.assignee_user_id and assignment.assignee_user_id == actor.id)


def can_view_assignment(assignment, actor):
    if actor is None:
        return False
    if actor.role in MANAGER_ROLES:
        return True
    if assignment.assignee_user_id and assignment.assignee_user_id == actor.id:
        return True
    if assignment.assignee_role and actor.role == assignment.assignee_role:
        return True
    return False


def can_complete_assignment(assignment, actor):
    if actor is None:
        return False
    return can_manage_assignment(assignment, actor)


def assignment_effective_status(assignment, today=None):
    today = today or date.today()
    raw_status = assignment.status or "new"
    if raw_status in DONE_ASSIGNMENT_STATUSES:
        return raw_status
    if raw_status == "overdue":
        return "overdue"
    if assignment.due_date and assignment.due_date < today:
        return "overdue"
    return raw_status


def assignment_status_tone(status):
    return {
        "new": "slate",
        "in_progress": "bank",
        "completed": "emerald",
        "overdue": "red",
        "removed": "slate",
    }.get(status, "slate")


def assignment_priority_tone(priority):
    return {
        "critical": "red",
        "high": "amber",
        "medium": "sky",
        "low": "slate",
    }.get(priority, "slate")


def query_project_assignments(project_id, status="all"):
    rows = (
        CommitteeAssignment.query.options(
            selectinload(CommitteeAssignment.assignee),
            selectinload(CommitteeAssignment.project).selectinload(Project.initiative),
            selectinload(CommitteeAssignment.initiative),
            selectinload(CommitteeAssignment.committee_decision),
        )
        .filter_by(project_id=project_id)
        .order_by(
            CommitteeAssignment.due_date.is_(None),
            CommitteeAssignment.due_date,
            CommitteeAssignment.sort_order,
            CommitteeAssignment.id.desc(),
        )
        .all()
    )
    return _filter_by_effective_status(rows, status)


def query_initiative_assignments(initiative_id, status="all"):
    rows = (
        CommitteeAssignment.query.options(
            selectinload(CommitteeAssignment.assignee),
            selectinload(CommitteeAssignment.project).selectinload(Project.initiative),
            selectinload(CommitteeAssignment.initiative),
            selectinload(CommitteeAssignment.committee_decision),
        )
        .filter_by(initiative_id=initiative_id)
        .order_by(
            CommitteeAssignment.due_date.is_(None),
            CommitteeAssignment.due_date,
            CommitteeAssignment.sort_order,
            CommitteeAssignment.id.desc(),
        )
        .all()
    )
    return _filter_by_effective_status(rows, status)


def query_output_assignments(output_type, output_id):
    return (
        CommitteeAssignment.query.options(
            selectinload(CommitteeAssignment.assignee),
            selectinload(CommitteeAssignment.project).selectinload(Project.initiative),
            selectinload(CommitteeAssignment.initiative),
            selectinload(CommitteeAssignment.committee_decision),
        )
        .filter_by(related_output_type=output_type, related_output_id=output_id)
        .order_by(
            CommitteeAssignment.due_date.is_(None),
            CommitteeAssignment.due_date,
            CommitteeAssignment.sort_order,
            CommitteeAssignment.id.desc(),
        )
        .all()
    )


def get_assignment_with_context(assignment_id):
    return (
        CommitteeAssignment.query.options(
            selectinload(CommitteeAssignment.assignee),
            selectinload(CommitteeAssignment.project).selectinload(Project.initiative),
            selectinload(CommitteeAssignment.initiative),
            selectinload(CommitteeAssignment.committee_decision),
        )
        .filter_by(id=assignment_id)
        .first_or_404()
    )


def build_assignment_card(assignment):
    effective_status = assignment_effective_status(assignment)
    decision_link = resolve_decision_link(assignment.committee_decision)
    output_link = resolve_output_link(
        assignment.related_output_type,
        assignment.related_output_id,
        project=assignment.project,
    )

    return {
        "id": assignment.id,
        "title": assignment.title,
        "description": assignment.description or "",
        "detail_url": url_for("assignments.detail", assignment_id=assignment.id),
        "status": effective_status,
        "status_label": STATUS_LABELS.get(effective_status, effective_status),
        "status_tone": assignment_status_tone(effective_status),
        "priority": assignment.priority,
        "priority_label": PRIORITY_LABELS.get(assignment.priority, assignment.priority),
        "priority_tone": assignment_priority_tone(assignment.priority),
        "assignee_name": assignment.assignee.full_name if assignment.assignee else "Не назначен",
        "assignee_role": ROLE_LABELS.get(
            assignment.assignee.role if assignment.assignee else assignment.assignee_role,
            assignment.assignee.role if assignment.assignee else (assignment.assignee_role or "Не указана"),
        ),
        "due_date": assignment.due_date,
        "due_date_label": format_date(assignment.due_date),
        "is_overdue": effective_status == "overdue",
        "project_code": assignment.project.code if assignment.project else None,
        "project_name": assignment.project.name if assignment.project else None,
        "project_url": url_for("projects.detail", project_id=assignment.project_id)
        if assignment.project_id
        else None,
        "initiative_code": assignment.initiative.code if assignment.initiative else None,
        "initiative_name": assignment.initiative.name if assignment.initiative else None,
        "initiative_url": url_for("initiatives.detail", initiative_id=assignment.initiative_id)
        if assignment.initiative_id
        else None,
        "decision_label": decision_link["label"],
        "decision_url": decision_link["url"],
        "output_label": output_link["label"],
        "output_url": output_link["url"],
        "output_note": output_link["note"],
        "resolution_note": assignment.resolution_note or "",
        "created_by": assignment.created_by or "system",
        "source": assignment.source or "",
        "updated_at": assignment.updated_at,
        "completed_at": assignment.completed_at,
        "completed_by": assignment.completed_by or "",
        "sort_order": assignment.sort_order or 0,
    }


def build_assignment_cards(assignments):
    return [build_assignment_card(item) for item in assignments]


def resolve_output_link(output_type, output_id, project=None):
    if not output_type or not output_id:
        return {"label": "Связанный выход не указан", "url": None, "note": ""}

    if output_type == "initiative":
        initiative = Initiative.query.get(output_id)
        if initiative is None:
            return {"label": OUTPUT_TYPE_LABELS.get(output_type, output_type), "url": None, "note": ""}
        return {
            "label": f"{OUTPUT_TYPE_LABELS.get(output_type)} · {initiative.code}",
            "url": url_for("initiatives.detail", initiative_id=initiative.id, tab="history"),
            "note": initiative.name,
        }

    if output_type == "project_open" and project is not None:
        return {
            "label": f"{OUTPUT_TYPE_LABELS.get(output_type)} · {project.code}",
            "url": url_for("projects.output_detail", project_id=project.id),
            "note": project.name,
        }

    if output_type == "change_request":
        change = ChangeRequest.query.get(output_id)
        if change is None:
            return {"label": OUTPUT_TYPE_LABELS.get(output_type, output_type), "url": None, "note": ""}
        return {
            "label": f"{OUTPUT_TYPE_LABELS.get(output_type)} · {change.code}",
            "url": url_for("changes.detail", change_id=change.id, tab="committee"),
            "note": change.title,
        }

    if output_type == "closure":
        closure = ProjectClosure.query.get(output_id)
        if closure is None:
            return {"label": OUTPUT_TYPE_LABELS.get(output_type, output_type), "url": None, "note": ""}
        return {
            "label": f"{OUTPUT_TYPE_LABELS.get(output_type)} · {closure.project.code}",
            "url": url_for("closures.detail", closure_id=closure.id, tab="committee"),
            "note": closure.project.name,
        }

    if output_type == "project_open" and project is None:
        project = Project.query.get(output_id)
        if project is not None:
            return {
                "label": f"{OUTPUT_TYPE_LABELS.get(output_type)} · {project.code}",
                "url": url_for("projects.output_detail", project_id=project.id),
                "note": project.name,
            }

    return {
        "label": OUTPUT_TYPE_LABELS.get(output_type, output_type),
        "url": None,
        "note": "",
    }


def resolve_decision_link(decision):
    if decision is None:
        return {"label": "Решение не указано", "url": None}

    if decision.entity_type == "initiative":
        return {
            "label": f"Решение КО · {decision.protocol_number or 'без номера'}",
            "url": url_for("initiatives.detail", initiative_id=decision.entity_id, tab="history"),
        }
    if decision.entity_type == "project":
        return {
            "label": f"Решение КО · {decision.protocol_number or 'без номера'}",
            "url": url_for("projects.detail", project_id=decision.entity_id, tab="documents"),
        }
    if decision.entity_type == "change_request":
        return {
            "label": f"Решение КО · {decision.protocol_number or 'без номера'}",
            "url": url_for("changes.detail", change_id=decision.entity_id, tab="committee"),
        }
    if decision.entity_type == "closure":
        return {
            "label": f"Решение КО · {decision.protocol_number or 'без номера'}",
            "url": url_for("closures.detail", closure_id=decision.entity_id, tab="committee"),
        }
    return {"label": "Решение КО", "url": None}


def apply_assignment_completion(assignment, actor, status, resolution_note=""):
    assignment.status = status
    assignment.resolution_note = resolution_note or assignment.resolution_note or ""
    if status == "completed":
        assignment.completed_at = datetime.utcnow()
        assignment.completed_by = actor.full_name if actor else assignment.completed_by
    elif status != "completed":
        assignment.completed_at = None
        if actor and status in {"new", "in_progress", "overdue", "removed"}:
            assignment.completed_by = ""


def format_date(value):
    if value is None:
        return "Срок не указан"
    return value.strftime("%d.%m.%Y")


def _filter_by_effective_status(assignments, status):
    if not status or status == "all":
        return assignments
    return [item for item in assignments if assignment_effective_status(item) == status]
