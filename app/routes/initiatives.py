from datetime import date

from flask import Blueprint, flash, redirect, render_template, request, url_for

from ..extensions import db
from ..forms import CommitteeDecisionForm, DocumentUploadForm, InitiativeForm, ProjectForm, RemarkForm, RemarkStatusForm
from ..lookups import ASSIGNMENT_STATUS_CHOICES
from ..models import CommitteeDecision, Initiative, Project
from ..services.committee_assignments import build_assignment_cards, query_initiative_assignments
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

bp = Blueprint("initiatives", __name__)


def _assignment_status_options():
    return [("all", "Все статусы"), *ASSIGNMENT_STATUS_CHOICES]


def _sanitize_assignment_status(value):
    allowed = {item[0] for item in _assignment_status_options()}
    return value if value in allowed else "all"


def _assignment_create_url(decision, *, initiative=None):
    if decision is None:
        return None
    return url_for(
        "assignments.new",
        committee_decision_id=decision.id,
        initiative_id=initiative.id if initiative else "",
        related_output_type="initiative",
        related_output_id=initiative.id if initiative else "",
    )


def _sync_initiative_form_project_choices(form, current_initiative=None):
    choices = []
    initiatives = Initiative.query.order_by(Initiative.code).all()
    for initiative in initiatives:
        if initiative.projects and (
            current_initiative is None or initiative.id != current_initiative.id
        ):
            continue
        if initiative.status != "approved" and (
            current_initiative is None or initiative.id != current_initiative.id
        ):
            continue
        choices.append((initiative.id, f"{initiative.code} - {initiative.name}"))
    form.initiative_id.choices = choices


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


def _build_initiative_finance(initiative):
    years = _planning_years(initiative.target_start_date, initiative.target_end_date)
    total_budget = float(initiative.expected_budget or 0)
    capex = _spread_amount(total_budget * 0.68, years)
    admin = _spread_amount(total_budget * 0.32, years)
    effects = [
        {
            "description": initiative.expected_effect
            or "Ожидаемый эффект будет детализирован после финансовой проработки.",
            "effect_type": "Комбинированный эффект",
            "horizon": f"{years[0]}-{years[-1]}",
            "amount": round(total_budget * 0.24, 2) if total_budget else 0,
            "is_mock": True,
        }
    ]
    payback = {
        "npv": round(total_budget * 0.12, 2) if total_budget else 0,
        "payback": "24 мес." if total_budget else "Будет рассчитан позже",
        "is_mock": True,
    }
    return {
        "years": years,
        "budget_rows": [
            {"label": "Капитальные вложения", "values": capex},
            {"label": "Административно-управленческие расходы", "values": admin},
        ],
        "effects": effects,
        "payback": payback,
        "is_mock": True,
    }


def _build_initiative_resources(initiative):
    years = _planning_years(initiative.target_start_date, initiative.target_end_date)
    base = max(int(float(initiative.expected_budget or 0) / 100000), 30)
    return {
        "years": years,
        "teams": [
            {"label": "Проектный офис", "values": [base // 2 + idx * 8 for idx, _ in enumerate(years)]},
            {"label": "Бизнес-команда", "values": [base // 3 + idx * 6 for idx, _ in enumerate(years)]},
            {"label": "ИТ-команда", "values": [base + idx * 10 for idx, _ in enumerate(years)]},
        ],
        "unit": "чел.-дни",
        "is_mock": True,
    }


def _initiative_roles(initiative):
    return [
        {
            "title": "Спонсор инициативы",
            "value": initiative.sponsor_name or "Будет указан при согласовании",
            "is_mock": not bool(initiative.sponsor_name),
        },
        {
            "title": "Бизнес-владелец",
            "value": initiative.business_owner or "Будет указан при согласовании",
            "is_mock": not bool(initiative.business_owner),
        },
        {
            "title": "Финансовый куратор",
            "value": "Роль будет связана с организационной моделью позже",
            "is_mock": True,
        },
    ]


def _initiative_file_sections(initiative):
    attachments = get_entity_attachments("initiative", initiative.id)
    documents = get_entity_documents("initiative", initiative.id)
    grouped = {
        "budget": [],
        "resources": [],
        "effects": [],
        "payback": [],
    }
    for attachment in attachments:
        key = attachment.group_key or "budget"
        grouped.setdefault(key, []).append(attachment)
    return [
        {
            "key": "budget",
            "title": "Бюджет",
            "attachments": grouped.get("budget", []),
            "documents": [item for item in documents if item.document_type == "budget_material"],
            "document_type": "budget_material",
        },
        {
            "key": "resources",
            "title": "Ресурсы",
            "attachments": grouped.get("resources", []),
            "documents": [item for item in documents if item.document_type == "resource_plan"],
            "document_type": "resource_plan",
        },
        {
            "key": "effects",
            "title": "Эффекты",
            "attachments": grouped.get("effects", []),
            "documents": [item for item in documents if item.document_type == "effect_calculation"],
            "document_type": "effect_calculation",
        },
        {
            "key": "payback",
            "title": "Расчет окупаемости",
            "attachments": grouped.get("payback", []),
            "documents": [item for item in documents if item.document_type == "payoff_calculation"],
            "document_type": "payoff_calculation",
        },
    ]


@bp.route("/")
def list_initiatives():
    initiatives = Initiative.query.order_by(Initiative.updated_at.desc()).all()
    return render_template("initiatives/list.html", initiatives=initiatives)


@bp.route("/new", methods=["GET", "POST"])
def new():
    form = InitiativeForm()
    if form.validate_on_submit():
        if Initiative.query.filter_by(code=form.code.data).first():
            flash("Инициатива с таким кодом уже существует.", "error")
        else:
            initiative = Initiative(
                code=form.code.data,
                name=form.name.data.strip(),
                description=form.description.data or "",
                sponsor_name=form.sponsor_name.data or "",
                business_owner=form.business_owner.data or "",
                expected_budget=form.expected_budget.data,
                currency=(form.currency.data or "RUB").upper()[:8],
                expected_effect=form.expected_effect.data or "",
                target_start_date=form.target_start_date.data,
                target_end_date=form.target_end_date.data,
                status=form.status.data,
                priority=form.priority.data,
            )
            db.session.add(initiative)
            db.session.flush()
            log_audit("initiative", initiative.id, "created", "Создана карточка инициативы.")
            db.session.commit()
            flash("Инициатива создана.", "success")
            return redirect(url_for("initiatives.detail", initiative_id=initiative.id))
    return render_template("initiatives/form.html", form=form, title="Новая инициатива")


@bp.route("/<int:initiative_id>")
def detail(initiative_id):
    current_user = get_current_user()
    initiative = Initiative.query.get_or_404(initiative_id)
    project = Project.query.filter_by(initiative_id=initiative.id).first()
    decisions = (
        CommitteeDecision.query.filter_by(entity_type="initiative", entity_id=initiative.id)
        .order_by(CommitteeDecision.created_at.desc())
        .all()
    )
    decision_form = CommitteeDecisionForm()
    decision_form.decision_type.data = "initiative"
    allowed_tabs = {"about", "finance", "resources", "remarks", "files", "history"}
    active_tab = request.args.get("tab", "about")
    if active_tab not in allowed_tabs:
        active_tab = "about"
    allowed_sections = {"summary", "roles"}
    active_section = request.args.get("section", "summary")
    if active_section not in allowed_sections:
        active_section = "summary"
    assignment_status = _sanitize_assignment_status(request.args.get("assignment_status", "all"))
    initiative_assignments = build_assignment_cards(
        query_initiative_assignments(initiative.id, assignment_status)
    )
    can_edit = initiative.status == "draft" and not decisions
    output = get_or_create_management_output(
        "initiative",
        "initiative",
        initiative.id,
        initiative_id=initiative.id,
        title=f"Рассмотрение инициативы {initiative.code}",
        status=decisions[0].status if decisions else initiative.status,
        committee_decision_id=decisions[0].id if decisions else None,
        created_by=decisions[0].committee_name if decisions else "system",
    )
    return_url = request.full_path if request.query_string else request.path
    remark_form = prepare_remark_form(
        RemarkForm(),
        entity_type="initiative",
        entity_id=initiative.id,
        initiative_id=initiative.id,
        output_id=output.id,
        related_output_type="initiative",
        related_output_id=initiative.id,
        section_key=active_section if active_tab == "about" else active_tab,
        return_url=return_url,
        current_user=current_user,
    )
    initiative_remarks = get_entity_remarks("initiative", initiative.id)
    return render_template(
        "initiatives/detail.html",
        initiative=initiative,
        project=project,
        decisions=decisions,
        decision_form=decision_form,
        upload_form=prepare_document_upload_form(DocumentUploadForm(), document_type="budget_material"),
        attachments=get_entity_attachments("initiative", initiative.id),
        documents=get_entity_documents("initiative", initiative.id),
        output=output,
        output_documents=get_output_documents("initiative", initiative.id),
        remarks=initiative_remarks,
        output_remarks=get_output_remarks("initiative", initiative.id),
        remark_form=remark_form,
        remark_status_form=prepare_remark_status_form(
            RemarkStatusForm(),
            initiative_remarks[0],
            return_url=return_url,
            current_user=current_user,
        ) if initiative_remarks else RemarkStatusForm(),
        audit_entries=get_entity_audit("initiative", initiative.id, limit=40),
        active_tab=active_tab,
        active_section=active_section,
        initiative_roles=_initiative_roles(initiative),
        initiative_finance=_build_initiative_finance(initiative),
        initiative_resources=_build_initiative_resources(initiative),
        file_sections=_initiative_file_sections(initiative),
        initiative_realized=bool(project or initiative.status in ("project_created", "closed")),
        initiative_assignments=initiative_assignments,
        assignment_status=assignment_status,
        assignment_status_options=_assignment_status_options(),
        initiative_assignment_create_url=_assignment_create_url(
            decisions[0] if decisions else None,
            initiative=initiative,
        ),
        can_edit=can_edit,
    )


@bp.route("/<int:initiative_id>/edit", methods=["GET", "POST"])
def edit(initiative_id):
    initiative = Initiative.query.get_or_404(initiative_id)
    form = InitiativeForm(obj=initiative)
    if form.validate_on_submit():
        other = Initiative.query.filter_by(code=form.code.data).first()
        if other and other.id != initiative.id:
            flash("Код занят другой инициативой.", "error")
        else:
            form.populate_obj(initiative)
            initiative.currency = (form.currency.data or "RUB").upper()[:8]
            log_audit("initiative", initiative.id, "updated", "Обновлены параметры инициативы.")
            db.session.commit()
            flash("Изменения по инициативе сохранены.", "success")
            return redirect(url_for("initiatives.detail", initiative_id=initiative.id))
    return render_template(
        "initiatives/form.html",
        form=form,
        title=f"Редактирование: {initiative.code}",
    )


@bp.route("/<int:initiative_id>/create-project", methods=["GET", "POST"])
def create_project(initiative_id):
    initiative = Initiative.query.get_or_404(initiative_id)
    existing_project = Project.query.filter_by(initiative_id=initiative.id).first()
    if existing_project:
        flash("Для инициативы уже создан проект.", "error")
        return redirect(url_for("projects.detail", project_id=existing_project.id))
    if initiative.status != "approved":
        flash("Проект можно открыть только из утвержденной инициативы.", "error")
        return redirect(url_for("initiatives.detail", initiative_id=initiative.id))

    form = ProjectForm()
    _sync_initiative_form_project_choices(form, current_initiative=initiative)

    if request.method == "GET":
        form.initiative_id.data = initiative.id
        form.code.data = initiative.code.replace("INIT-", "")[:32]
        form.name.data = initiative.name
        form.description.data = initiative.description
        form.expected_effect.data = initiative.expected_effect
        form.budget_amount.data = initiative.expected_budget
        form.currency.data = initiative.currency
        form.start_date.data = initiative.target_start_date
        form.end_date.data = initiative.target_end_date
        form.status.data = "internal_review"

    if form.validate_on_submit():
        if Project.query.filter_by(code=form.code.data).first():
            flash("Проект с таким кодом уже существует.", "error")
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
            log_audit(
                "project",
                project.id,
                "created_from_initiative",
                f"Проект открыт из инициативы {initiative.code}.",
            )
            log_audit(
                "initiative",
                initiative.id,
                "project_created",
                f"Создан проект {project.code}.",
            )
            db.session.commit()
            from ..utils import create_project_version, ensure_project_approvals

            ensure_project_approvals(project)
            create_project_version(project, version_type="baseline")
            db.session.commit()
            flash("Проект создан на основании инициативы.", "success")
            return redirect(url_for("projects.detail", project_id=project.id))

    return render_template(
        "projects/form.html",
        form=form,
        title=f"Открытие проекта по инициативе {initiative.code}",
        initiative=initiative,
    )


@bp.route("/<int:initiative_id>/decision", methods=["POST"])
def add_decision(initiative_id):
    initiative = Initiative.query.get_or_404(initiative_id)
    form = CommitteeDecisionForm()
    if form.validate_on_submit():
        decision = CommitteeDecision(
            entity_type="initiative",
            entity_id=initiative.id,
            decision_type=form.decision_type.data,
            committee_name=form.committee_name.data or "",
            protocol_number=form.protocol_number.data or "",
            meeting_date=form.meeting_date.data,
            status=form.status.data,
            summary=form.summary.data or "",
        )
        db.session.add(decision)
        if form.status.data == "approved" and initiative.status != "project_created":
            initiative.status = "approved"
        elif form.status.data == "rework":
            initiative.status = "rework"
        elif form.status.data == "rejected":
            initiative.status = "rejected"
        log_audit(
            "initiative",
            initiative.id,
            "committee_decision",
            f"Зафиксировано решение: {form.status.data}.",
        )
        db.session.commit()
        flash("Решение коллегиального органа сохранено.", "success")
    else:
        flash("Не удалось сохранить решение. Проверьте форму.", "error")
    return redirect(url_for("initiatives.detail", initiative_id=initiative.id, tab="history"))


@bp.route("/<int:initiative_id>/upload", methods=["POST"])
def upload_document(initiative_id):
    initiative = Initiative.query.get_or_404(initiative_id)
    form = DocumentUploadForm()
    group_key = (request.form.get("group_key") or "").strip()[:64] or None
    if form.validate_on_submit() and form.file.data:
        save_attachment(
            form.file.data,
            "initiative",
            initiative.id,
            group_key=group_key,
            document_type=form.document_type.data,
            document_status=form.status.data,
            version=form.version.data,
            title=form.title.data,
            related_output_type="initiative",
            related_output_id=initiative.id,
            initiative_id=initiative.id,
        )
        log_audit(
            "initiative",
            initiative.id,
            "attachment_uploaded",
            f"Загружено вложение в раздел {group_key or 'general'}.",
        )
        db.session.commit()
        flash("Файл прикреплен к инициативе.", "success")
    else:
        flash("Выберите файл для загрузки.", "error")
    return redirect(url_for("initiatives.detail", initiative_id=initiative.id, tab="files"))
