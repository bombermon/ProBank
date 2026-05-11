from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Iterable

from flask import url_for
from sqlalchemy.orm import selectinload

from ..lookups import (
    DECISION_TYPE_LABELS,
    DOCUMENT_TYPE_LABELS,
    OUTPUT_TYPE_LABELS,
    RISK_LEVEL_LABELS,
    ROLE_LABELS,
    STATUS_LABELS,
)
from ..models import AuditLog, CommitteeDecision, DocumentRecord, Initiative, ManagementOutput, Project, Remark, Task, User
from ..models import CommitteeAssignment
from .committee_assignments import assignment_effective_status
from ..utils import remark_effective_status

INITIATIVE_STATUS_ORDER = [
    "draft",
    "review",
    "approved",
    "project_created",
    "rework",
    "rejected",
    "closed",
]
PROJECT_STATUS_ORDER = [
    "draft",
    "internal_review",
    "office_review",
    "committee_review",
    "active",
    "on_hold",
    "closing",
    "closed",
]
TASK_STATUS_ORDER = ["todo", "in_progress", "review", "done"]
CHANGE_STATUS_ORDER = ["draft", "review", "approved", "implemented", "rejected"]
ASSIGNMENT_STATUS_ORDER = ["new", "in_progress", "overdue", "completed", "removed"]
REMARK_STATUS_ORDER = ["new", "in_progress", "overdue", "resolved", "rejected"]
DOCUMENT_TYPE_ORDER = [
    "opening",
    "change",
    "closure",
    "board_protocol",
    "board_decision",
    "assignment_extract",
    "budget_material",
    "resource_plan",
    "effect_calculation",
    "payoff_calculation",
    "other",
]
OUTPUT_TYPE_ORDER = [
    "initiative",
    "opening",
    "change",
    "closure",
    "board_protocol",
    "board_decision",
    "assignment_extract",
    "budget_material",
    "resource_plan",
    "effect_calculation",
    "payoff_calculation",
    "other",
]
ROLE_ORDER = [
    "project_manager",
    "it_manager",
    "finance",
    "business",
    "project_office",
    "participant",
    "administrator",
]
RISK_LEVEL_ORDER = ["high", "medium", "low"]
DECISION_TYPE_ORDER = ["initiative", "project_open", "change", "closure"]

OPENING_PROJECT_STATUSES = {"internal_review", "office_review", "committee_review"}
ACTIVE_CHANGE_STATUSES = {"draft", "review", "approved"}
ACTIVE_APPROVAL_STATUSES = {"pending", "in_review", "rework"}
FINAL_DECISION_STATUSES = {"approved", "rework", "rejected"}
ACTIVE_ASSIGNMENT_STATUSES = {"new", "in_progress", "overdue"}
DONE_ASSIGNMENT_STATUSES = {"completed", "removed"}

PALETTE = [
    "#0e3a78",
    "#1558b0",
    "#1d6fd4",
    "#38bdf8",
    "#22c55e",
    "#f59e0b",
    "#ef4444",
    "#8b5cf6",
    "#64748b",
]

PERIOD_PRESETS = {
    "all": {"label": "Весь контур", "days": None},
    "30d": {"label": "30 дней", "days": 30},
    "90d": {"label": "90 дней", "days": 90},
    "180d": {"label": "180 дней", "days": 180},
    "365d": {"label": "12 месяцев", "days": 365},
}


def build_analytics_dashboard(args, current_user=None):
    users = User.query.order_by(User.full_name).all()
    primary_user = current_user or (users[0] if users else None)

    initiatives = (
        Initiative.query.options(selectinload(Initiative.projects))
        .order_by(Initiative.updated_at.desc())
        .all()
    )
    projects = (
        Project.query.options(
            selectinload(Project.initiative),
            selectinload(Project.tasks).selectinload(Task.assignee),
            selectinload(Project.approvals),
            selectinload(Project.change_requests),
            selectinload(Project.closure),
            selectinload(Project.risks),
            selectinload(Project.budget_lines),
            selectinload(Project.effect_metrics),
            selectinload(Project.committee_assignments).selectinload(CommitteeAssignment.assignee),
        )
        .order_by(Project.updated_at.desc())
        .all()
    )
    assignments = (
        CommitteeAssignment.query.options(
            selectinload(CommitteeAssignment.assignee),
            selectinload(CommitteeAssignment.project).selectinload(Project.initiative),
            selectinload(CommitteeAssignment.initiative),
            selectinload(CommitteeAssignment.committee_decision),
        )
        .order_by(CommitteeAssignment.updated_at.desc(), CommitteeAssignment.id.desc())
        .all()
    )
    remarks = (
        Remark.query.options(
            selectinload(Remark.author),
            selectinload(Remark.assignee),
            selectinload(Remark.project).selectinload(Project.initiative),
            selectinload(Remark.initiative),
            selectinload(Remark.output),
            selectinload(Remark.document),
        )
        .order_by(Remark.updated_at.desc(), Remark.id.desc())
        .all()
    )
    outputs = ManagementOutput.query.order_by(
        ManagementOutput.updated_at.desc(),
        ManagementOutput.id.desc(),
    ).all()
    documents = (
        DocumentRecord.query.options(
            selectinload(DocumentRecord.project).selectinload(Project.initiative),
            selectinload(DocumentRecord.initiative),
            selectinload(DocumentRecord.output),
            selectinload(DocumentRecord.attachment),
        )
        .order_by(DocumentRecord.updated_at.desc(), DocumentRecord.id.desc())
        .all()
    )
    decisions = CommitteeDecision.query.order_by(CommitteeDecision.created_at.desc()).all()
    audit_logs = AuditLog.query.order_by(AuditLog.created_at.desc()).all()

    filters = _parse_filters(
        args,
        initiatives,
        projects,
        users,
        primary_user,
        personal_mode=current_user is not None,
    )
    scope = _build_scope(
        initiatives=initiatives,
        projects=projects,
        assignments=assignments,
        remarks=remarks,
        outputs=outputs,
        documents=documents,
        decisions=decisions,
        audit_logs=audit_logs,
        filters=filters,
        primary_user=primary_user,
    )

    return {
        "filters": filters,
        "summary": _build_summary(scope, filters, primary_user),
        "kpis": _build_kpis(scope),
        "charts": _build_charts(scope),
        "sections": _build_sections(scope),
        "limitations": _build_limitations(),
        "data_sources": _build_data_sources(scope),
        "primary_user_name": primary_user.full_name if primary_user else None,
        "personal_mode": current_user is not None,
    }


def _parse_filters(args, initiatives, projects, users, primary_user, personal_mode=False):
    project_statuses = [item for item in PROJECT_STATUS_ORDER if any(p.status == item for p in projects)]
    initiative_statuses = [
        item for item in INITIATIVE_STATUS_ORDER if any(i.status == item for i in initiatives)
    ]
    departments = sorted({project.department for project in projects if project.department})
    roles = [item for item in ROLE_ORDER if any(user.role == item for user in users)]
    risk_levels = [item for item in RISK_LEVEL_ORDER if any(p.risk_level == item for p in projects)]

    period = args.get("period", "all")
    if period not in PERIOD_PRESETS:
        period = "all"

    project_status = args.get("project_status", "all")
    if project_status not in project_statuses:
        project_status = "all"

    initiative_status = args.get("initiative_status", "all")
    if initiative_status not in initiative_statuses:
        initiative_status = "all"

    department = args.get("department", "all")
    if department not in departments:
        department = "all"

    role = args.get("role", "all")
    if role not in roles:
        role = "all"

    risk_level = args.get("risk_level", "all")
    if risk_level not in risk_levels:
        risk_level = "all"

    default_scope = "mine" if personal_mode and primary_user else "all"
    scope_mode = args.get("scope", default_scope)
    if scope_mode not in {"all", "mine"} or primary_user is None:
        scope_mode = "all"

    period_start = None
    if PERIOD_PRESETS[period]["days"] is not None:
        period_start = date.today() - timedelta(days=PERIOD_PRESETS[period]["days"])

    active_filters = []
    if period != "all":
        active_filters.append({"label": PERIOD_PRESETS[period]["label"], "tone": "bank"})
    if project_status != "all":
        active_filters.append(
            {"label": f"Проекты: {STATUS_LABELS.get(project_status, project_status)}", "tone": "sky"}
        )
    if initiative_status != "all":
        active_filters.append(
            {
                "label": f"Инициативы: {STATUS_LABELS.get(initiative_status, initiative_status)}",
                "tone": "violet",
            }
        )
    if department != "all":
        active_filters.append({"label": department, "tone": "slate"})
    if role != "all":
        active_filters.append({"label": ROLE_LABELS.get(role, role), "tone": "amber"})
    if risk_level != "all":
        active_filters.append(
            {"label": f"Риск проекта: {RISK_LEVEL_LABELS.get(risk_level, risk_level)}", "tone": "red"}
        )
    if scope_mode == "mine" and primary_user:
        active_filters.append(
            {"label": f"Мой контур: {primary_user.full_name}", "tone": "emerald"}
        )

    return {
        "selected": {
            "period": period,
            "project_status": project_status,
            "initiative_status": initiative_status,
            "department": department,
            "role": role,
            "risk_level": risk_level,
            "scope": scope_mode,
        },
        "period_start": period_start,
        "options": {
            "periods": [{"value": key, "label": item["label"]} for key, item in PERIOD_PRESETS.items()],
            "project_statuses": [
                {"value": item, "label": STATUS_LABELS.get(item, item)} for item in project_statuses
            ],
            "initiative_statuses": [
                {"value": item, "label": STATUS_LABELS.get(item, item)} for item in initiative_statuses
            ],
            "departments": [{"value": item, "label": item} for item in departments],
            "roles": [{"value": item, "label": ROLE_LABELS.get(item, item)} for item in roles],
            "risk_levels": [
                {"value": item, "label": RISK_LEVEL_LABELS.get(item, item)} for item in risk_levels
            ],
            "scopes": [
                {"value": "all", "label": "Все"},
                {
                    "value": "mine",
                    "label": f"Мои ({primary_user.full_name})" if primary_user else "Мои",
                },
            ],
        },
        "active_filters": active_filters,
        "has_active_filters": bool(active_filters),
    }


def _build_scope(*, initiatives, projects, assignments, remarks, outputs, documents, decisions, audit_logs, filters, primary_user):
    selected_projects = [
        project
        for project in projects
        if _project_matches(project, filters["selected"], filters["period_start"], primary_user)
    ]
    selected_project_ids = {project.id for project in selected_projects}
    selected_initiative_ids = {project.initiative_id for project in selected_projects if project.initiative_id}

    project_driven_filters = any(
        filters["selected"][key] != "all"
        for key in ("project_status", "department", "role", "risk_level", "scope")
    )

    selected_initiatives = []
    for initiative in initiatives:
        if (
            filters["selected"]["initiative_status"] != "all"
            and initiative.status != filters["selected"]["initiative_status"]
        ):
            continue
        if not _period_matches(
            initiative.target_start_date,
            initiative.target_end_date,
            _as_date(initiative.created_at),
            filters["period_start"],
        ):
            continue
        if project_driven_filters and initiative.id not in selected_initiative_ids:
            continue
        selected_initiatives.append(initiative)

    selected_initiative_ids = {initiative.id for initiative in selected_initiatives}

    selected_tasks = []
    for project in selected_projects:
        for task in project.tasks:
            if _task_matches(task, filters["selected"], primary_user):
                selected_tasks.append(task)

    selected_changes = [change for project in selected_projects for change in project.change_requests]
    selected_change_ids = {change.id for change in selected_changes}

    selected_closures = [project.closure for project in selected_projects if project.closure]
    selected_closure_ids = {closure.id for closure in selected_closures}

    selected_approvals = [approval for project in selected_projects for approval in project.approvals]
    selected_risks = [risk for project in selected_projects for risk in project.risks]
    selected_budget_lines = [line for project in selected_projects for line in project.budget_lines]
    selected_effect_metrics = [
        metric for project in selected_projects for metric in project.effect_metrics
    ]

    selected_assignments = []
    for assignment in assignments:
        if (
            filters["selected"]["initiative_status"] != "all"
            and assignment.initiative_id
            and assignment.initiative_id not in selected_initiative_ids
            and assignment.project_id not in selected_project_ids
        ):
            continue
        if assignment.project_id and assignment.project_id not in selected_project_ids:
            if project_driven_filters:
                continue
        if (
            assignment.initiative_id
            and assignment.initiative_id not in selected_initiative_ids
            and assignment.project_id not in selected_project_ids
            and project_driven_filters
        ):
            continue
        if not _assignment_matches(assignment, filters["selected"], filters["period_start"], primary_user):
            continue
        selected_assignments.append(assignment)

    selected_outputs = []
    for output in outputs:
        if output.related_entity_type == "initiative" and output.related_entity_id not in selected_initiative_ids:
            continue
        if output.related_entity_type == "project" and output.related_entity_id not in selected_project_ids:
            continue
        if output.related_entity_type == "change_request" and output.related_entity_id not in selected_change_ids:
            continue
        if output.related_entity_type == "closure" and output.related_entity_id not in selected_closure_ids:
            continue
        if output.related_entity_type not in {"initiative", "project", "change_request", "closure"}:
            continue
        if not _point_in_period(_as_date(output.created_at), filters["period_start"]):
            continue
        selected_outputs.append(output)

    selected_output_ids = {output.id for output in selected_outputs}

    selected_documents = []
    for document in documents:
        if document.project_id and document.project_id not in selected_project_ids:
            if project_driven_filters:
                continue
        if (
            document.initiative_id
            and document.initiative_id not in selected_initiative_ids
            and document.project_id not in selected_project_ids
            and project_driven_filters
        ):
            continue
        if document.output_id and document.output_id not in selected_output_ids and project_driven_filters:
            continue
        if not _point_in_period(_as_date(document.created_at), filters["period_start"]):
            continue
        selected_documents.append(document)

    selected_document_ids = {document.id for document in selected_documents}

    selected_remarks = []
    for remark in remarks:
        if remark.project_id and remark.project_id not in selected_project_ids:
            if project_driven_filters:
                continue
        if (
            remark.initiative_id
            and remark.initiative_id not in selected_initiative_ids
            and remark.project_id not in selected_project_ids
            and project_driven_filters
        ):
            continue
        if remark.output_id and remark.output_id not in selected_output_ids and project_driven_filters:
            continue
        if remark.document_id and remark.document_id not in selected_document_ids and project_driven_filters:
            continue
        if selected_project_ids and remark.project_id and remark.project_id not in selected_project_ids:
            continue
        if selected_initiative_ids and remark.initiative_id and remark.initiative_id not in selected_initiative_ids and not remark.project_id:
            continue
        if not _remark_matches(remark, filters["selected"], filters["period_start"], primary_user):
            continue
        selected_remarks.append(remark)

    selected_task_ids = {task.id for task in selected_tasks}
    selected_assignment_ids = {assignment.id for assignment in selected_assignments}
    selected_remark_ids = {remark.id for remark in selected_remarks}

    selected_decisions = []
    for decision in decisions:
        if decision.entity_type == "initiative" and decision.entity_id not in selected_initiative_ids:
            continue
        if decision.entity_type == "project" and decision.entity_id not in selected_project_ids:
            continue
        if decision.entity_type == "change_request" and decision.entity_id not in selected_change_ids:
            continue
        if decision.entity_type == "closure" and decision.entity_id not in selected_closure_ids:
            continue
        if decision.entity_type not in {"initiative", "project", "change_request", "closure"}:
            continue
        if not _point_in_period(decision.meeting_date or _as_date(decision.created_at), filters["period_start"]):
            continue
        selected_decisions.append(decision)

    selected_audit_logs = []
    for event in audit_logs:
        if event.entity_type == "initiative" and event.entity_id not in selected_initiative_ids:
            continue
        if event.entity_type == "project" and event.entity_id not in selected_project_ids:
            continue
        if event.entity_type == "task" and event.entity_id not in selected_task_ids:
            continue
        if event.entity_type == "committee_assignment" and event.entity_id not in selected_assignment_ids:
            continue
        if event.entity_type == "remark" and event.entity_id not in selected_remark_ids:
            continue
        if event.entity_type == "change_request" and event.entity_id not in selected_change_ids:
            continue
        if event.entity_type == "closure" and event.entity_id not in selected_closure_ids:
            continue
        if event.entity_type not in {
            "initiative",
            "project",
            "task",
            "committee_assignment",
            "remark",
            "change_request",
            "closure",
        }:
            continue
        if not _point_in_period(_as_date(event.created_at), filters["period_start"]):
            continue
        selected_audit_logs.append(event)

    return {
        "initiatives": selected_initiatives,
        "projects": selected_projects,
        "tasks": selected_tasks,
        "approvals": selected_approvals,
        "changes": selected_changes,
        "closures": selected_closures,
        "risks": selected_risks,
        "budget_lines": selected_budget_lines,
        "effect_metrics": selected_effect_metrics,
        "assignments": selected_assignments,
        "remarks": selected_remarks,
        "outputs": selected_outputs,
        "documents": selected_documents,
        "decisions": selected_decisions,
        "audit_logs": selected_audit_logs,
        "users": users_for_scope(selected_tasks, selected_assignments),
        "primary_user": primary_user,
        "maps": {
            "initiatives": {item.id: item for item in selected_initiatives},
            "projects": {item.id: item for item in selected_projects},
            "tasks": {item.id: item for item in selected_tasks},
            "assignments": {item.id: item for item in selected_assignments},
            "remarks": {item.id: item for item in selected_remarks},
            "outputs": {item.id: item for item in selected_outputs},
            "documents": {item.id: item for item in selected_documents},
            "changes": {item.id: item for item in selected_changes},
            "closures": {item.id: item for item in selected_closures},
        },
    }


def _build_summary(scope, filters, primary_user):
    selected = filters["selected"]
    parts = [
        f"{len(scope['initiatives'])} инициатив",
        f"{len(scope['projects'])} проектов",
        f"{len(scope['tasks'])} задач",
        f"{len(scope['assignments'])} поручений",
        f"{len(scope['remarks'])} замечаний",
        f"{len(scope['outputs'])} типизированных выходов",
        f"{len(scope['decisions'])} решений коллегиальных органов",
    ]
    scope_note = "Управленческий срез строится на фактических демонстрационных данных из seed."
    if selected["scope"] == "mine" and primary_user:
        scope_note = (
            f"Показан персональный контур текущего пользователя {primary_user.full_name} "
            "по связанным проектам, задачам и поручениям."
        )

    return {
        "title": "Аналитика проектного портфеля",
        "subtitle": (
            "Экран объединяет KPI, портфельные диаграммы и контрольные выборки по инициативам, "
            "проектам, изменениям, рискам, задачам, поручениям и решениям коллегиальных органов."
            " Замечания и документы учитываются как отдельные предметные объекты."
        ),
        "coverage": " · ".join(parts),
        "scope_note": scope_note,
    }


def _build_kpis(scope):
    projects = scope["projects"]
    tasks = scope["tasks"]
    risks = scope["risks"]
    changes = scope["changes"]
    assignments = scope["assignments"]
    remarks = scope["remarks"]
    outputs = scope["outputs"]
    documents = scope["documents"]
    decisions = scope["decisions"]

    opening_projects = [project for project in projects if project.status in OPENING_PROJECT_STATUSES]
    active_projects = [project for project in projects if project.status == "active"]
    changing_projects = [
        project for project in projects if any(change.status in ACTIVE_CHANGE_STATUSES for change in project.change_requests)
    ]
    closed_projects = [project for project in projects if project.status == "closed"]
    overdue_tasks = [task for task in tasks if _is_overdue(task)]
    critical_risks = [risk for risk in risks if risk.impact == "high" and risk.status != "closed"]
    open_changes = [change for change in changes if change.status in ACTIVE_CHANGE_STATUSES]
    committee_decisions = [decision for decision in decisions if decision.status in FINAL_DECISION_STATUSES]
    active_assignments = [assignment for assignment in assignments if _assignment_status(assignment) in ACTIVE_ASSIGNMENT_STATUSES]
    completed_assignments = [assignment for assignment in assignments if _assignment_status(assignment) == "completed"]
    overdue_assignments = [assignment for assignment in assignments if _assignment_status(assignment) == "overdue"]
    active_remarks = [remark for remark in remarks if _remark_status(remark) in {"new", "in_progress", "overdue"}]
    overdue_remarks = [remark for remark in remarks if _remark_status(remark) == "overdue"]

    return [
        _kpi("Всего инициатив", len(scope["initiatives"]), "Карточки инициатив в выбранном срезе", "sky"),
        _kpi("Всего проектов", len(projects), "Проектный портфель в текущем срезе", "bank"),
        _kpi("Действующие проекты", len(active_projects), "Статус active", "emerald"),
        _kpi("Проекты на открытии", len(opening_projects), "Внутреннее, офисное и комитетное открытие", "amber"),
        _kpi("Проекты на изменении", len(changing_projects), "Есть активный запрос на изменение", "violet"),
        _kpi("Закрытые проекты", len(closed_projects), "Статус closed", "slate"),
        _kpi("Просроченные задачи", len(overdue_tasks), "Задачи с истекшим сроком и незавершённым статусом", "red"),
        _kpi("Критичные риски", len(critical_risks), "Риски с impact=high и не закрытым статусом", "red"),
        _kpi("Открытые запросы на изменение", len(open_changes), "Статусы draft, review, approved", "amber"),
        _kpi("Выходы на коллегиальный орган", len(decisions), "Все зафиксированные выходы в выбранном срезе", "bank"),
        _kpi("Решения коллегиального органа", len(committee_decisions), "Решения со статусами approved, rework, rejected", "emerald"),
        _kpi("Всего поручений", len(assignments), "Самостоятельная сущность поручений коллегиального органа", "violet"),
        _kpi("Активные поручения", len(active_assignments), "Статусы new, in_progress и overdue", "amber"),
        _kpi("Исполненные поручения", len(completed_assignments), "Статус completed", "emerald"),
        _kpi("Просроченные поручения", len(overdue_assignments), "Поручения с нарушенным сроком исполнения", "red"),
        _kpi("Всего замечаний", len(remarks), "Самостоятельная сущность замечаний", "bank"),
        _kpi("Активные замечания", len(active_remarks), "Статусы new, in_progress и overdue", "amber"),
        _kpi("Просроченные замечания", len(overdue_remarks), "Замечания с нарушенным сроком отработки", "red"),
        _kpi("Типизированные документы", len(documents), "Записи document_records", "sky"),
        _kpi("Типизированные выходы", len(outputs), "Записи management_outputs", "violet"),
    ]


def _build_charts(scope):
    initiatives = scope["initiatives"]
    projects = scope["projects"]
    tasks = scope["tasks"]
    risks = scope["risks"]
    changes = scope["changes"]
    assignments = scope["assignments"]
    remarks = scope["remarks"]
    outputs = scope["outputs"]
    documents = scope["documents"]
    decisions = scope["decisions"]

    charts = [
        _doughnut_chart(
            chart_id="initiativeStatusChart",
            title="Инициативы по статусам",
            subtitle="Статусный баланс верхнего контура портфеля.",
            counts=Counter(item.status for item in initiatives),
            order=INITIATIVE_STATUS_ORDER,
            span="normal",
        ),
        _doughnut_chart(
            chart_id="projectStatusChart",
            title="Проекты по статусам",
            subtitle="Открытие, активная фаза, пауза и закрытие.",
            counts=Counter(item.status for item in projects),
            order=PROJECT_STATUS_ORDER,
            span="normal",
        ),
        _doughnut_chart(
            chart_id="taskStatusChart",
            title="Задачи по статусам",
            subtitle="Операционный контур исполнения по задачам.",
            counts=Counter(item.status for item in tasks),
            order=TASK_STATUS_ORDER,
            span="normal",
        ),
        _horizontal_bar_chart(
            chart_id="overdueTasksChart",
            title="Просроченные задачи по проектам",
            subtitle="Точки риска по срокам исполнения.",
            labels_values=_overdue_project_counts(tasks),
            color="#ef4444",
            span="wide",
        ),
        _risk_chart(risks),
        _change_chart(changes),
        _committee_type_chart(decisions),
        _decision_dynamics_chart(decisions),
        _assignment_status_chart(assignments),
        _assignment_project_chart(assignments),
        _remark_status_chart(remarks),
        _remarks_project_chart(remarks),
        _output_type_chart(outputs),
        _document_type_chart(documents),
        _workload_people_chart(tasks, assignments),
        _workload_role_chart(tasks, assignments),
        _budget_chart(projects),
    ]
    return charts


def _build_sections(scope):
    maps = scope["maps"]
    decisions_by_project = defaultdict(list)
    for decision in scope["decisions"]:
        if decision.entity_type == "project":
            decisions_by_project[decision.entity_id].append(decision)

    return [
        {
            "title": "Просроченные задачи",
            "note": "Топ задач с истекшим сроком и прямыми переходами в карточки.",
            "items": _overdue_task_items(scope["tasks"]),
            "empty_text": "В выбранном срезе просроченных задач нет.",
        },
        {
            "title": "Проекты с критичными рисками",
            "note": "Проекты, где есть незакрытые риски с impact=high.",
            "items": _critical_risk_items(scope["projects"]),
            "empty_text": "Критичных рисков в выбранном срезе нет.",
        },
        {
            "title": "Проекты на открытии",
            "note": "Проекты, требующие внимания на этапе согласований и комитетов.",
            "items": _opening_project_items(scope["projects"], decisions_by_project),
            "empty_text": "Проектов на открытии в выбранном срезе нет.",
        },
        {
            "title": "Проекты на изменении",
            "note": "Активные изменения по бюджету, срокам, эффектам и составу работ.",
            "items": _change_project_items(scope["projects"]),
            "empty_text": "Активных изменений в выбранном срезе нет.",
        },
        {
            "title": "Последние решения",
            "note": "Свежие решения коллегиальных органов с переходом в карточки сущностей.",
            "items": _decision_items(scope["decisions"], maps),
            "empty_text": "По выбранному периоду решений не найдено.",
        },
        {
            "title": "Последние поручения",
            "note": "Реальные записи поручений коллегиального органа с переходом в карточку поручения.",
            "items": _assignment_items(scope["assignments"]),
            "empty_text": "Открытых поручений по выбранному срезу нет.",
        },
        {
            "title": "Активные замечания",
            "note": "Самостоятельные замечания с ответственными, сроками и статусами отработки.",
            "items": _remark_items(scope["remarks"]),
            "empty_text": "Активных замечаний по выбранному срезу нет.",
        },
        {
            "title": "Проекты с активными замечаниями",
            "note": "Проекты и инициативы с наибольшим количеством незакрытых замечаний.",
            "items": _project_remark_items(scope["remarks"]),
            "empty_text": "Проектов с активными замечаниями нет.",
        },
        {
            "title": "Последние события аудита",
            "note": "Свежие изменения карточек проекта, задач, изменений и закрытий.",
            "items": _audit_items(scope["audit_logs"], maps),
            "empty_text": "События аудита по выбранному срезу не найдены.",
        },
    ]


def _build_limitations():
    return [
        {
            "title": "История отработки замечаний базовая",
            "text": "Замечания уже хранятся как отдельные записи с автором, ответственным, сроком и статусом; детальный workflow согласования ответа пока ведется через статус и комментарий отработки.",
        },
        {
            "title": "Эффект не суммируется между проектами",
            "text": "Effect metrics содержат разные единицы измерения, поэтому экран использует их как источник качественного анализа, а бюджетный график строится по числовым полям проекта и budget lines.",
        },
        {
            "title": "Персонализация базовая",
            "text": "Режим `мои` использует session-based current_user. Это внутренний безопасный режим без production-аутентификации, но агрегаты уже строятся по текущему сотруднику.",
        },
    ]


def _build_data_sources(scope):
    return [
        {"label": "Инициативы", "value": len(scope["initiatives"])},
        {"label": "Проекты", "value": len(scope["projects"])},
        {"label": "Задачи", "value": len(scope["tasks"])},
        {"label": "Поручения", "value": len(scope["assignments"])},
        {"label": "Замечания", "value": len(scope["remarks"])},
        {"label": "Выходы", "value": len(scope["outputs"])},
        {"label": "Документы", "value": len(scope["documents"])},
        {"label": "Согласования", "value": len(scope["approvals"])},
        {"label": "Риски", "value": len(scope["risks"])},
        {"label": "Изменения", "value": len(scope["changes"])},
        {"label": "Решения КО", "value": len(scope["decisions"])},
        {"label": "Аудит", "value": len(scope["audit_logs"])},
    ]


def _project_matches(project, selected, period_start, primary_user):
    if selected["project_status"] != "all" and project.status != selected["project_status"]:
        return False
    if selected["initiative_status"] != "all":
        if not project.initiative or project.initiative.status != selected["initiative_status"]:
            return False
    if selected["department"] != "all" and project.department != selected["department"]:
        return False
    if selected["risk_level"] != "all" and project.risk_level != selected["risk_level"]:
        return False
    if selected["role"] != "all":
        role_matches = any(
            task.assignee and task.assignee.role == selected["role"] for task in project.tasks
        ) or any(
            _assignment_owner_role(assignment) == selected["role"]
            for assignment in project.committee_assignments
        )
        if not role_matches:
            return False
    if selected["scope"] == "mine" and primary_user:
        scope_matches = any(task.assignee_id == primary_user.id for task in project.tasks) or any(
            _assignment_owned_by(assignment, primary_user)
            for assignment in project.committee_assignments
        )
        if not scope_matches:
            return False
    if not _period_matches(project.start_date, project.end_date, _as_date(project.created_at), period_start):
        return False
    return True


def _task_matches(task, selected, primary_user):
    if selected["role"] != "all":
        if not task.assignee or task.assignee.role != selected["role"]:
            return False
    if selected["scope"] == "mine" and primary_user:
        if task.assignee_id != primary_user.id:
            return False
    return True


def _assignment_matches(assignment, selected, period_start, primary_user):
    if selected["role"] != "all" and _assignment_owner_role(assignment) != selected["role"]:
        return False
    if selected["scope"] == "mine" and primary_user and not _assignment_owned_by(assignment, primary_user):
        return False
    if not _period_matches(
        assignment.due_date,
        assignment.due_date,
        _as_date(assignment.created_at),
        period_start,
    ):
        return False
    return True


def _remark_matches(remark, selected, period_start, primary_user):
    if selected["role"] != "all":
        role_matches = (
            remark.assignee
            and remark.assignee.role == selected["role"]
        ) or (
            remark.author
            and remark.author.role == selected["role"]
        )
        if not role_matches:
            return False
    if selected["scope"] == "mine" and primary_user:
        if not (
            remark.assignee_user_id == primary_user.id
            or remark.author_user_id == primary_user.id
            or (remark.assignee and remark.assignee.role == primary_user.role)
        ):
            return False
    if not _period_matches(
        remark.due_date,
        remark.due_date,
        _as_date(remark.created_at),
        period_start,
    ):
        return False
    return True


def _period_matches(start_value, end_value, fallback_value, period_start):
    if period_start is None:
        return True
    if start_value and end_value:
        return end_value >= period_start or start_value >= period_start
    if end_value:
        return end_value >= period_start
    if start_value:
        return start_value >= period_start
    return bool(fallback_value and fallback_value >= period_start)


def _point_in_period(point_value, period_start):
    if period_start is None:
        return True
    return bool(point_value and point_value >= period_start)


def _as_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return value.date()


def _kpi(title, value, note, tone):
    return {"title": title, "value": value, "note": note, "tone": tone}


def _doughnut_chart(*, chart_id, title, subtitle, counts, order, span):
    labels, values = _ordered_counts(counts, order)
    return _chart_card(
        chart_id=chart_id,
        title=title,
        subtitle=subtitle,
        span=span,
        height_class="h-72",
        empty_text="Нет данных для диаграммы в выбранном срезе.",
        config={
            "type": "doughnut",
            "data": {
                "labels": labels,
                "datasets": [
                    {
                        "data": values,
                        "backgroundColor": PALETTE[: len(values)] or PALETTE[:1],
                        "borderWidth": 0,
                    }
                ],
            },
            "options": {
                "maintainAspectRatio": False,
                "cutout": "62%",
                "plugins": {
                    "legend": {"position": "bottom", "labels": {"usePointStyle": True, "boxWidth": 10}}
                },
            },
        },
        has_data=any(values),
    )


def _horizontal_bar_chart(*, chart_id, title, subtitle, labels_values, color, span, empty_text="В выбранном срезе нет данных для диаграммы."):
    labels = [item["label"] for item in labels_values]
    values = [item["value"] for item in labels_values]
    return _chart_card(
        chart_id=chart_id,
        title=title,
        subtitle=subtitle,
        span=span,
        height_class="h-80",
        empty_text=empty_text,
        config={
            "type": "bar",
            "data": {
                "labels": labels,
                "datasets": [
                    {
                        "data": values,
                        "backgroundColor": color,
                        "borderRadius": 10,
                    }
                ],
            },
            "options": {
                "maintainAspectRatio": False,
                "indexAxis": "y",
                "plugins": {"legend": {"display": False}},
                "scales": {
                    "x": {"beginAtZero": True, "ticks": {"precision": 0}},
                    "y": {"ticks": {"autoSkip": False}},
                },
            },
        },
        has_data=any(values),
    )


def _risk_chart(risks):
    counts = Counter(risk.impact for risk in risks if risk.status != "closed")
    keys = [item for item in RISK_LEVEL_ORDER if counts.get(item)]
    labels = [RISK_LEVEL_LABELS.get(item, item) for item in keys]
    values = [int(counts.get(item, 0)) for item in keys]
    colors = {"high": "#ef4444", "medium": "#f59e0b", "low": "#22c55e"}
    return _chart_card(
        chart_id="riskImpactChart",
        title="Риски по уровню критичности",
        subtitle="Открытые и мониторинговые риски по impact.",
        span="normal",
        height_class="h-72",
        empty_text="Активных рисков в выбранном срезе нет.",
        config={
            "type": "bar",
            "data": {
                "labels": labels,
                "datasets": [
                    {
                        "data": values,
                        "backgroundColor": [colors[item] for item in keys],
                        "borderRadius": 10,
                    }
                ],
            },
            "options": {
                "maintainAspectRatio": False,
                "plugins": {"legend": {"display": False}},
                "scales": {"y": {"beginAtZero": True, "ticks": {"precision": 0}}},
            },
        },
        has_data=any(values),
    )


def _change_chart(changes):
    projects = sorted({change.project.code for change in changes})
    datasets = []
    for index, status in enumerate(CHANGE_STATUS_ORDER):
        values = []
        for project_code in projects:
            values.append(
                sum(1 for change in changes if change.project.code == project_code and change.status == status)
            )
        if any(values):
            datasets.append(
                {
                    "label": STATUS_LABELS.get(status, status),
                    "data": values,
                    "backgroundColor": PALETTE[index % len(PALETTE)],
                    "borderRadius": 8,
                }
            )
    return _chart_card(
        chart_id="changeRequestsChart",
        title="Запросы на изменение по статусам и проектам",
        subtitle="Стек по проектам с детализацией по стадиям изменения.",
        span="wide",
        height_class="h-80",
        empty_text="Запросов на изменение в выбранном срезе нет.",
        config={
            "type": "bar",
            "data": {"labels": projects, "datasets": datasets},
            "options": {
                "maintainAspectRatio": False,
                "plugins": {"legend": {"position": "bottom"}},
                "scales": {
                    "x": {"stacked": True},
                    "y": {"beginAtZero": True, "stacked": True, "ticks": {"precision": 0}},
                },
            },
        },
        has_data=bool(datasets),
    )


def _committee_type_chart(decisions):
    counts = Counter(decision.decision_type for decision in decisions)
    labels = [DECISION_TYPE_LABELS.get(item, item) for item in DECISION_TYPE_ORDER if counts.get(item)]
    values = [int(counts.get(item, 0)) for item in DECISION_TYPE_ORDER if counts.get(item)]
    return _chart_card(
        chart_id="committeeTypeChart",
        title="Выходы на коллегиальные органы по типам",
        subtitle="Инициативы, открытие проектов, изменения и закрытия.",
        span="normal",
        height_class="h-72",
        empty_text="Выходов на коллегиальные органы в выбранном срезе нет.",
        config={
            "type": "bar",
            "data": {
                "labels": labels,
                "datasets": [
                    {
                        "data": values,
                        "backgroundColor": PALETTE[: len(values)],
                        "borderRadius": 10,
                    }
                ],
            },
            "options": {
                "maintainAspectRatio": False,
                "plugins": {"legend": {"display": False}},
                "scales": {"y": {"beginAtZero": True, "ticks": {"precision": 0}}},
            },
        },
        has_data=any(values),
    )


def _decision_dynamics_chart(decisions):
    all_counts = defaultdict(int)
    final_counts = defaultdict(int)
    for decision in decisions:
        point = decision.meeting_date or _as_date(decision.created_at)
        if point is None:
            continue
        key = point.replace(day=1)
        all_counts[key] += 1
        if decision.status in FINAL_DECISION_STATUSES:
            final_counts[key] += 1
    buckets = sorted(all_counts.keys())[-6:]
    labels = [bucket.strftime("%m.%Y") for bucket in buckets]
    all_values = [all_counts[bucket] for bucket in buckets]
    final_values = [final_counts[bucket] for bucket in buckets]
    return _chart_card(
        chart_id="decisionDynamicsChart",
        title="Динамика решений коллегиального органа",
        subtitle="Сравнение всех выходов и финализированных решений по месяцам.",
        span="wide",
        height_class="h-80",
        empty_text="Недостаточно данных для динамики решений.",
        config={
            "type": "line",
            "data": {
                "labels": labels,
                "datasets": [
                    {
                        "label": "Выходы",
                        "data": all_values,
                        "borderColor": "#1d6fd4",
                        "backgroundColor": "rgba(29,111,212,0.12)",
                        "fill": True,
                        "tension": 0.35,
                    },
                    {
                        "label": "Решения",
                        "data": final_values,
                        "borderColor": "#22c55e",
                        "backgroundColor": "rgba(34,197,94,0.10)",
                        "fill": False,
                        "tension": 0.3,
                    },
                ],
            },
            "options": {
                "maintainAspectRatio": False,
                "plugins": {"legend": {"position": "bottom"}},
                "scales": {"y": {"beginAtZero": True, "ticks": {"precision": 0}}},
            },
        },
        has_data=any(all_values) or any(final_values),
    )


def _assignment_status_chart(assignments):
    counts = Counter(_assignment_status(assignment) for assignment in assignments)
    labels = [STATUS_LABELS.get(item, item) for item in ASSIGNMENT_STATUS_ORDER if counts.get(item)]
    values = [int(counts.get(item, 0)) for item in ASSIGNMENT_STATUS_ORDER if counts.get(item)]
    return _chart_card(
        chart_id="assignmentStatusChart",
        title="Поручения по статусам",
        subtitle="Новая самостоятельная сущность поручений коллегиального органа.",
        span="normal",
        height_class="h-72",
        empty_text="Поручений в выбранном срезе нет.",
        config={
            "type": "doughnut",
            "data": {
                "labels": labels,
                "datasets": [
                    {
                        "data": values,
                        "backgroundColor": PALETTE[: len(values)],
                        "borderWidth": 0,
                    }
                ],
            },
            "options": {
                "maintainAspectRatio": False,
                "cutout": "60%",
                "plugins": {"legend": {"position": "bottom"}},
            },
        },
        has_data=any(values),
    )


def _assignment_project_chart(assignments):
    counts = Counter()
    for assignment in assignments:
        if _assignment_status(assignment) in DONE_ASSIGNMENT_STATUSES:
            continue
        if assignment.project:
            label = assignment.project.code
        elif assignment.initiative:
            label = assignment.initiative.code
        else:
            label = "Без привязки"
        counts[label] += 1

    rows = sorted(
        [{"label": label, "value": value} for label, value in counts.items()],
        key=lambda item: (-item["value"], item["label"]),
    )[:8]
    labels = [item["label"] for item in rows]
    values = [item["value"] for item in rows]
    return _chart_card(
        chart_id="assignmentProjectChart",
        title="Активные поручения по проектам",
        subtitle="Где сосредоточен текущий контур исполнения решений коллегиальных органов.",
        span="wide",
        height_class="h-80",
        empty_text="Нет активных поручений для проектного разреза.",
        config={
            "type": "bar",
            "data": {
                "labels": labels,
                "datasets": [
                    {
                        "data": values,
                        "backgroundColor": "#8b5cf6",
                        "borderRadius": 10,
                    }
                ],
            },
            "options": {
                "maintainAspectRatio": False,
                "plugins": {"legend": {"display": False}},
                "scales": {"y": {"beginAtZero": True, "ticks": {"precision": 0}}},
            },
        },
        has_data=any(values),
    )


def _remark_status_chart(remarks):
    counts = Counter(_remark_status(remark) for remark in remarks)
    labels = [STATUS_LABELS.get(item, item) for item in REMARK_STATUS_ORDER if counts.get(item)]
    values = [int(counts.get(item, 0)) for item in REMARK_STATUS_ORDER if counts.get(item)]
    return _chart_card(
        chart_id="remarkStatusChart",
        title="Замечания по статусам",
        subtitle="Отдельная сущность замечаний: новые, в работе, отработанные и просроченные.",
        span="normal",
        height_class="h-72",
        empty_text="Замечаний в выбранном срезе нет.",
        config={
            "type": "doughnut",
            "data": {
                "labels": labels,
                "datasets": [
                    {
                        "data": values,
                        "backgroundColor": PALETTE[: len(values)],
                        "borderWidth": 0,
                    }
                ],
            },
            "options": {
                "maintainAspectRatio": False,
                "cutout": "60%",
                "plugins": {"legend": {"position": "bottom"}},
            },
        },
        has_data=any(values),
    )


def _remarks_project_chart(remarks):
    counts = Counter()
    for remark in remarks:
        if _remark_status(remark) in {"resolved", "rejected"}:
            continue
        if remark.project:
            label = remark.project.code
        elif remark.initiative:
            label = remark.initiative.code
        else:
            label = "Без привязки"
        counts[label] += 1
    rows = sorted(
        [{"label": label, "value": value} for label, value in counts.items()],
        key=lambda item: (-item["value"], item["label"]),
    )[:8]
    return _horizontal_bar_chart(
        chart_id="activeRemarksProjectChart",
        title="Активные замечания по проектам",
        subtitle="Проекты и инициативы с наибольшим количеством открытых замечаний.",
        labels_values=rows,
        color="#f59e0b",
        span="wide",
    )


def _output_type_chart(outputs):
    counts = Counter(output.output_type for output in outputs)
    labels = [OUTPUT_TYPE_LABELS.get(item, item) for item in OUTPUT_TYPE_ORDER if counts.get(item)]
    values = [int(counts.get(item, 0)) for item in OUTPUT_TYPE_ORDER if counts.get(item)]
    return _chart_card(
        chart_id="managementOutputTypeChart",
        title="Выходы по типам",
        subtitle="Типизированные управленческие выходы: открытие, изменения, закрытие и материалы КО.",
        span="normal",
        height_class="h-72",
        empty_text="Типизированных выходов в выбранном срезе нет.",
        config={
            "type": "bar",
            "data": {
                "labels": labels,
                "datasets": [{"data": values, "backgroundColor": "#1558b0", "borderRadius": 10}],
            },
            "options": {
                "maintainAspectRatio": False,
                "plugins": {"legend": {"display": False}},
                "scales": {"y": {"beginAtZero": True, "ticks": {"precision": 0}}},
            },
        },
        has_data=any(values),
    )


def _document_type_chart(documents):
    counts = Counter(document.document_type for document in documents)
    labels = [DOCUMENT_TYPE_LABELS.get(item, item) for item in DOCUMENT_TYPE_ORDER if counts.get(item)]
    values = [int(counts.get(item, 0)) for item in DOCUMENT_TYPE_ORDER if counts.get(item)]
    return _chart_card(
        chart_id="documentTypeChart",
        title="Документы по типам",
        subtitle="Паспорта, решения, финансовые материалы, ресурсные планы и расчёты эффекта.",
        span="normal",
        height_class="h-72",
        empty_text="Типизированных документов в выбранном срезе нет.",
        config={
            "type": "bar",
            "data": {
                "labels": labels,
                "datasets": [{"data": values, "backgroundColor": "#38bdf8", "borderRadius": 10}],
            },
            "options": {
                "maintainAspectRatio": False,
                "plugins": {"legend": {"display": False}},
                "scales": {"y": {"beginAtZero": True, "ticks": {"precision": 0}}},
            },
        },
        has_data=any(values),
    )


def _workload_people_chart(tasks, assignments):
    counts = Counter(
        task.assignee.full_name for task in tasks if task.assignee and task.status != "done"
    )
    for assignment in assignments:
        if assignment.assignee and _assignment_status(assignment) not in DONE_ASSIGNMENT_STATUSES:
            counts[assignment.assignee.full_name] += 1
    top_rows = sorted(
        [{"label": label, "value": value} for label, value in counts.items()],
        key=lambda item: (-item["value"], item["label"]),
    )[:8]
    labels = [item["label"] for item in top_rows]
    values = [item["value"] for item in top_rows]
    return _chart_card(
        chart_id="workloadPeopleChart",
        title="Нагрузка по участникам",
        subtitle="Открытые задачи и активные поручения на сотрудников с наибольшей нагрузкой.",
        span="wide",
        height_class="h-80",
        empty_text="Нет открытых задач и поручений с назначенными исполнителями.",
        config={
            "type": "bar",
            "data": {
                "labels": labels,
                "datasets": [
                    {
                        "data": values,
                        "backgroundColor": "#0c6ad8",
                        "borderRadius": 10,
                    }
                ],
            },
            "options": {
                "maintainAspectRatio": False,
                "plugins": {"legend": {"display": False}},
                "scales": {"y": {"beginAtZero": True, "ticks": {"precision": 0}}},
            },
        },
        has_data=any(values),
    )


def _workload_role_chart(tasks, assignments):
    counts = Counter(
        task.assignee.role for task in tasks if task.assignee and task.status != "done"
    )
    for assignment in assignments:
        role = assignment.assignee.role if assignment.assignee else assignment.assignee_role
        if role and _assignment_status(assignment) not in DONE_ASSIGNMENT_STATUSES:
            counts[role] += 1
    labels = [ROLE_LABELS.get(item, item) for item in ROLE_ORDER if counts.get(item)]
    values = [int(counts.get(item, 0)) for item in ROLE_ORDER if counts.get(item)]
    return _chart_card(
        chart_id="workloadRoleChart",
        title="Нагрузка по ролям",
        subtitle="Распределение открытых задач и активных поручений по ролевому контуру.",
        span="normal",
        height_class="h-72",
        empty_text="Нет данных по ролям в выбранном срезе.",
        config={
            "type": "doughnut",
            "data": {
                "labels": labels,
                "datasets": [
                    {
                        "data": values,
                        "backgroundColor": PALETTE[: len(values)],
                        "borderWidth": 0,
                    }
                ],
            },
            "options": {
                "maintainAspectRatio": False,
                "cutout": "58%",
                "plugins": {"legend": {"position": "bottom"}},
            },
        },
        has_data=any(values),
    )


def _budget_chart(projects):
    top_projects = sorted(projects, key=lambda item: float(item.budget_amount or 0), reverse=True)[:8]
    labels = [project.code for project in top_projects]
    project_budgets = [float(project.budget_amount or 0) for project in top_projects]
    budget_lines = [float(project.total_budget_lines() or 0) for project in top_projects]
    return _chart_card(
        chart_id="budgetChart",
        title="Бюджет по проектам",
        subtitle="Сопоставление лимита проекта и суммы budget lines.",
        span="wide",
        height_class="h-80",
        empty_text="По выбранному срезу нет бюджетных данных.",
        config={
            "type": "bar",
            "data": {
                "labels": labels,
                "datasets": [
                    {
                        "label": "Бюджет проекта",
                        "data": project_budgets,
                        "backgroundColor": "#0e3a78",
                        "borderRadius": 10,
                    },
                    {
                        "label": "Сумма budget lines",
                        "data": budget_lines,
                        "backgroundColor": "#38bdf8",
                        "borderRadius": 10,
                    },
                ],
            },
            "options": {
                "maintainAspectRatio": False,
                "plugins": {"legend": {"position": "bottom"}},
                "scales": {"y": {"beginAtZero": True}},
            },
        },
        has_data=any(project_budgets) or any(budget_lines),
    )


def _chart_card(*, chart_id, title, subtitle, span, height_class, empty_text, config, has_data):
    return {
        "id": chart_id,
        "title": title,
        "subtitle": subtitle,
        "span_class": "xl:col-span-2" if span == "wide" else "",
        "height_class": height_class,
        "empty_text": empty_text,
        "config": config,
        "has_data": has_data,
    }


def _ordered_counts(counts, order):
    keys = [item for item in order if counts.get(item)]
    remaining = [item for item in counts if item not in keys]
    keys.extend(sorted(remaining))
    labels = [STATUS_LABELS.get(item, item) for item in keys]
    values = [int(counts.get(item, 0)) for item in keys]
    return labels, values


def _overdue_project_counts(tasks):
    counts = Counter(task.project.code for task in tasks if _is_overdue(task))
    return sorted(
        [{"label": label, "value": value} for label, value in counts.items()],
        key=lambda item: (-item["value"], item["label"]),
    )[:8]


def _overdue_task_items(tasks):
    rows = sorted(
        [task for task in tasks if _is_overdue(task)],
        key=lambda item: (item.due_date or date.max, -_priority_weight(item.priority), item.key),
    )[:6]
    items = []
    for task in rows:
        days_overdue = (date.today() - task.due_date).days if task.due_date else 0
        items.append(
            _list_item(
                title=f"{task.key} · {task.title}",
                note=task.project.name,
                meta=f"{task.project.code} · {task.assignee.full_name if task.assignee else 'Без исполнителя'} · срок {format_date(task.due_date)}",
                badge=f"{days_overdue} дн. просрочки",
                tone="red" if task.priority == "critical" else "amber",
                url=url_for("tasks.detail", task_id=task.id),
                context_label=f"Проект {task.project.code}",
                context_url=url_for("projects.detail", project_id=task.project_id),
            )
        )
    return items


def _critical_risk_items(projects):
    rows = []
    for project in projects:
        project_risks = [risk for risk in project.risks if risk.impact == "high" and risk.status != "closed"]
        if not project_risks:
            continue
        rows.append((project, project_risks))
    rows.sort(key=lambda item: (-len(item[1]), item[0].end_date or date.max, item[0].code))

    items = []
    for project, project_risks in rows[:6]:
        top_titles = ", ".join(risk.title for risk in project_risks[:2])
        if len(project_risks) > 2:
            top_titles += " и др."
        items.append(
            _list_item(
                title=f"{project.code} · {project.name}",
                note=top_titles,
                meta=f"{project.department} · {STATUS_LABELS.get(project.status, project.status)}",
                badge=f"{len(project_risks)} крит. риска",
                tone="red",
                url=url_for("projects.detail", project_id=project.id, tab="risks"),
            )
        )
    return items


def _opening_project_items(projects, decisions_by_project):
    rows = []
    for project in projects:
        if project.status not in OPENING_PROJECT_STATUSES:
            continue
        active_approvals = [approval for approval in project.approvals if approval.status in ACTIVE_APPROVAL_STATUSES]
        latest_decision = sorted(
            decisions_by_project.get(project.id, []),
            key=lambda item: item.meeting_date or _as_date(item.created_at) or date.min,
            reverse=True,
        )
        rows.append((project, active_approvals, latest_decision[0] if latest_decision else None))
    rows.sort(
        key=lambda item: (
            -len(item[1]),
            _status_stage_weight(item[0].status),
            item[0].end_date or date.max,
        )
    )

    items = []
    for project, active_approvals, latest_decision in rows[:6]:
        decision_note = (
            f"выход {format_date(latest_decision.meeting_date)}"
            if latest_decision and latest_decision.meeting_date
            else f"план завершения {format_date(project.end_date)}"
        )
        items.append(
            _list_item(
                title=f"{project.code} · {project.name}",
                note=f"{len(active_approvals)} активных согласования · {decision_note}",
                meta=f"{STATUS_LABELS.get(project.status, project.status)} · {project.department}",
                badge="Требует внимания",
                tone="amber",
                url=url_for("projects.output_detail", project_id=project.id),
                context_label="Карточка проекта",
                context_url=url_for("projects.detail", project_id=project.id),
            )
        )
    return items


def _change_project_items(projects):
    rows = []
    for project in projects:
        active_changes = [change for change in project.change_requests if change.status in ACTIVE_CHANGE_STATUSES]
        if not active_changes:
            continue
        latest_change = sorted(
            active_changes,
            key=lambda item: item.updated_at or item.created_at,
            reverse=True,
        )[0]
        rows.append((project, active_changes, latest_change))
    rows.sort(key=lambda item: (-len(item[1]), -(item[2].id or 0), item[0].code))

    items = []
    for project, active_changes, latest_change in rows[:6]:
        delta = float((latest_change.new_budget_amount or 0) - (latest_change.old_budget_amount or 0))
        delta_note = f"изменение бюджета {format_signed_money(delta)}"
        items.append(
            _list_item(
                title=f"{project.code} · {project.name}",
                note=f"{latest_change.code} · {latest_change.title} · {delta_note}",
                meta=f"{len(active_changes)} активн. запрос(ов) · {STATUS_LABELS.get(latest_change.status, latest_change.status)}",
                badge="На изменении",
                tone="violet",
                url=url_for("changes.detail", change_id=latest_change.id),
                context_label="Карточка проекта",
                context_url=url_for("projects.detail", project_id=project.id),
            )
        )
    return items


def _decision_items(decisions, maps):
    items = []
    for decision in sorted(
        decisions,
        key=lambda item: item.meeting_date or _as_date(item.created_at) or date.min,
        reverse=True,
    )[:6]:
        resolved = _resolve_decision(decision, maps)
        if not resolved:
            continue
        items.append(
            _list_item(
                title=resolved["title"],
                note=_truncate(decision.summary or "Решение зафиксировано в карточке сущности."),
                meta=f"{decision.committee_name or 'Коллегиальный орган'} · {format_date(decision.meeting_date)} · {decision.protocol_number or 'без протокола'}",
                badge=STATUS_LABELS.get(decision.status, decision.status),
                tone=_tone_for_status(decision.status),
                url=resolved["url"],
            )
        )
    return items


def _assignment_items(assignments):
    items = []
    filtered = sorted(
        assignments,
        key=lambda item: (item.due_date or date.max, item.updated_at or item.created_at),
    )
    for assignment in filtered[:6]:
        status = _assignment_status(assignment)
        context_url = None
        context_label = None
        if assignment.project_id:
            context_url = url_for("projects.detail", project_id=assignment.project_id)
            context_label = f"Проект {assignment.project.code}"
        elif assignment.initiative_id:
            context_url = url_for("initiatives.detail", initiative_id=assignment.initiative_id)
            context_label = f"Инициатива {assignment.initiative.code}"
        items.append(
            _list_item(
                title=assignment.title,
                note=_truncate(assignment.description or assignment.resolution_note or "Поручение ожидает исполнения."),
                meta=(
                    f"{assignment.assignee.full_name if assignment.assignee else 'Не назначено'}"
                    f" · срок {format_date(assignment.due_date)}"
                ),
                badge=STATUS_LABELS.get(status, status),
                tone=_tone_for_status(status),
                url=url_for("assignments.detail", assignment_id=assignment.id),
                context_label=context_label,
                context_url=context_url,
            )
        )
    return items


def _remark_items(remarks):
    items = []
    active = [
        remark
        for remark in remarks
        if _remark_status(remark) in {"new", "in_progress", "overdue"}
    ]
    active.sort(
        key=lambda item: (
            _remark_status(item) != "overdue",
            item.due_date or date.max,
            item.updated_at or item.created_at or datetime.min,
        )
    )
    for remark in active[:6]:
        context = remark.project.code if remark.project else remark.initiative.code if remark.initiative else "Без контекста"
        url = _remark_url(remark)
        items.append(
            _list_item(
                title=f"{context} · {remark.section_key or 'general'}",
                note=_truncate(remark.text),
                meta=(
                    f"{remark.assignee.full_name if remark.assignee else 'Не назначено'}"
                    f" · срок {format_date(remark.due_date)}"
                ),
                badge=STATUS_LABELS.get(_remark_status(remark), _remark_status(remark)),
                tone=_tone_for_status(_remark_status(remark)),
                url=url,
            )
        )
    return items


def _project_remark_items(remarks):
    grouped = defaultdict(list)
    for remark in remarks:
        if _remark_status(remark) in {"resolved", "rejected"}:
            continue
        key = remark.project or remark.initiative
        if key is not None:
            grouped[key].append(remark)

    rows = sorted(grouped.items(), key=lambda item: (-len(item[1]), getattr(item[0], "code", "")))
    items = []
    for entity, entity_remarks in rows[:6]:
        latest = sorted(entity_remarks, key=lambda item: item.updated_at, reverse=True)[0]
        is_project = hasattr(entity, "risk_level")
        url = (
            url_for("projects.detail", project_id=entity.id, tab="remarks")
            if is_project
            else url_for("initiatives.detail", initiative_id=entity.id, tab="remarks")
        )
        items.append(
            _list_item(
                title=f"{entity.code} · {entity.name}",
                note=_truncate(latest.text),
                meta=f"{len(entity_remarks)} активн. замечаний",
                badge="Есть замечания",
                tone="amber",
                url=url,
            )
        )
    return items


def _audit_items(audit_logs, maps):
    items = []
    for event in audit_logs[:6]:
        resolved = _resolve_audit(event, maps)
        if not resolved:
            continue
        items.append(
            _list_item(
                title=resolved["title"],
                note=_truncate(event.details or "Изменение зафиксировано в журнале аудита."),
                meta=f"{format_datetime(event.created_at)} · {event.actor}",
                badge=_audit_action_label(event.action),
                tone="slate",
                url=resolved["url"],
            )
        )
    return items


def _resolve_decision(decision, maps):
    if decision.entity_type == "initiative":
        initiative = maps["initiatives"].get(decision.entity_id)
        if not initiative:
            return None
        return {
            "title": f"{DECISION_TYPE_LABELS.get(decision.decision_type, 'Инициатива')} · {initiative.code}",
            "url": url_for("initiatives.detail", initiative_id=initiative.id),
        }
    if decision.entity_type == "project":
        project = maps["projects"].get(decision.entity_id)
        if not project:
            return None
        return {
            "title": f"{DECISION_TYPE_LABELS.get(decision.decision_type, 'Проект')} · {project.code}",
            "url": url_for("projects.output_detail", project_id=project.id),
        }
    if decision.entity_type == "change_request":
        change = maps["changes"].get(decision.entity_id)
        if not change:
            return None
        return {
            "title": f"{DECISION_TYPE_LABELS.get(decision.decision_type, 'Изменение')} · {change.code}",
            "url": url_for("changes.detail", change_id=change.id),
        }
    if decision.entity_type == "closure":
        closure = maps["closures"].get(decision.entity_id)
        if not closure:
            return None
        return {
            "title": f"{DECISION_TYPE_LABELS.get(decision.decision_type, 'Закрытие')} · {closure.project.code}",
            "url": url_for("closures.detail", closure_id=closure.id),
        }
    return None


def _resolve_audit(event, maps):
    if event.entity_type == "initiative":
        initiative = maps["initiatives"].get(event.entity_id)
        if not initiative:
            return None
        return {
            "title": f"Инициатива {initiative.code}",
            "url": url_for("initiatives.detail", initiative_id=initiative.id),
        }
    if event.entity_type == "project":
        project = maps["projects"].get(event.entity_id)
        if not project:
            return None
        return {
            "title": f"Проект {project.code}",
            "url": url_for("projects.detail", project_id=project.id),
        }
    if event.entity_type == "task":
        task = maps["tasks"].get(event.entity_id)
        if not task:
            return None
        return {
            "title": f"Задача {task.key}",
            "url": url_for("tasks.detail", task_id=task.id),
        }
    if event.entity_type == "committee_assignment":
        assignment = maps["assignments"].get(event.entity_id)
        if not assignment:
            return None
        return {
            "title": f"Поручение {assignment.title}",
            "url": url_for("assignments.detail", assignment_id=assignment.id),
        }
    if event.entity_type == "remark":
        remark = maps["remarks"].get(event.entity_id)
        if not remark:
            return None
        return {
            "title": "Замечание",
            "url": _remark_url(remark),
        }
    if event.entity_type == "change_request":
        change = maps["changes"].get(event.entity_id)
        if not change:
            return None
        return {
            "title": f"Изменение {change.code}",
            "url": url_for("changes.detail", change_id=change.id),
        }
    if event.entity_type == "closure":
        closure = maps["closures"].get(event.entity_id)
        if not closure:
            return None
        return {
            "title": f"Закрытие {closure.project.code}",
            "url": url_for("closures.detail", closure_id=closure.id),
        }
    return None


def _list_item(*, title, note, meta, badge, tone, url, context_label=None, context_url=None):
    return {
        "title": title,
        "note": note,
        "meta": meta,
        "badge": badge,
        "tone": tone,
        "url": url,
        "context_label": context_label,
        "context_url": context_url,
    }


def _assignment_owner_role(assignment):
    if assignment.assignee:
        return assignment.assignee.role
    return assignment.assignee_role or None


def _assignment_owned_by(assignment, user):
    if user is None:
        return False
    if assignment.assignee_user_id == user.id:
        return True
    return bool(assignment.assignee_role and assignment.assignee_role == user.role)


def _assignment_status(assignment):
    return assignment_effective_status(assignment)


def _remark_status(remark):
    return remark_effective_status(remark)


def _remark_url(remark):
    if remark.related_entity_type == "change_request":
        return url_for("changes.detail", change_id=remark.related_entity_id, tab="remarks")
    if remark.related_entity_type == "closure":
        return url_for("closures.detail", closure_id=remark.related_entity_id, tab="remarks")
    if remark.related_entity_type == "initiative" and remark.related_entity_id:
        return url_for("initiatives.detail", initiative_id=remark.related_entity_id, tab="remarks")
    if remark.project_id:
        return url_for("projects.detail", project_id=remark.project_id, tab="remarks")
    if remark.initiative_id:
        return url_for("initiatives.detail", initiative_id=remark.initiative_id, tab="remarks")
    return url_for("main.analytics")


def users_for_scope(tasks: Iterable[Task], assignments: Iterable[CommitteeAssignment]):
    seen = {}
    for task in tasks:
        if task.assignee:
            seen[task.assignee.id] = task.assignee
    for assignment in assignments:
        if assignment.assignee:
            seen[assignment.assignee.id] = assignment.assignee
    return list(seen.values())


def _is_overdue(task):
    return bool(task.due_date and task.due_date < date.today() and task.status != "done")


def _tone_for_status(status):
    mapping = {
        "approved": "emerald",
        "implemented": "emerald",
        "done": "emerald",
        "completed": "emerald",
        "resolved": "emerald",
        "closed": "slate",
        "removed": "slate",
        "pending": "violet",
        "new": "violet",
        "review": "amber",
        "in_review": "sky",
        "in_progress": "sky",
        "rework": "amber",
        "overdue": "red",
        "rejected": "red",
    }
    return mapping.get(status, "bank")


def _approval_label(code):
    mapping = {
        "finance": "Финансы",
        "business": "Бизнес",
        "project_office": "Проектный офис",
    }
    return mapping.get(code, code)


def _priority_weight(priority):
    weights = {"critical": 4, "high": 3, "medium": 2, "low": 1}
    return weights.get(priority, 0)


def _status_stage_weight(status):
    weights = {"committee_review": 1, "office_review": 2, "internal_review": 3}
    return weights.get(status, 9)


def _audit_action_label(action):
    mapping = {
        "created": "Создано",
        "updated": "Обновлено",
        "committee_decision": "Решение",
        "validation_submitted": "Валидация",
        "attachment_uploaded": "Вложение",
        "closure_updated": "Закрытие",
        "comment_added": "Комментарий",
        "project_created": "Открыт проект",
        "created_from_initiative": "Создан из инициативы",
        "changed": "Изменение применено",
        "saved": "Сохранено",
    }
    return mapping.get(action, action.replace("_", " ").capitalize())


def _truncate(value, limit=140):
    if not value:
        return ""
    value = " ".join(str(value).split())
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


def format_date(value):
    if not value:
        return "—"
    return value.strftime("%d.%m.%Y")


def format_datetime(value):
    if not value:
        return "—"
    return value.strftime("%d.%m.%Y %H:%M")


def format_signed_money(value):
    amount = round(float(value or 0), 2)
    sign = "+" if amount > 0 else ""
    if amount == int(amount):
        return f"{sign}{int(amount):,}".replace(",", " ") + " ₽"
    return f"{sign}{amount:,.2f}".replace(",", " ").replace(".", ",") + " ₽"
