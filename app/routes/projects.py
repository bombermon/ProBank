from datetime import date, datetime
from io import BytesIO

from flask import Blueprint, abort, flash, redirect, render_template, request, send_file, url_for

from ..extensions import db
from ..forms import (
    ApprovalForm,
    BudgetLineForm,
    CommitteeDecisionForm,
    DocumentUploadForm,
    EffectMetricForm,
    ProjectForm,
    ProjectRiskForm,
    RemarkForm,
    RemarkStatusForm,
)
from ..lookups import ASSIGNMENT_STATUS_CHOICES, DOCUMENT_TYPE_LABELS, OUTPUT_TYPE_LABELS
from ..models import (
    BudgetLine,
    CommitteeDecision,
    EffectMetric,
    Initiative,
    Project,
    ProjectApproval,
    ProjectRisk,
    Task,
    User,
)
from ..services import get_ai_agent
from ..services.committee_assignments import (
    build_assignment_cards,
    query_output_assignments,
    query_project_assignments,
)
from ..services.project_passport import (
    build_project_passport_context,
    render_project_passport_pdf,
)
from ..utils import (
    create_project_version,
    ensure_project_approvals,
    get_entity_documents,
    get_entity_attachments,
    get_entity_audit,
    get_entity_output,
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

bp = Blueprint("projects", __name__)


def _assignment_status_options():
    return [("all", "Все статусы"), *ASSIGNMENT_STATUS_CHOICES]


def _sanitize_assignment_status(value):
    allowed = {item[0] for item in _assignment_status_options()}
    return value if value in allowed else "all"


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


def _fill_initiative_choices(form: ProjectForm, current_project=None):
    choices = []
    initiatives = Initiative.query.order_by(Initiative.code).all()
    for initiative in initiatives:
        linked_project = Project.query.filter_by(initiative_id=initiative.id).first()
        if linked_project and (current_project is None or linked_project.id != current_project.id):
            continue
        if initiative.status not in ("approved", "project_created") and (
            current_project is None or initiative.id != current_project.initiative_id
        ):
            continue
        choices.append((initiative.id, f"{initiative.code} - {initiative.name}"))
    form.initiative_id.choices = choices


def _approval_form(approval):
    form = ApprovalForm(prefix=f"approval_{approval.approval_type}", obj=approval)
    form.approval_type.data = approval.approval_type
    return form


def _planning_years(start_date, end_date):
    start_year = start_date.year if start_date else date.today().year
    end_year = end_date.year if end_date else start_year + 1
    if end_year < start_year:
        end_year = start_year
    years = list(range(start_year, min(end_year, start_year + 2) + 1))
    while len(years) < 2:
        years.append(years[-1] + 1 if years else date.today().year)
    return years[:3]


def _spread_amount(total, years):
    if not years:
        return []
    total = float(total or 0)
    if total <= 0:
        return [0.0 for _ in years]
    weights = [max(len(years) - idx, 1) for idx in range(len(years))]
    weight_sum = sum(weights) or 1
    values = [round(total * weight / weight_sum, 2) for weight in weights]
    delta = round(total - sum(values), 2)
    values[-1] = round(values[-1] + delta, 2)
    return values


def _project_lifecycle(project):
    active_change = next(
        (
            change
            for change in project.change_requests
            if change.status in ("draft", "review", "approved")
        ),
        None,
    )
    if project.status == "closed":
        return {"label": "Закрыт", "tone": "slate"}
    if active_change is not None:
        return {"label": "На изменении", "tone": "amber"}
    if project.status == "active":
        return {"label": "Действующий", "tone": "emerald"}
    return {"label": "На открытии", "tone": "bank"}


def _project_roles(project):
    project_manager = User.query.filter_by(role="project_manager").order_by(User.id).first()
    finance_user = User.query.filter_by(role="finance").order_by(User.id).first()
    business_user = User.query.filter_by(role="business").order_by(User.id).first()
    return [
        {
            "title": "Руководитель проекта",
            "value": project_manager.full_name if project_manager else "Будет назначен позже",
            "is_mock": project_manager is None,
        },
        {
            "title": "Бизнес-владелец",
            "value": project.initiative.business_owner
            if project.initiative and project.initiative.business_owner
            else (business_user.full_name if business_user else "Будет назначен позже"),
            "is_mock": not bool(project.initiative and project.initiative.business_owner) and business_user is None,
        },
        {
            "title": "Финансовый куратор",
            "value": finance_user.full_name if finance_user else "Будет назначен позже",
            "is_mock": finance_user is None,
        },
    ]


def _project_calendar_rows(tasks):
    rows = []
    today = date.today()
    status_map = {
        "todo": "В работе",
        "in_progress": "В работе",
        "review": "На валидации",
        "done": "Подтверждено",
    }
    for task in tasks:
        overdue = bool(task.due_date and task.due_date < today and task.status != "done")
        rows.append(
            {
                "task": task,
                "milestone": task.parent_task.title
                if task.parent_task
                else ("Основная веха" if task.type_ in ("epic", "story") else "Операционный контур"),
                "status_label": status_map.get(task.status, task.status),
                "health_label": "Просрочено" if overdue else "В норме",
                "health_tone": "red" if overdue else "emerald",
            }
        )
    return rows


def _project_resources(project):
    years = _planning_years(project.start_date, project.end_date)
    task_count = max(len(project.tasks), 3)
    return {
        "years": years,
        "teams": [
            {
                "label": "Проектный офис",
                "workdays": [task_count * 8 + idx * 10 for idx, _ in enumerate(years)],
                "money": [round(float(project.budget_amount or 0) * ratio, 2) for ratio in (0.08, 0.06, 0.04)[: len(years)]],
            },
            {
                "label": "Бизнес-команда",
                "workdays": [task_count * 6 + idx * 8 for idx, _ in enumerate(years)],
                "money": [round(float(project.budget_amount or 0) * ratio, 2) for ratio in (0.12, 0.1, 0.08)[: len(years)]],
            },
            {
                "label": "ИТ-команда",
                "workdays": [task_count * 16 + idx * 14 for idx, _ in enumerate(years)],
                "money": [round(float(project.budget_amount or 0) * ratio, 2) for ratio in (0.3, 0.24, 0.18)[: len(years)]],
            },
            {
                "label": "Инфраструктура",
                "workdays": [task_count * 5 + idx * 5 for idx, _ in enumerate(years)],
                "money": [round(float(project.budget_amount or 0) * ratio, 2) for ratio in (0.1, 0.08, 0.06)[: len(years)]],
            },
        ],
        "is_mock": True,
    }


def _project_finance(project):
    years = _planning_years(project.start_date, project.end_date)
    planned_total = float(project.budget_amount or 0)
    budget_lines_total = float(project.total_budget_lines() or 0)
    return {
        "years": years,
        "cost_breakdown": [
            {
                "label": "Стоимость проекта",
                "values": _spread_amount(planned_total, years),
            },
            {
                "label": "Сумма статей бюджета",
                "values": _spread_amount(budget_lines_total or planned_total * 0.84, years),
            },
        ],
        "indicators": [
            {
                "title": "NPV",
                "value": round(planned_total * 0.14, 2) if planned_total else 0,
                "note": "Черновой расчет до интеграции с системой бюджетирования",
                "is_mock": True,
            },
            {
                "title": "Срок окупаемости",
                "value": "28 мес." if planned_total else "Будет рассчитан",
                "note": "Черновой расчет до интеграции с системой бюджетирования",
                "is_mock": True,
            },
        ],
    }


def _output_status(item_status):
    mapping = {
        "approved": ("Утверждено", "emerald"),
        "implemented": ("Утверждено", "emerald"),
        "draft": ("Разработка", "slate"),
        "review": ("Проработка", "bank"),
        "rejected": ("Отменено", "red"),
        "closed": ("Утверждено", "emerald"),
    }
    return mapping.get(item_status, ("Проработка", "bank"))


def _project_output_items(project):
    project_decisions = sorted(
        project and [item for item in CommitteeDecision.query.filter_by(entity_type="project", entity_id=project.id).all()],
        key=lambda item: item.created_at,
        reverse=True,
    )
    opening_date = (
        next((item.meeting_date for item in project_decisions if item.meeting_date), None)
        or (project.start_date or project.created_at.date())
    )
    opening_status = "approved" if project.status in ("active", "closing", "closed") else "review"
    outputs = [
        {
            "title": "Открытие проекта",
            "kind": "opening",
            "type_label": OUTPUT_TYPE_LABELS.get("opening", "Открытие проекта"),
            "committee_date": opening_date,
            "status_label": _output_status(opening_status)[0],
            "status_tone": _output_status(opening_status)[1],
            "documents_count": len(get_output_documents("opening", project.id)),
            "remarks_count": len(get_output_remarks("opening", project.id)),
            "url": url_for("projects.output_detail", project_id=project.id),
        }
    ]
    change_requests = sorted(
        project.change_requests,
        key=lambda item: item.updated_at or item.created_at,
        reverse=False,
    )
    for index, change in enumerate(change_requests, start=1):
        change_decisions = CommitteeDecision.query.filter_by(
            entity_type="change_request", entity_id=change.id
        ).all()
        outputs.append(
            {
                "title": f"Запрос на изменение {index}",
                "kind": "change",
                "type_label": OUTPUT_TYPE_LABELS.get("change", "Запрос на изменение"),
                "committee_date": next((item.meeting_date for item in change_decisions if item.meeting_date), None)
                or change.created_at.date(),
                "status_label": _output_status(change.status)[0],
                "status_tone": _output_status(change.status)[1],
                "documents_count": len(get_output_documents("change", change.id)),
                "remarks_count": len(get_output_remarks("change", change.id)),
                "url": url_for("changes.detail", change_id=change.id),
            }
        )
    if project.closure:
        outputs.append(
            {
                "title": "Закрытие проекта",
                "kind": "closure",
                "type_label": OUTPUT_TYPE_LABELS.get("closure", "Закрытие проекта"),
                "committee_date": project.closure.actual_end_date or project.closure.updated_at.date(),
                "status_label": _output_status(project.closure.status)[0],
                "status_tone": _output_status(project.closure.status)[1],
                "documents_count": len(get_output_documents("closure", project.closure.id)),
                "remarks_count": len(get_output_remarks("closure", project.closure.id)),
                "url": url_for("closures.detail", closure_id=project.closure.id),
            }
        )
    else:
        outputs.append(
            {
                "title": "Закрытие проекта",
                "kind": "closure",
                "type_label": OUTPUT_TYPE_LABELS.get("closure", "Закрытие проекта"),
                "committee_date": None,
                "status_label": "Проработка",
                "status_tone": "bank",
                "documents_count": 0,
                "remarks_count": 0,
                "url": url_for("closures.upsert", project_id=project.id),
            }
        )
    return outputs


def _project_file_groups(project):
    project_attachments = get_entity_attachments("project", project.id)
    opening_attachments = [
        attachment
        for attachment in project_attachments
        if attachment.group_key in (None, "", "project_opening")
    ] or project_attachments
    groups = [
        {
            "title": "Открытие проекта",
            "note": "Файлы выхода на коллегиальный орган по открытию проекта.",
            "attachments": opening_attachments,
            "documents": get_output_documents("opening", project.id),
            "upload_group": "project_opening",
            "upload_document_type": "opening",
            "related_output_type": "opening",
            "related_output_id": project.id,
            "upload_url": url_for("projects.upload_document", project_id=project.id),
        }
    ]
    for index, change in enumerate(
        sorted(project.change_requests, key=lambda item: item.updated_at or item.created_at),
        start=1,
    ):
        groups.append(
            {
                "title": f"Запрос на изменение {index}",
                "note": change.title,
                "attachments": get_entity_attachments("change_request", change.id),
                "documents": get_output_documents("change", change.id),
                "upload_group": None,
                "upload_document_type": "change",
                "related_output_type": "change",
                "related_output_id": change.id,
                "upload_url": url_for("changes.upload_document", change_id=change.id),
            }
        )
    if project.closure:
        groups.append(
            {
                "title": "Закрытие проекта",
                "note": "Материалы по выходу на закрытие проекта.",
                "attachments": get_entity_attachments("closure", project.closure.id),
                "documents": get_output_documents("closure", project.closure.id),
                "upload_group": None,
                "upload_document_type": "closure",
                "related_output_type": "closure",
                "related_output_id": project.closure.id,
                "upload_url": url_for("closures.upload_document", closure_id=project.closure.id),
            }
        )
    return groups


@bp.route("/")
def list_projects():
    projects = Project.query.order_by(Project.updated_at.desc()).all()
    return render_template("projects/list.html", projects=projects)


@bp.route("/new", methods=["GET", "POST"])
def new():
    form = ProjectForm()
    _fill_initiative_choices(form)
    if not form.initiative_id.choices:
        flash("Сначала утвердите инициативу, из которой будет открыт проект.", "error")
        return redirect(url_for("initiatives.list_initiatives"))

    if form.validate_on_submit():
        if Project.query.filter_by(code=form.code.data).first():
            flash("Проект с таким кодом уже существует.", "error")
        elif not form.initiative_id.data:
            flash("Выберите инициативу-основание.", "error")
        else:
            initiative = Initiative.query.get_or_404(form.initiative_id.data)
            if initiative.status not in ("approved", "project_created"):
                flash("Можно выбрать только утвержденную инициативу.", "error")
            elif Project.query.filter_by(initiative_id=initiative.id).first():
                flash("Для выбранной инициативы уже существует проект.", "error")
            else:
                project = Project(
                    initiative_id=initiative.id,
                    code=form.code.data,
                    name=form.name.data.strip(),
                    description=form.description.data or "",
                    expected_effect=form.expected_effect.data or "",
                    risk_summary=form.risk_summary.data or "",
                    scope_summary=form.scope_summary.data or "",
                    budget_amount=form.budget_amount.data,
                    currency=(form.currency.data or "RUB").upper()[:8],
                    cost_center=form.cost_center.data or "",
                    department=form.department.data or "",
                    start_date=form.start_date.data,
                    end_date=form.end_date.data,
                    status=form.status.data,
                    risk_level=form.risk_level.data,
                )
                db.session.add(project)
                db.session.flush()
                initiative.status = "project_created"
                ensure_project_approvals(project)
                create_project_version(project, version_type="baseline")
                log_audit("project", project.id, "created", "Создан новый проект.")
                log_audit(
                    "initiative",
                    initiative.id,
                    "project_created",
                    f"Открыт проект {project.code}.",
                )
                db.session.commit()
                flash("Проект создан.", "success")
                return redirect(url_for("projects.detail", project_id=project.id))

    return render_template("projects/form.html", form=form, title="Новый проект")


@bp.route("/<int:project_id>")
def detail(project_id):
    current_user = get_current_user()
    project = Project.query.get_or_404(project_id)
    ensure_project_approvals(project)
    project = Project.query.get_or_404(project_id)
    tasks = (
        Task.query.filter_by(project_id=project.id)
        .order_by(Task.due_date.is_(None), Task.due_date, Task.id)
        .all()
    )
    approvals = {approval.approval_type: approval for approval in project.approvals}
    agent = get_ai_agent()
    ai_meta = agent.meta()
    decisions = (
        CommitteeDecision.query.filter_by(entity_type="project", entity_id=project.id)
        .order_by(CommitteeDecision.created_at.desc())
        .all()
    )
    decision_form = CommitteeDecisionForm()
    decision_form.decision_type.data = "project_open"
    allowed_tabs = {
        "about",
        "schedule",
        "resources",
        "risks",
        "finance",
        "documents",
        "assignments",
        "remarks",
        "files",
        "history",
    }
    active_tab = request.args.get("tab", "about")
    if active_tab not in allowed_tabs:
        active_tab = "about"
    allowed_sections = {
        "summary",
        "links",
        "roles",
        "systems",
        "infrastructure",
        "procurement",
    }
    active_section = request.args.get("section", "summary")
    if active_section not in allowed_sections:
        active_section = "summary"
    resource_unit = request.args.get("resource_unit", "workdays")
    if resource_unit not in {"workdays", "money"}:
        resource_unit = "workdays"
    assignment_status = _sanitize_assignment_status(request.args.get("assignment_status", "all"))
    project_assignment_cards = build_assignment_cards(
        query_project_assignments(project.id, assignment_status)
    )
    return_url = request.full_path if request.query_string else request.path
    project_output = get_or_create_management_output(
        "opening",
        "project",
        project.id,
        project_id=project.id,
        initiative_id=project.initiative_id,
        title=f"Открытие проекта {project.code}",
        status=project.status,
        created_by="system",
    )
    remark_form = prepare_remark_form(
        RemarkForm(),
        entity_type="project",
        entity_id=project.id,
        project_id=project.id,
        initiative_id=project.initiative_id,
        output_id=project_output.id,
        related_output_type="opening",
        related_output_id=project.id,
        section_key=active_section if active_tab == "about" else active_tab,
        return_url=return_url,
        current_user=current_user,
    )
    remark_status_form = prepare_remark_status_form(
        RemarkStatusForm(),
        project.remarks[0],
        return_url=return_url,
        current_user=current_user,
    ) if project.remarks else RemarkStatusForm()
    return render_template(
        "projects/detail.html",
        project=project,
        tasks=tasks,
        task_rows=_project_calendar_rows(tasks),
        approvals=approvals,
        approval_forms={key: _approval_form(value) for key, value in approvals.items()},
        ai_meta=ai_meta,
        decision_form=decision_form,
        decisions=decisions,
        risk_form=ProjectRiskForm(),
        budget_form=BudgetLineForm(),
        effect_form=EffectMetricForm(),
        upload_form=prepare_document_upload_form(DocumentUploadForm(), document_type="opening"),
        attachments=get_entity_attachments("project", project.id),
        documents=get_entity_documents("project", project.id),
        remarks=get_entity_remarks("project", project.id, include_project_scope=True),
        remark_form=remark_form,
        remark_status_form=remark_status_form,
        audit_entries=get_entity_audit("project", project.id, limit=50),
        active_tab=active_tab,
        active_section=active_section,
        resource_unit=resource_unit,
        lifecycle=_project_lifecycle(project),
        project_roles=_project_roles(project),
        project_resources=_project_resources(project),
        project_finance=_project_finance(project),
        output_items=_project_output_items(project),
        file_groups=_project_file_groups(project),
        project_assignments=project_assignment_cards,
        assignment_status=assignment_status,
        assignment_status_options=_assignment_status_options(),
        project_assignment_create_url=_assignment_create_url(
            decisions[0] if decisions else None,
            project=project,
            initiative=project.initiative,
            related_output_type="project_open",
            related_output_id=project.id,
        ),
    )


@bp.route("/<int:project_id>/documents/opening")
def output_detail(project_id):
    current_user = get_current_user()
    project = Project.query.get_or_404(project_id)
    decisions = (
        CommitteeDecision.query.filter_by(entity_type="project", entity_id=project.id)
        .order_by(CommitteeDecision.created_at.desc())
        .all()
    )
    output_decisions = [item for item in decisions if item.decision_type == "project_open"] or decisions
    attachments = [
        attachment
        for attachment in get_entity_attachments("project", project.id)
        if attachment.group_key in (None, "", "project_opening")
    ] or get_entity_attachments("project", project.id)
    output_assignment_cards = build_assignment_cards(
        query_output_assignments("project_open", project.id)
    )
    project_assignment_cards = build_assignment_cards(query_project_assignments(project.id))
    output = get_or_create_management_output(
        "opening",
        "project",
        project.id,
        project_id=project.id,
        initiative_id=project.initiative_id,
        title=f"Открытие проекта {project.code}",
        status=project.status,
        committee_decision_id=output_decisions[0].id if output_decisions else None,
        created_by=output_decisions[0].committee_name if output_decisions else "system",
    )
    return_url = request.full_path if request.query_string else request.path
    remark_form = prepare_remark_form(
        RemarkForm(),
        entity_type="project",
        entity_id=project.id,
        project_id=project.id,
        initiative_id=project.initiative_id,
        output_id=output.id,
        related_output_type="opening",
        related_output_id=project.id,
        section_key="documents",
        return_url=return_url,
        current_user=current_user,
    )
    return render_template(
        "projects/output_detail.html",
        project=project,
        output_title="Открытие проекта",
        output_status=_project_lifecycle(project),
        output_note="Карточка выхода на коллегиальный орган по открытию проекта.",
        output_decisions=output_decisions,
        project_decisions=decisions,
        output_assignments=output_assignment_cards,
        project_assignments=project_assignment_cards,
        output=output,
        documents=get_output_documents("opening", project.id),
        remarks=get_output_remarks("opening", project.id),
        remark_form=remark_form,
        remark_status_form=RemarkStatusForm(),
        output_assignment_create_url=_assignment_create_url(
            output_decisions[0] if output_decisions else None,
            project=project,
            initiative=project.initiative,
            related_output_type="project_open",
            related_output_id=project.id,
        ),
        project_assignment_create_url=_assignment_create_url(
            decisions[0] if decisions else None,
            project=project,
            initiative=project.initiative,
            related_output_type="project_open",
            related_output_id=project.id,
        ),
        attachments=attachments,
        upload_form=prepare_document_upload_form(DocumentUploadForm(), document_type="opening"),
        upload_url=url_for("projects.upload_document", project_id=project.id),
        upload_group="project_opening",
        audit_entries=get_entity_audit("project", project.id, limit=25),
    )


@bp.route("/<int:project_id>/passport")
def download_passport(project_id):
    project = Project.query.get_or_404(project_id)
    version_id = request.args.get("version_id", type=int)
    if version_id and not any(version.id == version_id for version in project.versions):
        abort(404)

    passport = build_project_passport_context(project, version_id=version_id)
    if request.args.get("format") == "html":
        return render_template("projects/passport.html", passport=passport)

    pdf_bytes = render_project_passport_pdf(passport)
    log_audit(
        "project",
        project.id,
        "passport_downloaded",
        f"Сформирован PDF-паспорт проекта {project.code}.",
        actor=get_current_user().full_name if get_current_user() else "system",
    )
    db.session.commit()
    payload = BytesIO(pdf_bytes)
    return send_file(
        payload,
        as_attachment=True,
        download_name=f"{project.code}-passport.pdf",
        mimetype="application/pdf",
    )


@bp.route("/<int:project_id>/edit", methods=["GET", "POST"])
def edit(project_id):
    project = Project.query.get_or_404(project_id)
    form = ProjectForm(obj=project)
    _fill_initiative_choices(form, current_project=project)
    form.initiative_id.data = project.initiative_id
    if form.validate_on_submit():
        other = Project.query.filter_by(code=form.code.data).first()
        if other and other.id != project.id:
            flash("Код занят другим проектом.", "error")
        else:
            if form.initiative_id.data:
                initiative = Initiative.query.get_or_404(form.initiative_id.data)
                another_project = Project.query.filter_by(initiative_id=initiative.id).first()
                if another_project and another_project.id != project.id:
                    flash("Выбранная инициатива уже связана с другим проектом.", "error")
                    return render_template(
                        "projects/form.html",
                        form=form,
                        title=f"Редактирование: {project.code}",
                        project=project,
                    )
            form.populate_obj(project)
            project.currency = (form.currency.data or "RUB").upper()[:8]
            create_project_version(project, version_type="update")
            log_audit("project", project.id, "updated", "Обновлены параметры проекта.")
            db.session.commit()
            flash("Изменения сохранены.", "success")
            return redirect(url_for("projects.detail", project_id=project.id))
    return render_template(
        "projects/form.html",
        form=form,
        title=f"Редактирование: {project.code}",
        project=project,
    )


@bp.route("/<int:project_id>/approvals/<approval_type>", methods=["POST"])
def update_approval(project_id, approval_type):
    project = Project.query.get_or_404(project_id)
    approval = ProjectApproval.query.filter_by(
        project_id=project.id, approval_type=approval_type
    ).first_or_404()
    form = ApprovalForm(prefix=f"approval_{approval_type}")
    if form.validate_on_submit():
        approval.status = form.status.data
        approval.reviewer_name = form.reviewer_name.data or ""
        approval.comment = form.comment.data or ""
        approval.reviewed_at = datetime.utcnow()
        statuses = {item.approval_type: item.status for item in project.approvals}
        statuses[approval_type] = approval.status
        if all(statuses.get(key) == "approved" for key in ("finance", "business")):
            project.status = (
                "committee_review"
                if statuses.get("project_office") == "approved"
                else "office_review"
            )
        elif any(statuses.get(key) in ("rework", "rejected") for key in statuses):
            project.status = "internal_review"
        else:
            project.status = "internal_review"
        log_audit(
            "project",
            project.id,
            "approval_updated",
            f"{approval_type}: {approval.status}.",
        )
        db.session.commit()
        flash("Статус согласования обновлен.", "success")
    else:
        flash("Не удалось обновить согласование.", "error")
    return redirect(url_for("projects.detail", project_id=project.id, tab="about"))


@bp.route("/<int:project_id>/decision", methods=["POST"])
def add_decision(project_id):
    project = Project.query.get_or_404(project_id)
    form = CommitteeDecisionForm()
    if form.validate_on_submit():
        decision = CommitteeDecision(
            entity_type="project",
            entity_id=project.id,
            decision_type=form.decision_type.data,
            committee_name=form.committee_name.data or "",
            protocol_number=form.protocol_number.data or "",
            meeting_date=form.meeting_date.data,
            status=form.status.data,
            summary=form.summary.data or "",
        )
        db.session.add(decision)
        if form.decision_type.data == "project_open":
            if form.status.data == "approved":
                project.status = "active"
            elif form.status.data == "rework":
                project.status = "committee_review"
            elif form.status.data == "rejected":
                project.status = "on_hold"
        log_audit(
            "project",
            project.id,
            "committee_decision",
            f"Решение {form.decision_type.data}: {form.status.data}.",
        )
        db.session.commit()
        flash("Решение коллегиального органа сохранено.", "success")
    else:
        flash("Проверьте форму решения.", "error")
    return redirect(url_for("projects.detail", project_id=project.id, tab="documents"))


@bp.route("/<int:project_id>/risks", methods=["POST"])
def add_risk(project_id):
    project = Project.query.get_or_404(project_id)
    form = ProjectRiskForm()
    if form.validate_on_submit():
        risk = ProjectRisk(
            project_id=project.id,
            title=form.title.data.strip(),
            description=form.description.data or "",
            probability=form.probability.data,
            impact=form.impact.data,
            status=form.status.data,
            mitigation_plan=form.mitigation_plan.data or "",
            owner_name=form.owner_name.data or "",
        )
        db.session.add(risk)
        log_audit("project", project.id, "risk_added", f"Добавлен риск: {risk.title}.")
        db.session.commit()
        flash("Риск добавлен.", "success")
    else:
        flash("Не удалось добавить риск.", "error")
    return redirect(url_for("projects.detail", project_id=project.id, tab="risks"))


@bp.route("/<int:project_id>/budget-lines", methods=["POST"])
def add_budget_line(project_id):
    project = Project.query.get_or_404(project_id)
    form = BudgetLineForm()
    if form.validate_on_submit():
        line = BudgetLine(
            project_id=project.id,
            category=form.category.data.strip(),
            description=form.description.data or "",
            amount=form.amount.data,
        )
        db.session.add(line)
        log_audit(
            "project",
            project.id,
            "budget_line_added",
            f"Добавлена статья бюджета: {line.category}.",
        )
        db.session.commit()
        flash("Статья бюджета добавлена.", "success")
    else:
        flash("Не удалось сохранить статью бюджета.", "error")
    return redirect(url_for("projects.detail", project_id=project.id, tab="finance"))


@bp.route("/<int:project_id>/effects", methods=["POST"])
def add_effect_metric(project_id):
    project = Project.query.get_or_404(project_id)
    form = EffectMetricForm()
    if form.validate_on_submit():
        metric = EffectMetric(
            project_id=project.id,
            metric_name=form.metric_name.data.strip(),
            baseline_value=form.baseline_value.data or "",
            target_value=form.target_value.data or "",
            actual_value=form.actual_value.data or "",
            unit=form.unit.data or "",
        )
        db.session.add(metric)
        log_audit(
            "project",
            project.id,
            "effect_metric_added",
            f"Добавлен KPI: {metric.metric_name}.",
        )
        db.session.commit()
        flash("Показатель эффекта добавлен.", "success")
    else:
        flash("Не удалось добавить показатель эффекта.", "error")
    return redirect(url_for("projects.detail", project_id=project.id, tab="finance"))


@bp.route("/<int:project_id>/upload", methods=["POST"])
def upload_document(project_id):
    project = Project.query.get_or_404(project_id)
    form = DocumentUploadForm()
    group_key = (request.form.get("group_key") or "").strip()[:64] or None
    related_output_type = request.form.get("related_output_type") or "opening"
    related_output_id = request.form.get("related_output_id") or project.id
    if form.validate_on_submit() and form.file.data:
        save_attachment(
            form.file.data,
            "project",
            project.id,
            group_key=group_key,
            document_type=form.document_type.data,
            document_status=form.status.data,
            version=form.version.data,
            title=form.title.data,
            related_output_type=related_output_type,
            related_output_id=int(related_output_id) if str(related_output_id).isdigit() else project.id,
            project_id=project.id,
            initiative_id=project.initiative_id,
        )
        log_audit(
            "project",
            project.id,
            "attachment_uploaded",
            f"Загружено вложение в раздел {group_key or 'general'}.",
        )
        db.session.commit()
        flash("Файл прикреплен к проекту.", "success")
    else:
        flash("Выберите файл для загрузки.", "error")
    return redirect(url_for("projects.detail", project_id=project.id, tab="files"))
