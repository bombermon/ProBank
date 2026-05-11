from datetime import timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ..extensions import db
from ..forms import CommitteeAssignmentForm, CommitteeAssignmentStatusForm
from ..lookups import OUTPUT_TYPE_LABELS
from ..models import ChangeRequest, CommitteeAssignment, CommitteeDecision, Initiative, Project, ProjectClosure
from ..services.committee_assignments import (
    apply_assignment_completion,
    assignment_effective_status,
    build_assignment_card,
    build_assignment_form_choices,
    can_view_assignment,
    can_complete_assignment,
    can_manage_assignment,
    get_assignment_with_context,
    resolve_decision_link,
    resolve_demo_actor,
    resolve_output_link,
)
from ..services.current_user import get_current_user
from ..utils import get_entity_audit, log_audit

bp = Blueprint("assignments", __name__)


@bp.route("/new", methods=["GET", "POST"])
def new():
    context = _resolve_creation_context(request.values)
    if context["decision"] is None:
        flash("Для создания поручения нужно выбрать решение коллегиального органа.", "error")
        return redirect(url_for("main.analytics"))

    actor = resolve_demo_actor(
        current_user=get_current_user(),
        requested_user_id=_optional_int(request.values.get("actor_user_id")),
    )
    if actor is None or actor.role not in {"project_office", "administrator", "project_manager"}:
        flash("Создание поручений доступно текущему пользователю с ролью проектного офиса, администратора или руководителя проекта.", "error")
        return redirect(context["fallback_url"])

    form = CommitteeAssignmentForm()
    build_assignment_form_choices(form)

    if request.method == "GET":
        _fill_assignment_defaults(form, context, actor)

    if form.validate_on_submit():
        assignment = CommitteeAssignment(
            project_id=context["project"].id if context["project"] else None,
            initiative_id=context["initiative"].id if context["initiative"] else None,
            committee_decision_id=context["decision"].id,
            related_output_type=form.related_output_type.data or context["related_output_type"],
            related_output_id=context["related_output_id"],
            title=form.title.data.strip(),
            description=form.description.data or "",
            assignee_user_id=form.assignee_user_id.data,
            assignee_role=form.assignee_role.data or "",
            due_date=form.due_date.data,
            status=form.status.data,
            priority=form.priority.data,
            created_by=actor.full_name,
            source="manual",
            resolution_note=form.resolution_note.data or "",
            sort_order=_next_sort_order(context["decision"].id),
        )
        apply_assignment_completion(
            assignment,
            actor=actor,
            status=form.status.data,
            resolution_note=form.resolution_note.data or "",
        )
        db.session.add(assignment)
        db.session.flush()
        _log_assignment_created(assignment, actor)
        db.session.commit()
        flash("Поручение коллегиального органа создано.", "success")
        return redirect(url_for("assignments.detail", assignment_id=assignment.id))

    return render_template(
        "assignments/form.html",
        form=form,
        title="Новое поручение коллегиального органа",
        context=context,
        actor=actor,
        is_edit=False,
    )


@bp.route("/<int:assignment_id>")
def detail(assignment_id):
    assignment = get_assignment_with_context(assignment_id)
    actor = resolve_demo_actor(
        current_user=get_current_user(),
        requested_user_id=_optional_int(request.args.get("actor_user_id")),
    )
    if not can_view_assignment(assignment, actor):
        flash("Просмотр поручения недоступен в текущем контексте.", "error")
        return redirect(_fallback_context_url(_context_from_assignment(assignment)))
    assignment_card = build_assignment_card(assignment)
    status_form = CommitteeAssignmentStatusForm()
    status_form.status.data = assignment.status
    return render_template(
        "assignments/detail.html",
        assignment=assignment,
        assignment_card=assignment_card,
        decision_link=resolve_decision_link(assignment.committee_decision),
        output_link=resolve_output_link(
            assignment.related_output_type,
            assignment.related_output_id,
            project=assignment.project,
        ),
        actor=actor,
        demo_mode=False,
        can_manage=can_manage_assignment(assignment, actor),
        can_complete=can_complete_assignment(assignment, actor),
        status_form=status_form,
        audit_entries=get_entity_audit("committee_assignment", assignment.id, limit=30),
        related_audit_entries=_build_related_audit(assignment),
    )


@bp.route("/<int:assignment_id>/edit", methods=["GET", "POST"])
def edit(assignment_id):
    assignment = get_assignment_with_context(assignment_id)
    actor = resolve_demo_actor(
        current_user=get_current_user(),
        requested_user_id=_optional_int(request.values.get("actor_user_id")),
    )
    if not can_manage_assignment(assignment, actor):
        flash("Изменение поручения недоступно в текущем контексте.", "error")
        return redirect(url_for("assignments.detail", assignment_id=assignment.id))

    form = CommitteeAssignmentForm(obj=assignment)
    build_assignment_form_choices(form)
    if request.method == "GET":
        form.related_output_type.data = assignment.related_output_type or ""

    if form.validate_on_submit():
        assignment.title = form.title.data.strip()
        assignment.description = form.description.data or ""
        assignment.assignee_user_id = form.assignee_user_id.data
        assignment.assignee_role = form.assignee_role.data or ""
        assignment.due_date = form.due_date.data
        assignment.priority = form.priority.data
        assignment.related_output_type = form.related_output_type.data or assignment.related_output_type
        apply_assignment_completion(
            assignment,
            actor=actor,
            status=form.status.data,
            resolution_note=form.resolution_note.data or "",
        )
        log_audit(
            "committee_assignment",
            assignment.id,
            "updated",
            f"Обновлены параметры поручения: {assignment.title}.",
            actor=actor.full_name,
        )
        db.session.commit()
        flash("Поручение обновлено.", "success")
        return redirect(url_for("assignments.detail", assignment_id=assignment.id))

    context = _context_from_assignment(assignment)
    return render_template(
        "assignments/form.html",
        form=form,
        title=f"Редактирование поручения #{assignment.id}",
        context=context,
        actor=actor,
        assignment=assignment,
        is_edit=True,
    )


@bp.route("/<int:assignment_id>/status", methods=["POST"])
def update_status(assignment_id):
    assignment = get_assignment_with_context(assignment_id)
    actor = resolve_demo_actor(
        current_user=get_current_user(),
        requested_user_id=_optional_int(request.form.get("actor_user_id")),
    )
    if not can_complete_assignment(assignment, actor):
        flash("Изменение статуса поручения недоступно в текущем контексте.", "error")
        return redirect(url_for("assignments.detail", assignment_id=assignment.id))

    form = CommitteeAssignmentStatusForm()
    if form.validate_on_submit():
        old_status = assignment_effective_status(assignment)
        apply_assignment_completion(
            assignment,
            actor=actor,
            status=form.status.data,
            resolution_note=form.resolution_note.data or "",
        )
        log_audit(
            "committee_assignment",
            assignment.id,
            "status_updated",
            f"Статус поручения изменен: {old_status} -> {assignment_effective_status(assignment)}.",
            actor=actor.full_name,
        )
        db.session.commit()
        flash("Статус поручения обновлен.", "success")
    else:
        flash("Проверьте форму статуса поручения.", "error")
    return redirect(url_for("assignments.detail", assignment_id=assignment.id))


def _resolve_creation_context(source):
    decision = CommitteeDecision.query.get(_optional_int(source.get("committee_decision_id")))
    project = Project.query.get(_optional_int(source.get("project_id")))
    initiative = Initiative.query.get(_optional_int(source.get("initiative_id")))
    related_output_type = (source.get("related_output_type") or "").strip() or None
    related_output_id = _optional_int(source.get("related_output_id"))

    if decision is not None:
        if decision.entity_type == "initiative" and initiative is None:
            initiative = Initiative.query.get(decision.entity_id)
        elif decision.entity_type == "project" and project is None:
            project = Project.query.get(decision.entity_id)
        elif decision.entity_type == "change_request" and related_output_id is None:
            related_output_type = "change_request"
            related_output_id = decision.entity_id
        elif decision.entity_type == "closure" and related_output_id is None:
            related_output_type = "closure"
            related_output_id = decision.entity_id

    if related_output_type == "change_request" and related_output_id:
        change = ChangeRequest.query.get(related_output_id)
        if change is not None and project is None:
            project = change.project
        if change is not None and initiative is None:
            initiative = change.project.initiative

    if related_output_type == "closure" and related_output_id:
        closure = ProjectClosure.query.get(related_output_id)
        if closure is not None and project is None:
            project = closure.project
        if closure is not None and initiative is None:
            initiative = closure.project.initiative

    if related_output_type == "project_open" and project is None and related_output_id:
        project = Project.query.get(related_output_id)
    if project is not None and initiative is None:
        initiative = project.initiative
    if related_output_type is None and decision is not None:
        related_output_type = {
            "initiative": "initiative",
            "project": "project_open",
            "change_request": "change_request",
            "closure": "closure",
        }.get(decision.entity_type)
        related_output_id = related_output_id or (project.id if related_output_type == "project_open" and project else decision.entity_id)

    fallback_url = _fallback_context_url(decision, project, initiative, related_output_type, related_output_id)
    return {
        "decision": decision,
        "project": project,
        "initiative": initiative,
        "related_output_type": related_output_type,
        "related_output_id": related_output_id,
        "fallback_url": fallback_url,
    }


def _fill_assignment_defaults(form, context, actor):
    decision = context["decision"]
    project = context["project"]
    initiative = context["initiative"]
    output_type = context["related_output_type"] or "project_open"
    form.status.data = "new"
    form.priority.data = "high" if decision and decision.status in {"pending", "rework"} else "medium"
    form.related_output_type.data = output_type if output_type in OUTPUT_TYPE_LABELS else ""
    form.assignee_role.data = "project_office"
    if actor is not None:
        form.assignee_user_id.data = actor.id
    if decision and decision.meeting_date:
        form.due_date.data = decision.meeting_date + timedelta(days=14 if decision.status == "approved" else 7)

    if initiative is not None and decision and decision.entity_type == "initiative":
        form.title.data = "Подготовить материалы к повторному рассмотрению" if decision.status == "rework" else "Подготовить уточнённый расчёт эффекта"
        form.description.data = decision.summary or f"Исполнить поручение по инициативе {initiative.code}."
    elif output_type == "change_request":
        form.title.data = "Актуализировать материалы по изменению проекта"
        form.description.data = decision.summary or "Доработать пакет изменения и подготовить материалы к повторному рассмотрению."
    elif output_type == "closure":
        form.title.data = "Подготовить подтверждение итогов закрытия"
        form.description.data = decision.summary or "Зафиксировать результаты, замечания и материалы по закрытию проекта."
    elif project is not None:
        form.title.data = "Актуализировать паспорт проекта с учетом замечаний"
        form.description.data = decision.summary or f"Исполнить поручение по проекту {project.code}."


def _next_sort_order(committee_decision_id):
    max_value = (
        db.session.query(db.func.max(CommitteeAssignment.sort_order))
        .filter_by(committee_decision_id=committee_decision_id)
        .scalar()
        or 0
    )
    return int(max_value) + 1


def _log_assignment_created(assignment, actor):
    log_audit(
        "committee_assignment",
        assignment.id,
        "created",
        f"Создано поручение: {assignment.title}.",
        actor=actor.full_name,
    )
    log_audit(
        "committee_decision",
        assignment.committee_decision_id,
        "committee_assignment_created",
        f"По решению создано поручение: {assignment.title}.",
        actor=actor.full_name,
    )
    if assignment.project_id:
        log_audit(
            "project",
            assignment.project_id,
            "committee_assignment_created",
            f"Создано поручение коллегиального органа: {assignment.title}.",
            actor=actor.full_name,
        )
    if assignment.initiative_id:
        log_audit(
            "initiative",
            assignment.initiative_id,
            "committee_assignment_created",
            f"Создано поручение коллегиального органа: {assignment.title}.",
            actor=actor.full_name,
        )


def _context_from_assignment(assignment):
    return {
        "decision": assignment.committee_decision,
        "project": assignment.project,
        "initiative": assignment.initiative,
        "related_output_type": assignment.related_output_type,
        "related_output_id": assignment.related_output_id,
        "fallback_url": url_for("assignments.detail", assignment_id=assignment.id),
    }


def _build_related_audit(assignment):
    rows = []
    if assignment.project_id:
        rows.extend(get_entity_audit("project", assignment.project_id, limit=6))
    elif assignment.initiative_id:
        rows.extend(get_entity_audit("initiative", assignment.initiative_id, limit=6))
    rows.sort(key=lambda item: item.created_at, reverse=True)
    return rows[:6]


def _fallback_context_url(decision, project, initiative, related_output_type, related_output_id):
    if related_output_type == "change_request" and related_output_id:
        return url_for("changes.detail", change_id=related_output_id, tab="committee")
    if related_output_type == "closure" and related_output_id:
        return url_for("closures.detail", closure_id=related_output_id, tab="committee")
    if related_output_type == "project_open" and project is not None:
        return url_for("projects.output_detail", project_id=project.id)
    if initiative is not None and decision is not None and decision.entity_type == "initiative":
        return url_for("initiatives.detail", initiative_id=initiative.id, tab="history")
    if project is not None:
        return url_for("projects.detail", project_id=project.id, tab="documents")
    if initiative is not None:
        return url_for("initiatives.detail", initiative_id=initiative.id, tab="history")
    return url_for("main.analytics")


def _optional_int(value):
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
