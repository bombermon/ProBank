from flask import Blueprint, flash, redirect, render_template, request, url_for

from ..extensions import db
from ..forms import ChangeRequestForm, CommitteeDecisionForm, DocumentUploadForm, RemarkForm, RemarkStatusForm
from ..models import ChangeRequest, CommitteeDecision, Project
from ..services.committee_assignments import (
    build_assignment_cards,
    query_output_assignments,
    query_project_assignments,
)
from ..utils import (
    create_project_version,
    get_entity_documents,
    get_entity_attachments,
    get_entity_audit,
    get_entity_output,
    get_entity_remarks,
    get_or_create_management_output,
    get_output_documents,
    get_output_remarks,
    log_audit,
    next_change_code,
    prepare_document_upload_form,
    prepare_remark_form,
    prepare_remark_status_form,
    save_attachment,
)
from ..services.current_user import get_current_user

bp = Blueprint("changes", __name__)


def _assignment_create_url(decision, *, project=None, initiative=None, related_output_type=None, related_output_id=None):
    if decision is None:
        return None
    return url_for(
        "assignments.new",
        committee_decision_id=decision.id,
        project_id=project.id if project else "",
        initiative_id=initiative.id if initiative else "",
        related_output_type=related_output_type or "",
        related_output_id=related_output_id or "",
    )


def _change_lifecycle(change_request):
    if change_request.status in ("approved", "implemented"):
        return {"label": "Утверждено", "tone": "emerald"}
    if change_request.status == "rejected":
        return {"label": "Отменено", "tone": "red"}
    if change_request.status == "draft":
        return {"label": "Разработка", "tone": "slate"}
    return {"label": "Проработка", "tone": "bank"}


@bp.route("/")
def list_changes():
    change_requests = ChangeRequest.query.order_by(ChangeRequest.updated_at.desc()).all()
    return render_template("changes/list.html", change_requests=change_requests)


@bp.route("/project/<int:project_id>/new", methods=["GET", "POST"])
def new(project_id):
    project = Project.query.get_or_404(project_id)
    form = ChangeRequestForm()
    if form.validate_on_submit():
        change_request = ChangeRequest(
            project_id=project.id,
            code=next_change_code(project),
            title=form.title.data.strip(),
            description=form.description.data or "",
            status=form.status.data,
            old_budget_amount=project.budget_amount,
            new_budget_amount=form.new_budget_amount.data,
            old_start_date=project.start_date,
            new_start_date=form.new_start_date.data,
            old_end_date=project.end_date,
            new_end_date=form.new_end_date.data,
            old_effect=project.expected_effect or "",
            new_effect=form.new_effect.data or "",
            old_risk_summary=project.risk_summary or "",
            new_risk_summary=form.new_risk_summary.data or "",
            old_scope_summary=project.scope_summary or "",
            new_scope_summary=form.new_scope_summary.data or "",
        )
        db.session.add(change_request)
        db.session.flush()
        log_audit(
            "change_request",
            change_request.id,
            "created",
            f"Создан запрос на изменение для проекта {project.code}.",
        )
        db.session.commit()
        flash("Запрос на изменение создан.", "success")
        return redirect(url_for("changes.detail", change_id=change_request.id))

    if not form.is_submitted():
        form.status.data = "draft"
        form.new_budget_amount.data = project.budget_amount
        form.new_start_date.data = project.start_date
        form.new_end_date.data = project.end_date
        form.new_effect.data = project.expected_effect
        form.new_risk_summary.data = project.risk_summary
        form.new_scope_summary.data = project.scope_summary

    return render_template(
        "changes/form.html",
        form=form,
        project=project,
        title=f"Новое изменение по проекту {project.code}",
    )


@bp.route("/<int:change_id>")
def detail(change_id):
    current_user = get_current_user()
    change_request = ChangeRequest.query.get_or_404(change_id)
    decisions = (
        CommitteeDecision.query.filter_by(
            entity_type="change_request", entity_id=change_request.id
        )
        .order_by(CommitteeDecision.created_at.desc())
        .all()
    )
    project_decisions = (
        CommitteeDecision.query.filter_by(
            entity_type="project", entity_id=change_request.project_id
        )
        .order_by(CommitteeDecision.created_at.desc())
        .all()
    )
    decision_form = CommitteeDecisionForm()
    decision_form.decision_type.data = "change"
    active_tab = request.args.get("tab", "about")
    if active_tab not in {"about", "comparison", "committee", "remarks", "files", "history"}:
        active_tab = "about"
    output_assignment_cards = build_assignment_cards(
        query_output_assignments("change_request", change_request.id)
    )
    project_assignment_cards = build_assignment_cards(
        query_project_assignments(change_request.project_id)
    )
    output = get_or_create_management_output(
        "change",
        "change_request",
        change_request.id,
        project_id=change_request.project_id,
        initiative_id=change_request.project.initiative_id if change_request.project else None,
        title=f"{change_request.code}: {change_request.title}",
        status=decisions[0].status if decisions else change_request.status,
        committee_decision_id=decisions[0].id if decisions else None,
        created_by=decisions[0].committee_name if decisions else "system",
    )
    return_url = request.full_path if request.query_string else request.path
    change_remarks = get_entity_remarks("change_request", change_request.id)
    remark_form = prepare_remark_form(
        RemarkForm(),
        entity_type="change_request",
        entity_id=change_request.id,
        project_id=change_request.project_id,
        initiative_id=change_request.project.initiative_id if change_request.project else None,
        output_id=output.id,
        related_output_type="change",
        related_output_id=change_request.id,
        section_key=active_tab,
        return_url=return_url,
        current_user=current_user,
    )
    return render_template(
        "changes/detail.html",
        change_request=change_request,
        decisions=decisions,
        project_decisions=project_decisions,
        decision_form=decision_form,
        upload_form=prepare_document_upload_form(DocumentUploadForm(), document_type="change"),
        attachments=get_entity_attachments("change_request", change_request.id),
        documents=get_entity_documents("change_request", change_request.id),
        output=output,
        output_documents=get_output_documents("change", change_request.id),
        remarks=change_remarks,
        output_remarks=get_output_remarks("change", change_request.id),
        remark_form=remark_form,
        remark_status_form=prepare_remark_status_form(
            RemarkStatusForm(),
            change_remarks[0],
            return_url=return_url,
            current_user=current_user,
        ) if change_remarks else RemarkStatusForm(),
        audit_entries=get_entity_audit("change_request", change_request.id, limit=40),
        active_tab=active_tab,
        lifecycle=_change_lifecycle(change_request),
        project_assignments=project_assignment_cards,
        output_assignments=output_assignment_cards,
        output_assignment_create_url=_assignment_create_url(
            decisions[0] if decisions else None,
            project=change_request.project,
            initiative=change_request.project.initiative if change_request.project else None,
            related_output_type="change_request",
            related_output_id=change_request.id,
        ),
        project_assignment_create_url=_assignment_create_url(
            project_decisions[0] if project_decisions else None,
            project=change_request.project,
            initiative=change_request.project.initiative if change_request.project else None,
            related_output_type="project_open",
            related_output_id=change_request.project_id,
        ),
    )


@bp.route("/<int:change_id>/edit", methods=["GET", "POST"])
def edit(change_id):
    change_request = ChangeRequest.query.get_or_404(change_id)
    form = ChangeRequestForm(obj=change_request)
    if form.validate_on_submit():
        change_request.title = form.title.data.strip()
        change_request.description = form.description.data or ""
        change_request.status = form.status.data
        change_request.new_budget_amount = form.new_budget_amount.data
        change_request.new_start_date = form.new_start_date.data
        change_request.new_end_date = form.new_end_date.data
        change_request.new_effect = form.new_effect.data or ""
        change_request.new_risk_summary = form.new_risk_summary.data or ""
        change_request.new_scope_summary = form.new_scope_summary.data or ""
        log_audit(
            "change_request",
            change_request.id,
            "updated",
            "Изменены параметры запроса на изменение.",
        )
        db.session.commit()
        flash("Изменение сохранено.", "success")
        return redirect(url_for("changes.detail", change_id=change_request.id))
    return render_template(
        "changes/form.html",
        form=form,
        project=change_request.project,
        title=f"Редактирование {change_request.code}",
        change_request=change_request,
    )


@bp.route("/<int:change_id>/apply", methods=["POST"])
def apply_change(change_id):
    change_request = ChangeRequest.query.get_or_404(change_id)
    project = change_request.project
    if change_request.status not in ("approved", "implemented"):
        flash("Сначала утвердите изменение.", "error")
        return redirect(url_for("changes.detail", change_id=change_request.id))

    project.budget_amount = change_request.new_budget_amount
    project.start_date = change_request.new_start_date
    project.end_date = change_request.new_end_date
    project.expected_effect = change_request.new_effect or ""
    project.risk_summary = change_request.new_risk_summary or ""
    project.scope_summary = change_request.new_scope_summary or ""
    change_request.status = "implemented"
    create_project_version(
        project,
        version_type="change",
        change_request_id=change_request.id,
    )
    log_audit(
        "change_request",
        change_request.id,
        "implemented",
        f"Изменение применено к проекту {project.code}.",
    )
    log_audit(
        "project",
        project.id,
        "changed",
        f"Применено изменение {change_request.code}.",
    )
    db.session.commit()
    flash("Изменение применено к проекту, версия сохранена.", "success")
    return redirect(url_for("projects.detail", project_id=project.id, tab="documents"))


@bp.route("/<int:change_id>/decision", methods=["POST"])
def add_decision(change_id):
    change_request = ChangeRequest.query.get_or_404(change_id)
    form = CommitteeDecisionForm()
    if form.validate_on_submit():
        decision = CommitteeDecision(
            entity_type="change_request",
            entity_id=change_request.id,
            decision_type=form.decision_type.data,
            committee_name=form.committee_name.data or "",
            protocol_number=form.protocol_number.data or "",
            meeting_date=form.meeting_date.data,
            status=form.status.data,
            summary=form.summary.data or "",
        )
        db.session.add(decision)
        if form.status.data == "approved":
            change_request.status = "approved"
        elif form.status.data == "rejected":
            change_request.status = "rejected"
        elif form.status.data == "rework":
            change_request.status = "review"
        log_audit(
            "change_request",
            change_request.id,
            "committee_decision",
            f"Решение по изменению: {form.status.data}.",
        )
        db.session.commit()
        flash("Решение по изменению сохранено.", "success")
    else:
        flash("Не удалось сохранить решение.", "error")
    return redirect(url_for("changes.detail", change_id=change_request.id, tab="committee"))


@bp.route("/<int:change_id>/upload", methods=["POST"])
def upload_document(change_id):
    change_request = ChangeRequest.query.get_or_404(change_id)
    form = DocumentUploadForm()
    group_key = (request.form.get("group_key") or "").strip()[:64] or None
    if form.validate_on_submit() and form.file.data:
        save_attachment(
            form.file.data,
            "change_request",
            change_request.id,
            group_key=group_key,
            document_type=form.document_type.data,
            document_status=form.status.data,
            version=form.version.data,
            title=form.title.data,
            related_output_type="change",
            related_output_id=change_request.id,
            project_id=change_request.project_id,
            initiative_id=change_request.project.initiative_id if change_request.project else None,
        )
        log_audit(
            "change_request",
            change_request.id,
            "attachment_uploaded",
            "Загружено вложение.",
        )
        db.session.commit()
        flash("Файл прикреплен к изменению.", "success")
    else:
        flash("Выберите файл для загрузки.", "error")
    return redirect(url_for("changes.detail", change_id=change_request.id, tab="files"))
