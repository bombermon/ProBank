from flask import Blueprint, flash, redirect, render_template, request, url_for

from ..extensions import db
from ..forms import CommitteeDecisionForm, DocumentUploadForm, ProjectClosureForm, RemarkForm, RemarkStatusForm
from ..models import CommitteeDecision, Project, ProjectClosure
from ..services.committee_assignments import (
    build_assignment_cards,
    query_output_assignments,
    query_project_assignments,
)
from ..utils import (
    get_entity_documents,
    get_entity_attachments,
    get_entity_audit,
    get_entity_remarks,
    get_or_create_management_output,
    get_output_documents,
    get_output_remarks,
    log_audit,
    prepare_document_upload_form,
    prepare_remark_form,
    prepare_remark_status_form,
    save_attachment,
)
from ..services.current_user import get_current_user

bp = Blueprint("closures", __name__)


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


def _closure_lifecycle(closure):
    if closure.status == "closed":
        return {"label": "Утверждено", "tone": "emerald"}
    if closure.status == "approved":
        return {"label": "Утверждено", "tone": "emerald"}
    if closure.status == "draft":
        return {"label": "Разработка", "tone": "slate"}
    return {"label": "Проработка", "tone": "bank"}


@bp.route("/")
def list_closures():
    closures = ProjectClosure.query.order_by(ProjectClosure.updated_at.desc()).all()
    projects_without_closure = (
        Project.query.filter(Project.closure == None).order_by(Project.name).all()  # noqa: E711
    )
    return render_template(
        "closures/list.html",
        closures=closures,
        projects_without_closure=projects_without_closure,
    )


@bp.route("/project/<int:project_id>", methods=["GET", "POST"])
def upsert(project_id):
    project = Project.query.get_or_404(project_id)
    closure = project.closure or ProjectClosure(project_id=project.id)
    form = ProjectClosureForm(obj=closure)

    if not form.is_submitted() and project.closure is None:
        form.status.data = "draft"
        form.actual_start_date.data = project.start_date
        form.actual_end_date.data = project.end_date
        form.actual_budget_amount.data = project.budget_amount
        form.actual_effect.data = project.expected_effect

    if form.validate_on_submit():
        closure.status = form.status.data
        closure.actual_start_date = form.actual_start_date.data
        closure.actual_end_date = form.actual_end_date.data
        closure.actual_budget_amount = form.actual_budget_amount.data
        closure.actual_effect = form.actual_effect.data or ""
        closure.result_summary = form.result_summary.data or ""
        closure.lessons_learned = form.lessons_learned.data or ""
        if project.closure is None:
            db.session.add(closure)
        project.status = "closing" if closure.status != "closed" else "closed"
        db.session.flush()
        log_audit(
            "closure",
            closure.id,
            "saved",
            f"Карточка закрытия проекта {project.code} сохранена.",
        )
        log_audit(
            "project",
            project.id,
            "closure_updated",
            f"Статус закрытия: {closure.status}.",
        )
        db.session.commit()
        flash("Карточка закрытия сохранена.", "success")
        return redirect(url_for("closures.detail", closure_id=closure.id))

    return render_template(
        "closures/form.html",
        form=form,
        project=project,
        closure=closure if closure.id else None,
        title=f"Закрытие проекта {project.code}",
    )


@bp.route("/<int:closure_id>")
def detail(closure_id):
    current_user = get_current_user()
    closure = ProjectClosure.query.get_or_404(closure_id)
    decisions = (
        CommitteeDecision.query.filter_by(entity_type="closure", entity_id=closure.id)
        .order_by(CommitteeDecision.created_at.desc())
        .all()
    )
    project_decisions = (
        CommitteeDecision.query.filter_by(entity_type="project", entity_id=closure.project_id)
        .order_by(CommitteeDecision.created_at.desc())
        .all()
    )
    decision_form = CommitteeDecisionForm()
    decision_form.decision_type.data = "closure"
    active_tab = request.args.get("tab", "about")
    if active_tab not in {"about", "results", "committee", "remarks", "files", "history"}:
        active_tab = "about"
    output_assignment_cards = build_assignment_cards(
        query_output_assignments("closure", closure.id)
    )
    project_assignment_cards = build_assignment_cards(
        query_project_assignments(closure.project_id)
    )
    output = get_or_create_management_output(
        "closure",
        "closure",
        closure.id,
        project_id=closure.project_id,
        initiative_id=closure.project.initiative_id if closure.project else None,
        title=f"Закрытие проекта {closure.project.code if closure.project else closure.id}",
        status=decisions[0].status if decisions else closure.status,
        committee_decision_id=decisions[0].id if decisions else None,
        created_by=decisions[0].committee_name if decisions else "system",
    )
    return_url = request.full_path if request.query_string else request.path
    closure_remarks = get_entity_remarks("closure", closure.id)
    remark_form = prepare_remark_form(
        RemarkForm(),
        entity_type="closure",
        entity_id=closure.id,
        project_id=closure.project_id,
        initiative_id=closure.project.initiative_id if closure.project else None,
        output_id=output.id,
        related_output_type="closure",
        related_output_id=closure.id,
        section_key=active_tab,
        return_url=return_url,
        current_user=current_user,
    )
    return render_template(
        "closures/detail.html",
        closure=closure,
        project=closure.project,
        decisions=decisions,
        project_decisions=project_decisions,
        decision_form=decision_form,
        upload_form=prepare_document_upload_form(DocumentUploadForm(), document_type="closure"),
        attachments=get_entity_attachments("closure", closure.id),
        documents=get_entity_documents("closure", closure.id),
        output=output,
        output_documents=get_output_documents("closure", closure.id),
        remarks=closure_remarks,
        output_remarks=get_output_remarks("closure", closure.id),
        remark_form=remark_form,
        remark_status_form=prepare_remark_status_form(
            RemarkStatusForm(),
            closure_remarks[0],
            return_url=return_url,
            current_user=current_user,
        ) if closure_remarks else RemarkStatusForm(),
        audit_entries=get_entity_audit("closure", closure.id, limit=40),
        active_tab=active_tab,
        lifecycle=_closure_lifecycle(closure),
        project_assignments=project_assignment_cards,
        output_assignments=output_assignment_cards,
        output_assignment_create_url=_assignment_create_url(
            decisions[0] if decisions else None,
            project=closure.project,
            initiative=closure.project.initiative if closure.project else None,
            related_output_type="closure",
            related_output_id=closure.id,
        ),
        project_assignment_create_url=_assignment_create_url(
            project_decisions[0] if project_decisions else None,
            project=closure.project,
            initiative=closure.project.initiative if closure.project else None,
            related_output_type="project_open",
            related_output_id=closure.project_id,
        ),
    )


@bp.route("/<int:closure_id>/decision", methods=["POST"])
def add_decision(closure_id):
    closure = ProjectClosure.query.get_or_404(closure_id)
    form = CommitteeDecisionForm()
    if form.validate_on_submit():
        decision = CommitteeDecision(
            entity_type="closure",
            entity_id=closure.id,
            decision_type=form.decision_type.data,
            committee_name=form.committee_name.data or "",
            protocol_number=form.protocol_number.data or "",
            meeting_date=form.meeting_date.data,
            status=form.status.data,
            summary=form.summary.data or "",
        )
        db.session.add(decision)
        if form.status.data == "approved":
            closure.status = "closed"
            closure.project.status = "closed"
        elif form.status.data == "rework":
            closure.status = "review"
            closure.project.status = "closing"
        elif form.status.data == "rejected":
            closure.status = "review"
            closure.project.status = "active"
        log_audit(
            "closure",
            closure.id,
            "committee_decision",
            f"Решение по закрытию: {form.status.data}.",
        )
        log_audit(
            "project",
            closure.project_id,
            "closure_decision",
            f"Результат комитета по закрытию: {form.status.data}.",
        )
        db.session.commit()
        flash("Решение по закрытию сохранено.", "success")
    else:
        flash("Не удалось сохранить решение.", "error")
    return redirect(url_for("closures.detail", closure_id=closure.id, tab="committee"))


@bp.route("/<int:closure_id>/upload", methods=["POST"])
def upload_document(closure_id):
    closure = ProjectClosure.query.get_or_404(closure_id)
    form = DocumentUploadForm()
    group_key = (request.form.get("group_key") or "").strip()[:64] or None
    if form.validate_on_submit() and form.file.data:
        save_attachment(
            form.file.data,
            "closure",
            closure.id,
            group_key=group_key,
            document_type=form.document_type.data,
            document_status=form.status.data,
            version=form.version.data,
            title=form.title.data,
            related_output_type="closure",
            related_output_id=closure.id,
            project_id=closure.project_id,
            initiative_id=closure.project.initiative_id if closure.project else None,
        )
        log_audit("closure", closure.id, "attachment_uploaded", "Загружено вложение.")
        db.session.commit()
        flash("Файл прикреплен к закрытию.", "success")
    else:
        flash("Выберите файл для загрузки.", "error")
    return redirect(url_for("closures.detail", closure_id=closure.id, tab="files"))
